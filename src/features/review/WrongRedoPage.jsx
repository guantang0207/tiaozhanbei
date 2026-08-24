import { useState, useEffect, useCallback, useRef } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import {
  getWrongAnswerDetail,
  getWrongAnswerHint,
  redoWrongAnswer,
  getWrongAnswers,
  getErrorMessage,
  isRequestCancelled,
} from '../../shared/api/client';
import { RequestError, RequestEmpty } from '../../components/RequestState';
import './WrongRedoPage.css';

function createAttemptId() {
  return globalThis.crypto?.randomUUID?.() || `redo-${Date.now()}-${Math.random()}`;
}

export default function WrongRedoPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [question, setQuestion] = useState(null);
  const [selected, setSelected] = useState(null);
  const [fillAnswer, setFillAnswer] = useState('');
  const [result, setResult] = useState(null);
  const [usedHint, setUsedHint] = useState(false);
  const [hint, setHint] = useState('');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [actionError, setActionError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const attemptIdsRef = useRef(new Map());
  const loadControllerRef = useRef(null);
  const actionControllerRef = useRef(null);

  const loadQuestion = useCallback(async ({ signal } = {}) => {
    setLoading(true);
    setLoadError(null);
    setQuestion(null);
    setSelected(null);
    setFillAnswer('');
    setResult(null);
    setUsedHint(false);
    setHint('');
    setActionError('');
    setSubmitting(false);
    attemptIdsRef.current.clear();
    try {
      setQuestion(await getWrongAnswerDetail(id, { signal }));
    } catch (error) {
      if (isRequestCancelled(error)) return;
      setLoadError(error);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [id]);

  const startLoad = useCallback(() => {
    loadControllerRef.current?.abort();
    const controller = new AbortController();
    loadControllerRef.current = controller;
    void loadQuestion({ signal: controller.signal }).finally(() => {
      if (loadControllerRef.current === controller) loadControllerRef.current = null;
    });
  }, [loadQuestion]);

  useEffect(() => {
    startLoad();
    return () => {
      loadControllerRef.current?.abort();
      loadControllerRef.current = null;
      actionControllerRef.current?.abort();
      actionControllerRef.current = null;
    };
  }, [startLoad]);

  const isFillType = question && ['fill', 'fill_blank'].includes(question.type);
  const submitted = Boolean(result);
  const lookedAnswer = result?.action === 'view_answer';
  const isCorrect = Boolean(result?.correct);
  const correctAnswer = result?.correctAnswer;
  const correctAnswerKey = typeof correctAnswer === 'object' ? correctAnswer?.key : correctAnswer;
  const showNextBtn = isCorrect && !usedHint && !lookedAnswer;

  const submitRedo = async (action) => {
    const answer = isFillType ? fillAnswer.trim() : selected;
    if (action === 'submit' && !answer) return;
    actionControllerRef.current?.abort();
    const controller = new AbortController();
    actionControllerRef.current = controller;
    setSubmitting(true);
    setActionError('');
    try {
      const attemptSignature = `${question.questionId || question.id}:${action}:${answer || ''}`;
      if (!attemptIdsRef.current.has(attemptSignature)) {
        attemptIdsRef.current.set(attemptSignature, createAttemptId());
      }
      const data = await redoWrongAnswer(
        id,
        {
          answer: action === 'submit' ? answer : null,
          action,
          usedHint,
          clientAttemptId: attemptIdsRef.current.get(attemptSignature),
        },
        { signal: controller.signal },
      );
      setResult({ ...data, action });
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
    actionControllerRef.current?.abort();
    const controller = new AbortController();
    actionControllerRef.current = controller;
    setSubmitting(true);
    setActionError('');
    try {
      const data = await getWrongAnswerHint(id, { signal: controller.signal });
      setHint(typeof data === 'string' ? data : data?.hint || '暂无提示');
      setUsedHint(true);
    } catch (error) {
      if (!isRequestCancelled(error)) setActionError(getErrorMessage(error));
    } finally {
      if (actionControllerRef.current === controller) {
        actionControllerRef.current = null;
        setSubmitting(false);
      }
    }
  };

  const handleNextQuestion = async () => {
    actionControllerRef.current?.abort();
    const controller = new AbortController();
    actionControllerRef.current = controller;
    setSubmitting(true);
    setActionError('');
    try {
      const data = await getWrongAnswers(question?.courseId, { signal: controller.signal });
      const remaining = Array.isArray(data) ? data : (data?.items || []);
      const nextId = remaining.find(item => String(item.id) !== String(id))?.id;
      if (nextId) navigate(`/wrong-redo/${nextId}`, { replace: true });
      else navigate(question?.courseId ? `/wrong-answers/${question.courseId}` : '/wrong-answers');
    } catch (error) {
      if (!isRequestCancelled(error)) setActionError(getErrorMessage(error));
    } finally {
      if (actionControllerRef.current === controller) {
        actionControllerRef.current = null;
        setSubmitting(false);
      }
    }
  };

  if (loading) return <div className="page"><div className="page-header"><h1>错题重做</h1></div></div>;
  if (loadError) return <RequestError error={loadError} onRetry={startLoad} title="错题加载失败" />;
  if (!question) return <RequestEmpty title="错题不存在" description="该错题可能已被删除。" />;

  return (
    <div className="page">
      <div className="page-header">
        <button className="btn-icon" onClick={() => navigate(-1)} aria-label="返回">←</button>
        <h1>错题重做</h1>
        <div style={{ width: 40 }} />
      </div>

      <div className="page-body wr-body">
        <div className="wr-tags">
          <span className="wr-tag">{question.tag || question.knowledgePoints?.[0] || '未分类'}</span>
          {isFillType && <span className="wr-type-badge">填空题</span>}
          {question.date && <span className="wr-date">{question.date}</span>}
        </div>
        <div className="wr-question">{question.question || question.topic}</div>

        {!isFillType && question.options && (
          <div className="options-list">
            {question.options.map(option => {
              let className = 'option-item';
              if (selected === option.key) className += ' selected';
              if (submitted && option.key === correctAnswerKey) className += ' correct';
              if (submitted && !isCorrect && selected === option.key) className += ' wrong';
              return (
                <button key={option.key} className={className} onClick={() => !submitted && setSelected(option.key)} disabled={submitted}>
                  <span className="option-key">{option.key}</span>
                  <span className="option-text">{option.text}</span>
                </button>
              );
            })}
          </div>
        )}

        {isFillType && !submitted && (
          <div className="wr-fill-area">
            <input className="wr-fill-input" value={fillAnswer} onChange={event => setFillAnswer(event.target.value)} placeholder="请输入你的答案" />
          </div>
        )}

        {isFillType && submitted && (
          <div className="wr-fill-result">
            <div><span className="wr-fill-label">你的答案：</span><span className={isCorrect ? 'wr-fill-correct' : 'wr-fill-wrong'}>{fillAnswer || '(未作答)'}</span></div>
            <div><span className="wr-fill-label">正确答案：</span><span className="wr-fill-correct">{String(correctAnswer ?? '服务端未返回')}</span></div>
          </div>
        )}

        {hint && <div className="wr-hint-box"><strong>提示：</strong>{hint}</div>}
        {actionError && <div className="nc-error-msg" role="alert">{actionError}</div>}

        {submitted && (
          <div className="wr-result-sheet">
            <div className="wr-result-header">
              <span className={`wr-badge ${isCorrect && !lookedAnswer ? 'wr-badge-correct' : 'wr-badge-wrong'}`}>
                {lookedAnswer ? '已查看答案' : (isCorrect ? '正确' : '错误')}
              </span>
              {result?.proficiency && <span className="wr-prof-text">熟练度 {result.proficiency.before} → {result.proficiency.after}</span>}
            </div>
            {!isFillType && correctAnswerKey && <p className="wr-answer-line"><strong>正确答案：</strong>{correctAnswerKey}</p>}
            <p className="wr-explanation-line"><strong>解析：</strong>{result.explanation || '暂无解析'}</p>
            <p className={`wr-status-text ${isCorrect ? 'wr-status-green' : 'wr-status-red'}`}>
              {result.message || (isCorrect ? '重做结果已提交' : '题目仍保留在错题本中')}
            </p>
            <div className="wr-action-btns">
              {showNextBtn && <button className="wr-btn-next" disabled={submitting} onClick={handleNextQuestion}>{submitting ? '处理中...' : '下一题'}</button>}
              <button
                className="wr-btn-variant"
                onClick={() => navigate(`/variant-practice/${question.questionId || question.id}`, { state: { courseId: question.courseId } })}
              >
                变式练习
              </button>
            </div>
          </div>
        )}
      </div>

      {!submitted && (
        <div className="wr-bottom-bar">
          {!hint && <button className="wr-hint-btn" disabled={submitting} onClick={handleHint}>{submitting ? '处理中...' : '提示'}</button>}
          <button
            className="wr-submit-btn"
            disabled={!(isFillType ? fillAnswer.trim() : selected) || submitting}
            style={{ opacity: (isFillType ? fillAnswer.trim() : selected) && !submitting ? 1 : 0.5 }}
            onClick={() => submitRedo('submit')}
          >
            {submitting ? '提交中...' : '提交答案'}
          </button>
          <button className="wr-look-btn" disabled={submitting} onClick={() => submitRedo('view_answer')}>看答案</button>
        </div>
      )}
    </div>
  );
}
