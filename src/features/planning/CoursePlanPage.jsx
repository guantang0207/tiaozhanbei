import { useState, useEffect, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { getCoursePlan, isRequestCancelled } from '../../shared/api/client';
import { RequestError, RequestEmpty } from '../../components/RequestState';
import useAbortableLoader from '../../hooks/useAbortableLoader';
import './CoursePlanPage.css';

export default function CoursePlanPage() {
  const navigate = useNavigate();
  const { id } = useParams();
  const [plan, setPlan] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadPlan = useCallback(async ({ signal } = {}) => {
    setLoading(true);
    setError(null);
    try {
      const data = await getCoursePlan(id, { signal });
      setPlan(data);
    } catch (requestError) {
      if (isRequestCancelled(requestError)) return;
      setPlan(null);
      setError(requestError);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [id]);
  const startLoad = useAbortableLoader(loadPlan);

  useEffect(() => {
    void startLoad();
  }, [startLoad]);

  if (loading) {
    return (
      <div className="cp-page">
        <div className="cp-nav">
          <button className="cp-back" onClick={() => navigate(-1)} aria-label="返回">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#228BE6" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="15 18 9 12 15 6" />
            </svg>
            返回
          </button>
          <span className="cp-nav-title">课程规划</span>
          <div style={{ width: 50 }} />
        </div>
        <div className="cp-skeleton">
          <div className="cp-skeleton-line" />
          <div className="cp-skeleton-card" />
          <div className="cp-skeleton-card" />
          <div className="cp-skeleton-card" />
        </div>
      </div>
    );
  }

  return (
    <div className="cp-page">
      <div className="cp-nav">
        <button className="cp-back" onClick={() => navigate(-1)} aria-label="返回">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#228BE6" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="15 18 9 12 15 6" />
          </svg>
          返回
        </button>
        <span className="cp-nav-title">课程规划</span>
        <div style={{ width: 50 }} />
      </div>

      {error ? (
        <RequestError error={error} onRetry={startLoad} title="课程规划加载失败" />
      ) : !plan?.stages?.length ? (
        <RequestEmpty title="暂无学习规划" description="规划尚未生成或仍在处理中，请稍后重试。" />
      ) : (
        <div className="cp-content">
          <h3 className="cp-course-name">{plan.courseName}</h3>
          {plan.mastery !== undefined && (
            <div className="cp-mastery-bar">
              <span className="cp-mastery-label">总体掌握度</span>
              <div className="cp-mastery-track">
                <div className="cp-mastery-fill" style={{ width: `${plan.mastery}%` }} />
              </div>
              <span className="cp-mastery-val">{plan.mastery}%</span>
            </div>
          )}
          <div className="cp-stages">
            {plan.stages.map((stage, i) => (
              <div key={i} className={`cp-stage ${stage.status || ''}`}>
                <div className="cp-timeline">
                  <div className={`cp-timeline-dot ${stage.status || 'pending'}`}>
                    {stage.status === 'done' ? (
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                        <polyline points="20 6 9 17 4 12" />
                      </svg>
                    ) : (
                      <span className="cp-dot-num">{i + 1}</span>
                    )}
                  </div>
                  {i < plan.stages.length - 1 && <div className={`cp-timeline-line ${stage.status === 'done' ? 'done' : ''}`} />}
                </div>

                <div className={`cp-stage-card ${stage.status === 'done' ? 'done' : ''} ${stage.status === 'doing' ? 'doing' : ''}`}>
                  <div className="cp-stage-header">
                    <span className="cp-stage-week">{stage.week}</span>
                    <span className="cp-stage-title">{stage.title}</span>
                    {stage.status === 'done' && <span className="cp-stage-badge done">已完成</span>}
                    {stage.status === 'doing' && <span className="cp-stage-badge doing">进行中</span>}
                  </div>
                  <div className="cp-stage-body">
                    <div className="cp-stage-row">
                      <span className="cp-stage-label">知识点</span>
                      <div className="cp-point-tags">
                        {(stage.points || [stage.desc]).map((p, j) => (
                          <span key={j} className="cp-point-tag">{p}</span>
                        ))}
                      </div>
                    </div>
                    <div className="cp-stage-row">
                      <span className="cp-stage-label">题量</span>
                      <span className="cp-stage-value">{stage.questions ?? 0} 题</span>
                    </div>
                    <div className="cp-stage-row">
                      <span className="cp-stage-label">时长</span>
                      <span className="cp-stage-value">预计 {stage.duration}</span>
                    </div>
                    {stage.progress !== undefined && stage.progress > 0 && (
                      <div className="cp-stage-row">
                        <span className="cp-stage-label">进度</span>
                        <div className="cp-stage-progress">
                          <div className="cp-stage-progress-track">
                            <div className="cp-stage-progress-fill" style={{ width: `${stage.progress}%` }} />
                          </div>
                          <span className="cp-stage-progress-text">{stage.progress}%</span>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="cp-footer">
        规划由系统根据课程目标生成，可随学习进度动态调整
      </div>
    </div>
  );
}
