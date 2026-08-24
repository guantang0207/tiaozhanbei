import { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { getCourses, isRequestCancelled } from '../../shared/api/client';
import { CourseCardSkeleton } from '../../components/Skeleton';
import { RequestError } from '../../components/RequestState';
import AccessibleModal from '../../components/AccessibleModal';
import { usePullToRefresh } from '../../hooks/usePullToRefresh';
import useAbortableLoader from '../../hooks/useAbortableLoader';
import '../../components/Skeleton.css';
import './HomePage.css';

export default function HomePage() {
  const navigate = useNavigate();
  const [courses, setCourses] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [showAllCourses, setShowAllCourses] = useState(false);
  const refreshControllerRef = useRef(null);

  const loadCourses = useCallback(async ({ showLoading = true, signal } = {}) => {
    if (showLoading) setLoading(true);
    setError(null);
    try {
      const data = await getCourses({ signal });
      setCourses(Array.isArray(data) ? data : (data?.items || []));
    } catch (requestError) {
      if (isRequestCancelled(requestError)) return;
      setCourses([]);
      setError(requestError);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);
  const startLoad = useAbortableLoader(loadCourses);

  useEffect(() => {
    void startLoad();
    return () => {
      refreshControllerRef.current?.abort();
      refreshControllerRef.current = null;
    };
  }, [startLoad]);

  const recentCourses = courses.slice(0, 3);

  const handleRefresh = useCallback(async () => {
    refreshControllerRef.current?.abort();
    const controller = new AbortController();
    refreshControllerRef.current = controller;
    try {
      await loadCourses({ showLoading: false, signal: controller.signal });
    } finally {
      if (refreshControllerRef.current === controller) {
        refreshControllerRef.current = null;
      }
    }
  }, [loadCourses]);

  const { pullDistance, isRefreshing, touchHandlers } = usePullToRefresh(handleRefresh);
  const pullPercent = Math.min(100, (pullDistance / 70) * 100);

  return (
    <div className="page" {...touchHandlers}>
      {/* 下拉刷新指示器 */}
      {(pullDistance > 0 || isRefreshing) && (
        <div className="ptr-indicator" style={{ height: isRefreshing ? 50 : pullDistance }}>
          <svg
            width="24"
            height="24"
            viewBox="0 0 24 24"
            fill="none"
            stroke="var(--primary)"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            style={{
              transform: `rotate(${pullPercent * 3.6}deg)`,
              animation: isRefreshing ? 'spin 0.8s linear infinite' : 'none',
            }}
          >
            <path d="M21 12a9 9 0 1 1-6.219-8.56" />
          </svg>
          <span className="ptr-text">{isRefreshing ? '刷新中...' : pullPercent >= 100 ? '释放刷新' : '下拉刷新'}</span>
        </div>
      )}
      {/* Header */}
      <div className="page-header">
        <h1>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--primary)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
            <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
          </svg>
          学习工作台
        </h1>
        <button className="btn-icon" onClick={() => navigate('/profile')} aria-label="个人中心">
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="var(--text-dark)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
            <circle cx="12" cy="7" r="4" />
          </svg>
        </button>
      </div>

      <div className="page-body">
        {/* 新建课程 */}
        <button className="btn btn-primary btn-large home-create-btn" onClick={() => navigate('/new-course')}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
            <line x1="12" y1="5" x2="12" y2="19" />
            <line x1="5" y1="12" x2="19" y2="12" />
          </svg>
          新建课程
        </button>

        {/* 最近学习 */}
        <div className="recent-section">
          <div className="recent-header">
            <h2 className="section-title">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--primary)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <polyline points="12 6 12 12 16 14" />
              </svg>
              最近学习
            </h2>
            {courses.length > 0 && (
              <button className="view-all" onClick={() => setShowAllCourses(true)}>全部 →</button>
            )}
          </div>

          {loading ? (
            <div className="courses-scroll hide-scrollbar">
              <CourseCardSkeleton />
              <CourseCardSkeleton />
              <CourseCardSkeleton />
            </div>
          ) : error ? (
            <RequestError error={error} onRetry={startLoad} title="课程加载失败" />
          ) : courses.length > 0 ? (
            <div className="courses-scroll hide-scrollbar">
              {recentCourses.map((course) => (
                <button
                  type="button"
                  key={course.id}
                  className="course-card card"
                  onClick={() => navigate(`/course/${course.id}`)}
                >
                  <h3 className="card-title">{course.name}</h3>
                  <div className="card-progress-row">
                    <div className="progress-track" style={{ flex: 1 }}>
                      <div className="progress-fill" style={{ width: `${course.progress}%` }} />
                    </div>
                    <span className="progress-text">{course.progress}%</span>
                  </div>
                  <div className="card-meta">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--text-light)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <circle cx="12" cy="12" r="10" />
                      <polyline points="12 6 12 12 16 14" />
                    </svg>
                    <span>{course.time}</span>
                    <span className="card-divider">·</span>
                    <span>{course.chapters} 章</span>
                  </div>
                </button>
              ))}
            </div>
          ) : (
            <div className="empty-state">
              <svg width="80" height="80" viewBox="0 0 80 80" fill="none">
                <rect x="16" y="8" width="48" height="56" rx="6" stroke="var(--text-light)" strokeWidth="2" opacity="0.3" />
                <path d="M28 28h24M28 36h18M28 44h12" stroke="var(--text-light)" strokeWidth="2" strokeLinecap="round" opacity="0.3" />
                <circle cx="52" cy="52" r="16" fill="var(--primary-bg)" opacity="0.6" />
                <line x1="52" y1="46" x2="52" y2="58" stroke="var(--primary)" strokeWidth="2.5" strokeLinecap="round" />
                <line x1="46" y1="52" x2="58" y2="52" stroke="var(--primary)" strokeWidth="2.5" strokeLinecap="round" />
              </svg>
              <p>还没有创建课程<br />点击上方按钮开始你的学习吧</p>
            </div>
          )}
        </div>
      </div>

      {/* 全部课程底部弹层 */}
      {showAllCourses && (
        <AccessibleModal
          overlayClassName="sheet-overlay"
          className="sheet-panel"
          onClose={() => setShowAllCourses(false)}
          labelledBy="all-courses-title"
        >
            <div className="sheet-handle" />
            <h3 id="all-courses-title" className="sheet-title">全部课程</h3>
            {courses.length === 0 ? (
              <div className="sheet-empty">暂无课程</div>
            ) : (
              <div className="sheet-list">
                {courses.map(c => (
                  <button
                    type="button"
                    key={c.id}
                    className="sheet-course-item"
                    onClick={() => { navigate(`/course/${c.id}`); setShowAllCourses(false); }}
                  >
                    <div className="sheet-course-name">{c.name}</div>
                    <div className="sheet-course-meta">
                      <div className="mini-progress-track">
                        <div className="mini-progress-fill" style={{ width: `${c.progress}%` }} />
                      </div>
                      <span>{c.progress}%</span>
                      <span className="card-divider">·</span>
                      <span>{c.time}</span>
                    </div>
                  </button>
                ))}
              </div>
            )}
            <button className="sheet-close-btn" onClick={() => setShowAllCourses(false)}>关闭</button>
        </AccessibleModal>
      )}
    </div>
  );
}
