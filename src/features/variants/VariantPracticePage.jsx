import { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate, useParams, useLocation } from 'react-router-dom';
import {
  generateVariants,
  getVariantQuestions,
  submitVariantAnswer,
  getErrorMessage,
  isRequestCancelled,
  waitForAlgorithmJob,
} from '../../shared/api/client';
import { QuestionSkeleton } from '../../components/Skeleton';
import useAbortableLoader from '../../hooks/useAbortableLoader';
import { RequestError, RequestEmpty } from '../../components/RequestState';
import AccessibleModal from '../../components/AccessibleModal';
import '../../components/Skeleton.css';
import './VariantPracticePage.css';

const STAGE_LABELS = {
  queued: '等待生成',
  preparing_input: '准备错题上下文',
  diagnosing: '分析错误原因',
  generating: '生成针对性变式题',
  validating: '校验题目质量',
  persisting: '保存变式题',
};

function createAttemptId() {
  return globalThis.crypto?.randomUUID?.() || `variant-${Date.now()}-${Math.random()}`;
}

export default function VariantPracticePage() {
  const navigate = useNavigate();
  const { id } = useParams();
  const location = useLocation();
  const courseId = location.state?.courseId || null;

  const [questions, setQuestions] = useState([]);
  const [currentIdx, setCurrentIdx] = useState(0);
  const [selectedAnswer, setSelectedAnswer] = useState(null);
  const [fillAnswer, setFillAnswer] = useState('');
  const [result, setResult] = useState(null);
  const [usedHint, setUsedHint] = useState(false);
  const [hintShown, setHintShown] = useState(false);
  const [answersLog, setAnswersLog] = useState([]);
  const [showFinal, setShowFinal] = useState(false);
  const [showPointsSheet, setShowPointsSheet] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [generationProgress, setGenerationProgress] = useState(null);
  const [generationWarnings, setGenerationWarnings] = useState([]);
  const [actionError, setActionError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const attemptIdsRef = useRef(new Map());
  const generationRequestIdRef = useRef(createAttemptId());
  const actionControllerRef = useRef(null);

  const resetQuestionScope = useCallback(() => {
    const activeAction = actionControllerRef.current;
    activeAction?.abort();
    if (actionControllerRef.current === activeAction) actionControllerRef.current = null;
    attemptIdsRef.current.clear();
    setQuestions([]);
    setCurrentIdx(0);
    setSelectedAnswer(null);
    setFillAnswer('');
    setResult(null);
    setUsedHint(false);
    setHintShown(false);
    setAnswersLog([]);
    setShowFinal(false);
    setShowPointsSheet(false);
    setActionError('');
    setSubmitting(false);
  }, []);

  const loadVariants = useCallback(async ({ signal } = {}) => {
    resetQuestionScope();
    setLoading(true);
    setLoadError(null);
    setGenerationProgress(null);
    setGenerationWarnings([]);
    try {
      let data = await getVariantQuestions(id, { signal });
      if (signal?.aborted) return;
      if (data.length === 0) {
        setGenerationProgress({ stage: 'queued', progress: 0 });
        const job = await generateVariants(id, {
          signal,
          idempotencyKey: generationRequestIdRef.current,
        });
        if (signal?.aborted) return;
        const completedJob = await waitForAlgorithmJob(job.id, {
          signal,
          onProgress: jobProgress => {
            if (signal?.aborted) return;
            setGenerationProgress({
              stage: jobProgress.stage,
              progress: jobProgress.progress,
            });
          },
        });
        if (signal?.aborted) return;
        setGenerationWarnings(
          Array.isArray(completedJob.result?.warnings) ? completedJob.result.warnings : [],
        );
        data = await getVariantQuestions(id, { signal });
      }
      if (signal?.aborted) return;
      setQuestions(Array.isArray(data) ? data : (data?.items || []));
      setCurrentIdx(0);
    } catch (error) {
      if (signal?.aborted || isRequestCancelled(error)) return;
      setQuestions([]);
      setLoadError(error);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [id, resetQuestionScope]);
  const startLoad = useAbortableLoader(loadVariants);

  useEffect(() => {
    void startLoad();
    return () => {
      const activeAction = actionControllerRef.current;
      activeAction?.abort();
      if (actionControllerRef.current === activeAction) actionControllerRef.current = null;
    };
  }, [startLoad]);

  const question = questions[currentIdx];
  const isFillType = question && ['fill', 'fill_blank'].includes(question.type);
  const showResult = Boolean(result);
  const correctAnswer = result?.correctAnswer;
  const correctAnswerKey = typeof correctAnswer === 'object' ? correctAnswer?.key : correctAnswer;

  const submitCurrent = async (action) => {
    const answer = isFillType ? fillAnswer.trim() : selectedAnswer;
    if (action === 'submit' && !answer) return;
    setSubmitting(true);
    setActionError('');
    actionControllerRef.current?.abort();
    const controller = new AbortController();
    actionControllerRef.current = controller;
    try {
      const attemptSignature = `${question.id}:${action}:${answer || ''}`;
      if (!attemptIdsRef.current.has(attemptSignature)) {
        attemptIdsRef.current.set(attemptSignature, createAttemptId());
      }
      const data = await submitVariantAnswer(question.id, {
        answer: action === 'submit' ? answer : null,
        action,
        usedHint,
        courseId,
        clientAttemptId: attemptIdsRef.current.get(attemptSignature),
      }, { signal: controller.signal });
      if (controller.signal.aborted || actionControllerRef.current !== controller) return;
      setResult({ ...data, action });
      setAnswersLog(log => [...log, action === 'view_answer' ? 'looked' : data.correct ? 'correct' : 'wrong']);
    } catch (error) {
      if (
        controller.signal.aborted
        || actionControllerRef.current !== controller
        || isRequestCancelled(error)
      ) return;
      setActionError(getErrorMessage(error));
    } finally {
      if (actionControllerRef.current === controller) {
        actionControllerRef.current = null;
        if (!controller.signal.aborted) setSubmitting(false);
      }
    }
  };

  const handleNext = () => {
    attemptIdsRef.current.clear();
    setResult(null);
    setSelectedAnswer(null);
    setFillAnswer('');
    setHintShown(false);
    setUsedHint(false);
    setActionError('');
    if (currentIdx + 1 < questions.length) setCurrentIdx(index => index + 1);
    else setShowFinal(true);
  };

  const correctCount = answersLog.filter(answer => answer === 'correct').length;
  const allCorrect = answersLog.length === questions.length && correctCount === questions.length;
  const allWrong = answersLog.length === questions.length && correctCount === 0;

  if (loading) {
    const stageLabel = generationProgress
      ? STAGE_LABELS[generationProgress.stage] || '生成变式题'
      : null;
    const progress = Number.isFinite(generationProgress?.progress)
      ? generationProgress.progress
      : 0;
    return (
      <div className="vp-page">
        <VariantHeader navigate={navigate} />
        {stageLabel && (
          <div className="vp-generation-progress" role="status" aria-live="polite">
            <div className="vp-generation-progress-copy">
              <span>{stageLabel}</span>
              <strong>{progress}%</strong>
            </div>
            <progress value={progress} max="100" aria-label={`${stageLabel}进度`} />
          </div>
        )}
        <div className="vp-skeleton"><QuestionSkeleton /></div>
      </div>
    );
  }

  if (loadError) return <RequestError error={loadError} onRetry={startLoad} title="变式题加载失败" />;
  if (!question) return <RequestEmpty title="暂无变式题目" description="变式题尚未生成，请稍后重试。" />;

  const resultType = result?.action === 'view_answer' ? 'looked' : result?.correct ? (usedHint ? 'hint' : 'correct') : 'wrong';

  return (
    <div className="vp-page">
      <div className="vp-nav">
        <button className="vp-back-btn" onClick={() => navigate(-1)}>← 返回</button>
        <span className="vp-nav-title">变式练习</span>
        <button className="vp-points-btn" onClick={() => setShowPointsSheet(true)}>知识点</button>
      </div>

      {generationWarnings.length > 0 && (
        <div className="vp-generation-warning" role="status" aria-live="polite">
          {generationWarnings.map(warning => <p key={warning}>{warning}</p>)}
        </div>
      )}

      {!showFinal && (
        <div className="vp-question-area">
          <div className="vp-progress-chip">题号 <strong>{currentIdx + 1}</strong> / {questions.length}</div>
          <div className="vp-question-text">{question.question}</div>

          {!isFillType && question.options && (
            <div className="vp-options">
              {question.options.map(option => {
                let className = 'vp-option';
                if (selectedAnswer === option.key) className += ' selected';
                if (showResult && option.key === correctAnswerKey) className += ' correct';
                if (showResult && !result?.correct && selectedAnswer === option.key) className += ' wrong';
                return (
                  <button key={option.key} className={className} onClick={() => !showResult && setSelectedAnswer(option.key)} disabled={showResult}>
                    <span className="vp-option-key">{option.key}</span><span>{option.text}</span>
                  </button>
                );
              })}
            </div>
          )}

          {isFillType && !showResult && (
            <div className="vp-fill-area">
              <input className="vp-fill-input" value={fillAnswer} onChange={event => setFillAnswer(event.target.value)} placeholder="请输入你的答案" />
            </div>
          )}

          {isFillType && showResult && (
            <div className="vp-fill-result">
              <div><span>你的答案：</span><strong>{fillAnswer || '(未作答)'}</strong></div>
              <div><span>正确答案：</span><strong>{String(correctAnswer ?? '服务端未返回')}</strong></div>
            </div>
          )}

          {hintShown && <div className="vp-hint-box"><span className="vp-hint-label">提示：</span>{question.hint || '暂无提示'}</div>}
          {actionError && <div className="nc-error-msg" role="alert">{actionError}</div>}

          {showResult && (
            <div className="vp-result-sheet">
              <div className="vp-result-header">
                <span className={`vp-result-badge ${result?.correct ? 'correct' : 'wrong'}`}>
                  {resultType === 'correct' ? '正确' : resultType === 'hint' ? '正确（提示）' : resultType === 'looked' ? '已查看答案' : '错误'}
                </span>
                {result?.proficiency && <span className="vp-proficiency-change">熟练度 {result.proficiency.before} → {result.proficiency.after}</span>}
              </div>
              {!isFillType && correctAnswerKey && <p className="vp-explanation"><strong>正确答案：</strong>{correctAnswerKey}</p>}
              <p className="vp-explanation"><strong>解析：</strong>{result.explanation || '暂无解析'}</p>
              {question.knowledgePoints?.length > 0 && (
                <div className="vp-relate-points">
                  <span className="vp-rp-label">相关知识点：</span>
                  {question.knowledgePoints.map(point => <span key={point} className="vp-rp-tag">{point}</span>)}
                </div>
              )}
              {result?.addedToWrong && <p className="vp-explanation" style={{ color: '#e03131' }}>该题目已加入错题本</p>}
              <button className="vp-next-btn" onClick={handleNext}>{currentIdx + 1 < questions.length ? '下一题' : '查看结果'}</button>
            </div>
          )}
        </div>
      )}

      {!showResult && !showFinal && (
        <div className="vp-bottom-bar">
          {!hintShown && <button className="vp-hint-btn" onClick={() => { setHintShown(true); setUsedHint(true); }}>提示</button>}
          <button
            className="vp-submit-btn"
            disabled={!(isFillType ? fillAnswer.trim() : selectedAnswer) || submitting}
            style={{ opacity: (isFillType ? fillAnswer.trim() : selectedAnswer) && !submitting ? 1 : 0.5 }}
            onClick={() => submitCurrent('submit')}
          >
            {submitting ? '提交中...' : '提交答案'}
          </button>
          <button className="vp-look-btn" disabled={submitting} onClick={() => submitCurrent('view_answer')}>看答案</button>
        </div>
      )}

      {showFinal && (
        <AccessibleModal
          overlayClassName="vp-final-overlay"
          className="vp-final-modal"
          labelledBy="variant-final-title"
        >
            <div className="vp-final-icon">{allCorrect ? '🎉' : allWrong ? '😔' : '💪'}</div>
            <h3 id="variant-final-title" className="vp-final-title">{allCorrect ? '已完成全部变式练习' : allWrong ? '建议重新学习相关知识点' : '请继续巩固相关知识点'}</h3>
            <p className="vp-final-stats">正确 {correctCount} / {questions.length} 题</p>
            <div className="vp-final-btns">
              <button className="vp-final-btn-primary" onClick={() => navigate(-1)}>返回错题本</button>
            </div>
        </AccessibleModal>
      )}

      {showPointsSheet && (
        <AccessibleModal
          overlayClassName="vp-sheet-overlay"
          className="vp-sheet-panel"
          onClose={() => setShowPointsSheet(false)}
          labelledBy="variant-points-title"
        >
            <div className="vp-sheet-handle" />
            <h4 id="variant-points-title" className="vp-sheet-title">相关知识点</h4>
            <div className="vp-sheet-list">
              {(question.knowledgePoints || []).map(point => <div key={point} className="vp-sheet-item"><span className="vp-sheet-dot" />{point}</div>)}
            </div>
            <button className="vp-sheet-close" onClick={() => setShowPointsSheet(false)}>关闭</button>
        </AccessibleModal>
      )}
    </div>
  );
}

function VariantHeader({ navigate }) {
  return (
    <div className="vp-nav">
      <button className="vp-back-btn" onClick={() => navigate(-1)}>← 返回</button>
      <span className="vp-nav-title">变式练习</span>
      <div style={{ width: 60 }} />
    </div>
  );
}
