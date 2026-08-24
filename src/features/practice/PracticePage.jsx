import { useState, useEffect, useRef, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { getQuestion, getTaskHint, submitAnswer } from './api';
import { getErrorMessage, isRequestCancelled } from '../../shared/api/client';
import useStudyTimeReporter from '../../hooks/useStudyTimeReporter';
import useAbortableLoader from '../../hooks/useAbortableLoader';
import { QuestionSkeleton } from '../../components/Skeleton';
import { RequestError, RequestEmpty } from '../../components/RequestState';
import AccessibleModal from '../../components/AccessibleModal';
import '../../components/Skeleton.css';
import './PracticePage.css';

function createAttemptId() {
  return globalThis.crypto?.randomUUID?.() || `attempt-${Date.now()}-${Math.random()}`;
}

export default function PracticePage() {
  const { courseId, taskId } = useParams();
  const navigate = useNavigate();
  const [selected, setSelected] = useState(null);
  const [fillAnswer, setFillAnswer] = useState('');
  const [submission, setSubmission] = useState(null);
  const [questionIdx, setQuestionIdx] = useState(0);
  const [questions, setQuestions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [actionError, setActionError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [hint, setHint] = useState('');
  const [hintLoading, setHintLoading] = useState(false);
  const [hintError, setHintError] = useState('');
  const [usedHint, setUsedHint] = useState(false);
  const [showCompletion, setShowCompletion] = useState(false);
  const [wrongCount, setWrongCount] = useState(0);
  const [showWrongTip, setShowWrongTip] = useState(false);
  const [questionStats, setQuestionStats] = useState({ correct: 0, wrong: 0, looked: 0 });
  const attemptIdsRef = useRef(new Map());
  const actionControllerRef = useRef(null);
  const hintControllerRef = useRef(null);
  const currentQuestionIdRef = useRef(null);
  const pendingStudyReports = useStudyTimeReporter(courseId);

  const loadQuestions = useCallback(async ({ signal } = {}) => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await getQuestion(courseId, taskId, { signal });
      const loadedQuestions = Array.isArray(data) ? data : (data?.items || []);
      const firstIncompleteIndex = loadedQuestions.findIndex(item => !item.completed);
      setQuestions(loadedQuestions);
      setQuestionIdx(firstIncompleteIndex >= 0 ? firstIncompleteIndex : Math.max(loadedQuestions.length - 1, 0));
      setShowCompletion(loadedQuestions.length > 0 && firstIncompleteIndex < 0);
    } catch (error) {
      if (isRequestCancelled(error)) return;
      setQuestions([]);
      setLoadError(error);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [courseId, taskId]);
  const startLoad = useAbortableLoader(loadQuestions);

  useEffect(() => {
    void startLoad();
    return () => {
      actionControllerRef.current?.abort();
      actionControllerRef.current = null;
      hintControllerRef.current?.abort();
      hintControllerRef.current = null;
    };
  }, [startLoad]);

  const question = questions[questionIdx];
  currentQuestionIdRef.current = question?.id ?? null;
  const totalQuestions = questions.length;
  const nextIncompleteIndex = questions.findIndex(
    (item, index) => index > questionIdx && !item.completed,
  );
  const isFillType = question && ['fill', 'fill_blank'].includes(question.type);
  const submitted = Boolean(submission);
  const isCorrect = Boolean(submission?.correct);
  const lookedAnswer = submission?.action === 'view_answer';
  const correctAnswer = submission?.correctAnswer;
  const correctAnswerKey = typeof correctAnswer === 'object' ? correctAnswer?.key : correctAnswer;
  const explanation = submission?.explanation || '暂无解析';

  const submitCurrent = async (action) => {
    if (!question || submitting) return;
    const answer = isFillType ? fillAnswer.trim() : selected;
    if (action === 'submit' && !answer) return;
    const payloadAnswer = action === 'submit' ? answer : null;

    const pendingHintController = hintControllerRef.current;
    hintControllerRef.current = null;
    pendingHintController?.abort();
    if (hintLoading) {
      setHintLoading(false);
      setHintError('');
    }
    setSubmitting(true);
    setActionError('');
    actionControllerRef.current?.abort();
    const controller = new AbortController();
    actionControllerRef.current = controller;
    try {
      const attemptSignature = JSON.stringify([
        question.id,
        action,
        payloadAnswer,
        usedHint,
      ]);
      if (!attemptIdsRef.current.has(attemptSignature)) {
        attemptIdsRef.current.set(attemptSignature, createAttemptId());
      }
      const result = await submitAnswer(courseId, taskId, {
        questionId: question.id,
        answer: payloadAnswer,
        action,
        usedHint,
        clientAttemptId: attemptIdsRef.current.get(attemptSignature),
      }, { signal: controller.signal });
      const normalized = { ...result, action };
      setSubmission(normalized);

      if (action === 'view_answer') {
        setQuestionStats(stats => ({ ...stats, looked: stats.looked + 1 }));
        setWrongCount(count => count + 1);
      } else if (result?.correct) {
        setQuestionStats(stats => ({ ...stats, correct: stats.correct + 1 }));
      } else {
        setQuestionStats(stats => ({ ...stats, wrong: stats.wrong + 1 }));
        setWrongCount(count => count + 1);
      }

      if (!result?.correct && wrongCount + 1 >= 10) setShowWrongTip(true);
    } catch (error) {
      if (!isRequestCancelled(error)) setActionError(getErrorMessage(error));
    } finally {
      if (actionControllerRef.current === controller) {
        actionControllerRef.current = null;
        setSubmitting(false);
      }
    }
  };

  const handleHint = async () => {
    if (!question || hintLoading || submitting) return;

    const previousController = hintControllerRef.current;
    hintControllerRef.current = null;
    previousController?.abort();
    const controller = new AbortController();
    const requestedQuestionId = question.id;
    hintControllerRef.current = controller;
    setHintLoading(true);
    setHintError('');
    try {
      const data = await getTaskHint(courseId, taskId, question.id, { signal: controller.signal });
      if (
        hintControllerRef.current !== controller
        || currentQuestionIdRef.current !== requestedQuestionId
      ) return;
      setHint(typeof data === 'string' ? data : data.hint);
      setUsedHint(true);
    } catch (error) {
      if (
        hintControllerRef.current === controller
        && currentQuestionIdRef.current === requestedQuestionId
        && !isRequestCancelled(error)
      ) setHintError(getErrorMessage(error));
    } finally {
      if (
        hintControllerRef.current === controller
        && currentQuestionIdRef.current === requestedQuestionId
      ) {
        hintControllerRef.current = null;
        setHintLoading(false);
      }
    }
  };

  const handleNext = () => {
    const pendingHintController = hintControllerRef.current;
    hintControllerRef.current = null;
    pendingHintController?.abort();
    attemptIdsRef.current.clear();
    setShowWrongTip(false);
    if (nextIncompleteIndex >= 0) {
      setQuestionIdx(nextIncompleteIndex);
      setSelected(null);
      setFillAnswer('');
      setSubmission(null);
      setActionError('');
      setHint('');
      setHintLoading(false);
      setHintError('');
      setUsedHint(false);
    } else {
      setShowCompletion(true);
    }
  };

  const progress = totalQuestions > 0 ? ((questionIdx + (submitted ? 1 : 0)) / totalQuestions) * 100 : 0;
  const totalDone = questionStats.correct + questionStats.wrong + questionStats.looked;
  const accuracy = totalDone > 0 ? Math.round((questionStats.correct / totalDone) * 100) : 0;

  if (loading) {
    return (
      <div className="page">
        <PracticeHeader navigate={navigate} progress={0} label="0/0" />
        <div className="page-body pp-body"><QuestionSkeleton /></div>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="page">
        <PracticeHeader navigate={navigate} progress={0} label="0/0" />
        <RequestError error={loadError} onRetry={startLoad} title="练习题加载失败" />
      </div>
    );
  }

  if (!question) {
    return (
      <div className="page">
        <PracticeHeader navigate={navigate} progress={0} label="0/0" />
        <RequestEmpty title="暂无练习题目" description="题目尚未生成，请稍后返回课程重试。" />
      </div>
    );
  }

  return (
    <div className="page">
      <PracticeHeader
        navigate={navigate}
        progress={progress}
        label={`${questionIdx + (submitted ? 1 : 0)}/${totalQuestions}`}
        onProgressClick={() => navigate(`/course-plan/${courseId}`)}
      />

      <div className="page-body pp-body">
        <div className="question-meta">
          第 {questionIdx + 1} 题 / 共 {totalQuestions} 题
          {isFillType && <span className="question-type-badge">填空题</span>}
          {question.chapter && <span className="question-chapter-tag">{question.chapter}</span>}
        </div>
        <div className="question-text">{question.question}</div>

        {!isFillType && question.options && (
          <div className="options-list">
            {question.options.map((option) => {
              let className = 'option-item';
              if (selected === option.key) className += ' selected';
              if (submitted && option.key === correctAnswerKey) className += ' correct';
              if (submitted && !isCorrect && selected === option.key) className += ' wrong';
              return (
                <button
                  key={option.key}
                  className={className}
                  onClick={() => !submitted && setSelected(option.key)}
                  disabled={submitted}
                >
                  <span className="option-key">{option.key}</span>
                  <span className="option-text">{option.text}</span>
                </button>
              );
            })}
          </div>
        )}

        {isFillType && !submitted && (
          <div className="fill-input-area">
            <input
              className="fill-input"
              type="text"
              placeholder="请输入你的答案"
              value={fillAnswer}
              onChange={event => setFillAnswer(event.target.value)}
              maxLength={200}
              autoComplete="off"
            />
          </div>
        )}

        {isFillType && submitted && (
          <div className="fill-result-area">
            <div className="fill-your-answer">
              <span className="fill-label">你的答案：</span>
              <span className={isCorrect ? 'fill-answer-correct' : 'fill-answer-wrong'}>{fillAnswer || '(未作答)'}</span>
            </div>
            <div className="fill-correct-answer">
              <span className="fill-label">正确答案：</span>
              <span className="fill-answer-correct">{String(correctAnswer ?? '服务端未返回')}</span>
            </div>
          </div>
        )}

        {actionError && <div className="nc-error-msg" role="alert">{actionError}</div>}
        {hintLoading && <div className="hint-box" role="status">提示加载中...</div>}
        {hintError && <div className="nc-error-msg" role="alert">{hintError}</div>}
        {hint && <div className="hint-box"><strong>提示：</strong>{hint}</div>}
        {pendingStudyReports > 0 && (
          <div className="nc-error-msg" role="status">
            有 {pendingStudyReports} 条学习时长记录待网络恢复后自动同步
          </div>
        )}

        {submitted && (
          <div className="pp-result-sheet">
            <div className="pp-result-header">
              <span className={`pp-result-badge ${isCorrect && !lookedAnswer ? 'badge-correct' : 'badge-wrong'}`}>
                {lookedAnswer ? '已查看答案' : (isCorrect ? '正确' : '错误')}
              </span>
              {submission?.proficiency && (
                <span className="pp-prof-change">
                  熟练度 {submission.proficiency.before} → {submission.proficiency.after}
                </span>
              )}
            </div>
            {!isFillType && correctAnswerKey && <p className="pp-explanation"><strong>正确答案：</strong>{correctAnswerKey}</p>}
            <p className="pp-explanation"><strong>解析：</strong>{explanation}</p>
            {question.knowledgePoints?.length > 0 && (
              <div className="pp-knowledge-tags">
                <span className="pp-kp-label">相关知识点：</span>
                {question.knowledgePoints.map(point => <span key={point} className="pp-kp-tag">{point}</span>)}
              </div>
            )}
            {submission?.addedToWrong && <p className="pp-wrong-note">该题目已加入错题本</p>}
            <button className="pp-next-btn" onClick={handleNext}>
              {nextIncompleteIndex >= 0 ? '下一题' : '查看结果'}
            </button>
          </div>
        )}
      </div>

      {!submitted && (
        <div className="pp-bottom-bar">
          <button
            className="pp-submit-btn"
            style={{ opacity: (isFillType ? fillAnswer.trim() : selected) && !submitting ? 1 : 0.5 }}
            disabled={!(isFillType ? fillAnswer.trim() : selected) || submitting}
            onClick={() => submitCurrent('submit')}
          >
            {submitting ? '提交中...' : '提交答案'}
          </button>
          {!hint && (
            <button className="pp-look-btn" disabled={submitting || hintLoading} onClick={handleHint}>
              {hintLoading ? '提示加载中...' : '查看提示'}
            </button>
          )}
          <button className="pp-look-btn" disabled={submitting} onClick={() => submitCurrent('view_answer')}>
            不会做，看答案
          </button>
        </div>
      )}

      {showWrongTip && (
        <AccessibleModal
          overlayClassName="pp-tip-overlay"
          className="pp-tip-modal"
          onClose={() => setShowWrongTip(false)}
          labelledBy="wrong-tip-title"
        >
            <p id="wrong-tip-title" className="pp-tip-text">已累计 {wrongCount} 道错题<br />建议查看错题本进行复习巩固</p>
            <div className="pp-tip-btns">
              <button className="pp-tip-continue" onClick={() => setShowWrongTip(false)}>继续答题</button>
              <button className="pp-tip-review" onClick={() => navigate(`/wrong-answers/${courseId}`)}>查看错题本</button>
            </div>
        </AccessibleModal>
      )}

      {showCompletion && (
        <AccessibleModal
          overlayClassName="pp-final-overlay"
          className="pp-final-modal"
          labelledBy="practice-complete-title"
        >
            <div className="pp-final-icon">{accuracy >= 80 ? '🎉' : accuracy >= 50 ? '💪' : '📚'}</div>
            <h3 id="practice-complete-title" className="pp-final-title">今日练习完成</h3>
            <div className="pp-final-stats">
              <div className="pp-final-stat"><div className="pp-final-stat-val">{totalDone}</div><div className="pp-final-stat-label">完成题数</div></div>
              <div className="pp-final-stat"><div className="pp-final-stat-val">{accuracy}%</div><div className="pp-final-stat-label">正确率</div></div>
              <div className="pp-final-stat"><div className="pp-final-stat-val">{questionStats.correct}</div><div className="pp-final-stat-label">答对题数</div></div>
            </div>
            {submission?.followUpScheduled && <p className="pp-explanation">已安排下一轮巩固练习</p>}
            <button className="pp-final-btn" onClick={() => navigate(`/course/${courseId}`)}>返回课程详情</button>
        </AccessibleModal>
      )}
    </div>
  );
}

function PracticeHeader({ navigate, progress, label, onProgressClick }) {
  return (
    <div className="pp-nav">
      <div className="pp-nav-row">
        <button className="btn-icon" onClick={() => navigate(-1)} aria-label="返回">←</button>
        <span className="pp-nav-title">每日练习</span>
        <div style={{ width: 40 }} />
      </div>
      <button type="button" className="pp-progress-bar" onClick={onProgressClick} aria-label={`练习进度 ${label}`}>
        <div className="pp-progress-fill" style={{ width: `${progress}%` }} />
        <span className="pp-progress-label">{label}</span>
      </button>
    </div>
  );
}
