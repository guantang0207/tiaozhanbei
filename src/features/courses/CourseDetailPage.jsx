import { useState, useEffect, useCallback, useRef } from 'react';
import { useParams, useNavigate, useLocation } from 'react-router-dom';
import {
  getCourseDetail,
  getCourses,
  getErrorMessage,
  getLatestCourseJob,
  isRequestCancelled,
  llmGeneratePlan,
  waitForAlgorithmJob,
} from '../../shared/api/client';
import AccessibleModal from '../../components/AccessibleModal';
import { CardSkeleton } from '../../components/Skeleton';
import { RequestError, RequestEmpty } from '../../components/RequestState';
import useAbortableLoader from '../../hooks/useAbortableLoader';
import '../../components/Skeleton.css';
import './CourseDetailPage.css';

export default function CourseDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [course, setCourse] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [allCourses, setAllCourses] = useState([]);
  const [showSwitcher, setShowSwitcher] = useState(false);
  const [showPlanSummary, setShowPlanSummary] = useState(false);
  const [switcherError, setSwitcherError] = useState('');
  const [planJob, setPlanJob] = useState(location.state?.planJob || null);
  const [planError, setPlanError] = useState('');
  const [planRetrying, setPlanRetrying] = useState(false);
  const retryControllerRef = useRef(null);

  useEffect(() => () => {
    retryControllerRef.current?.abort();
    retryControllerRef.current = null;
  }, []);

  const loadCourse = useCallback(async ({ showLoading = true, signal } = {}) => {
    if (showLoading) setLoading(true);
    setError(null);
    try {
      const data = await getCourseDetail(id, { signal });
      setCourse(data);
    } catch (requestError) {
      if (isRequestCancelled(requestError)) return;
      setCourse(null);
      setAllCourses([]);
      setError(requestError);
    } finally {
      if (showLoading && !signal?.aborted) setLoading(false);
    }
  }, [id]);
  const startLoad = useAbortableLoader(loadCourse);

  useEffect(() => {
    if (!showSwitcher) return undefined;
    setSwitcherError('');
    const controller = new AbortController();
    getCourses({ signal: controller.signal })
      .then(setAllCourses)
      .catch(requestError => {
        if (!isRequestCancelled(requestError)) setSwitcherError(getErrorMessage(requestError));
      });
    return () => controller.abort();
  }, [showSwitcher]);

  useEffect(() => {
    void startLoad();
  }, [startLoad]);

  useEffect(() => {
    const controller = new AbortController();
    const monitorPlanning = async () => {
      try {
        let currentJob = location.state?.planJob;
        if (!currentJob?.id) {
          currentJob = await getLatestCourseJob(id, 'practice_planning', {
            signal: controller.signal,
          });
        }
        if (!currentJob) return;
        setPlanJob(currentJob);
        if (['pending', 'running'].includes(currentJob.status)) {
          setShowPlanSummary(true);
          currentJob = await waitForAlgorithmJob(currentJob.id, {
            signal: controller.signal,
            onProgress: setPlanJob,
          });
          setPlanJob(currentJob);
          await loadCourse({ showLoading: false, signal: controller.signal });
        } else if (currentJob.status === 'failed') {
          setPlanError(currentJob.error || '学习规划生成失败');
          setShowPlanSummary(true);
        }
      } catch (requestError) {
        if (!controller.signal.aborted) {
          setPlanError(getErrorMessage(requestError));
          setShowPlanSummary(true);
        }
      }
    };
    monitorPlanning();
    return () => controller.abort();
  }, [id, loadCourse, location.state?.planJob]);

  const retryPlanning = async () => {
    if (planRetrying) return;
    retryControllerRef.current?.abort();
    const controller = new AbortController();
    retryControllerRef.current = controller;
    setPlanRetrying(true);
    setPlanError('');
    try {
      let job = await llmGeneratePlan(id, {
        idempotencyKey: globalThis.crypto?.randomUUID?.() || `plan-retry-${Date.now()}`,
        signal: controller.signal,
      });
      setPlanJob(job);
      job = await waitForAlgorithmJob(job.id, {
        signal: controller.signal,
        onProgress: setPlanJob,
      });
      setPlanJob(job);
      await loadCourse({ showLoading: false, signal: controller.signal });
    } catch (requestError) {
      if (!isRequestCancelled(requestError)) setPlanError(getErrorMessage(requestError));
    } finally {
      if (retryControllerRef.current === controller) {
        retryControllerRef.current = null;
        setPlanRetrying(false);
      }
    }
  };

  // Handle new course creation — show plan summary bottom sheet
  useEffect(() => {
    if (location.state?.newCreated) {
      setShowPlanSummary(true);
      // Clear the state so it doesn't re-show on revisit
      window.history.replaceState({}, '');
    }
  }, [location.state]);

  if (loading) {
    return (
      <div className="page">
        <div className="page-header">
          <button className="btn-icon" onClick={() => navigate('/home')} aria-label="返回首页">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--text-dark)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="15 18 9 12 15 6" />
            </svg>
          </button>
          <h1>课程详情</h1>
          <div style={{ width: 40 }} />
        </div>
        <div className="page-body">
          <CardSkeleton lines={3} />
          <CardSkeleton lines={2} />
          <CardSkeleton lines={2} />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="page">
        <div className="page-header">
          <button className="btn-icon" onClick={() => navigate('/home')} aria-label="返回首页">←</button>
          <h1>课程详情</h1>
          <div style={{ width: 40 }} />
        </div>
        <RequestError error={error} onRetry={startLoad} title="课程详情加载失败" />
      </div>
    );
  }

  if (!course) {
    return <RequestEmpty title="课程不存在" description="该课程可能已被删除，请返回课程列表。" />;
  }

  const masterPercent = course.mastery || 0;
  const tasks = Array.isArray(course.tasks) ? course.tasks : [];
  const doingTask = tasks.find(t => t.status === 'doing');
  const pendingTask = tasks.find(t => t.status === 'pending');

  return (
    <div className="page">
      {/* 顶部导航 */}
      <div className="page-header">
        <button className="btn-icon" onClick={() => navigate('/home')} aria-label="返回首页">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--text-dark)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="15 18 9 12 15 6" />
          </svg>
        </button>
        <button
          className="course-name-btn"
          onClick={() => setShowSwitcher(v => !v)}
          aria-haspopup="dialog"
          aria-expanded={showSwitcher}
        >
          <span className="course-name-text">{course.name}</span>
          <svg className={`course-arrow ${showSwitcher ? 'open' : ''}`} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#999" strokeWidth="2.5" strokeLinecap="round">
            <polyline points="6 9 12 15 18 9" />
          </svg>
        </button>
        <div className="header-actions">
          <button className="btn-icon" onClick={() => navigate(`/knowledge-graph/${id}`)} aria-label="查看知识图谱">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--primary)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="5" r="3" />
              <circle cx="5" cy="19" r="3" />
              <circle cx="19" cy="19" r="3" />
              <line x1="10" y1="7.5" x2="7" y2="16.5" />
              <line x1="14" y1="7.5" x2="17" y2="16.5" />
              <line x1="6.5" y1="16" x2="17.5" y2="16" />
            </svg>
          </button>
          <button className="btn-icon" onClick={() => navigate(`/wrong-answers/${id}`)} aria-label="查看错题本">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--text-dark)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
              <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
            </svg>
          </button>
        </div>
      </div>

      <div className="page-body">
        {/* 学习统计 */}
        <div className="stats-card">
          <div className="stats-time">
            <span className="stats-label">累计学习</span>
            <div className="time-value">
              {course.totalTime || '0小时0分钟'}
            </div>
          </div>
          <div className="stats-row">
            <div className="stat-item">
              <span className="stat-label">练习计划</span>
              <span className="stat-value">今日 {course.todayTasks} 项</span>
            </div>
            <div className="stat-item">
              <span className="stat-label">掌握度</span>
              <div className="mastery-row">
                <div className="progress-track" style={{ flex: 1 }}>
                  <div className="progress-fill" style={{ width: `${masterPercent}%` }} />
                </div>
                <span className="mastery-text">{masterPercent}%</span>
              </div>
            </div>
          </div>
        </div>

        {/* 今日学习任务 */}
        <div className="tasks-section">
          <h2 className="section-title">今日学习任务</h2>
          {tasks.map((task) => (
            <button
              type="button"
              key={task.id}
              className={`task-item ${task.status}`}
              onClick={() => navigate(`/practice/${id}/${task.id}`)}
            >
              <div className={`task-status-icon ${task.status}`}>
                {task.status === 'done' && (
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="20 6 9 17 4 12" />
                  </svg>
                )}
                {task.status === 'doing' && (
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--primary)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="5 12 10 17 19 8" />
                  </svg>
                )}
                {task.status === 'pending' && (
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--text-light)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="12" r="10" />
                    <polyline points="12 6 12 12 16 14" />
                  </svg>
                )}
              </div>
              <div className="task-info">
                <span className="task-name">{task.chapter}</span>
                <span className="task-desc">{task.desc}</span>
              </div>
              <span className={`task-label ${task.status}`}>{task.label}</span>
            </button>
          ))}
        </div>
      </div>

      {/* 底部练习按钮 */}
      <div className="floating-btn">
        <button
          className="btn btn-primary btn-large"
          disabled={tasks.length === 0}
          style={{ opacity: tasks.length > 0 ? 1 : 0.55 }}
          onClick={() => {
            const target = doingTask || pendingTask || tasks[0];
            if (target) navigate(`/practice/${id}/${target.id}`);
          }}
        >
          {tasks.length > 0 ? '开始练习' : '等待任务生成'}
        </button>
      </div>

      {/* 课程下拉切换面板 */}
      {showSwitcher && (
        <AccessibleModal
          overlayClassName="cd-dropdown-overlay"
          className="cd-dropdown-panel"
          onClose={() => setShowSwitcher(false)}
          labelledBy="course-switcher-title"
        >
            <h3 id="course-switcher-title" className="cd-dropdown-title">切换课程</h3>
            <div className="cd-dropdown-list">
              {switcherError && <p role="alert">{switcherError}</p>}
              {allCourses.map(c => (
                <button
                  type="button"
                  key={c.id}
                  className={`cd-dropdown-item ${c.id === course.id ? 'active' : ''}`}
                  onClick={() => { navigate(`/course/${c.id}`); setShowSwitcher(false); }}
                >
                  <span className="cd-dropdown-name">{c.name}</span>
                  {c.id === course.id && (
                    <span className="cd-dropdown-check">
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                        <polyline points="20 6 9 17 4 12" />
                      </svg>
                    </span>
                  )}
                </button>
              ))}
            </div>
        </AccessibleModal>
      )}

      {/* 规划概要弹层 */}
      {showPlanSummary && (
        <AccessibleModal
          overlayClassName="cd-sheet-overlay"
          className="cd-sheet-panel cd-plan-sheet"
          onClose={() => setShowPlanSummary(false)}
          labelledBy="plan-summary-title"
          describedBy="plan-summary-description"
        >
            <div className="cd-sheet-handle" />
            <div className="cd-plan-icon">
              <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="#228BE6" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
              </svg>
            </div>
            <h3 id="plan-summary-title" className="cd-plan-title">
              {planError || location.state?.setupError
                ? '后续处理未完成'
                : planJob?.status === 'completed'
                  ? '学习规划已生成'
                  : '正在生成学习规划'}
            </h3>
            <p id="plan-summary-description" className="cd-plan-subtitle">
              {planError || location.state?.setupError
                ? planError || location.state.setupError
                : planJob?.status === 'completed'
                  ? `「${location.state?.courseName || course.name}」的学习规划已由服务端生成。`
                  : `「${location.state?.courseName || course.name}」已创建，当前进度 ${planJob?.progress || 0}%。`}
            </p>
            <div className="cd-plan-actions">
              <button
                className="cd-plan-view-btn"
                disabled={planRetrying || (!planError && planJob?.status !== 'completed')}
                onClick={() => {
                  if (planError) retryPlanning();
                  else {
                    setShowPlanSummary(false);
                    navigate(`/course-plan/${id}`);
                  }
                }}
              >
                {planError ? (planRetrying ? '重新生成中...' : '重新生成规划') : '查看完整规划'}
              </button>
              <button className="cd-plan-start-btn" disabled={tasks.length === 0} onClick={() => setShowPlanSummary(false)}>
                {tasks.length > 0 ? '开始学习' : '等待任务生成'}
              </button>
            </div>
        </AccessibleModal>
      )}
    </div>
  );
}
