import { useState, useEffect, useRef, useCallback } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { getWrongAnswers, isRequestCancelled } from '../../shared/api/client';
import { CardSkeleton } from '../../components/Skeleton';
import { RequestError } from '../../components/RequestState';
import { usePullToRefresh } from '../../hooks/usePullToRefresh';
import useAbortableLoader from '../../hooks/useAbortableLoader';
import '../../components/Skeleton.css';
import './WrongAnswersPage.css';

const PAGE_SIZE = 10; // 每页加载10条

export default function WrongAnswersPage() {
  const navigate = useNavigate();
  const { id: courseId } = useParams();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [reviewedCount, setReviewedCount] = useState(0);
  const [total, setTotal] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreError, setLoadMoreError] = useState(null);
  const sentinelRef = useRef(null);
  const nextPageRef = useRef(2);
  const loadMoreControllerRef = useRef(null);
  const refreshControllerRef = useRef(null);

  const loadData = useCallback(async ({ showLoading = true, signal } = {}) => {
    if (showLoading) setLoading(true);
    loadMoreControllerRef.current?.abort();
    setError(null);
    setLoadMoreError(null);
    try {
      const data = await getWrongAnswers(courseId, { page: 1, pageSize: PAGE_SIZE, signal });
      setItems(data.items);
      setReviewedCount(data.reviewedCount || 0);
      setTotal(data.total);
      nextPageRef.current = 2;
    } catch (requestError) {
      if (isRequestCancelled(requestError)) return;
      setItems([]);
      setReviewedCount(0);
      setTotal(0);
      setError(requestError);
    } finally {
      if (!signal?.aborted) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [courseId]);
  const startLoad = useAbortableLoader(loadData);

  useEffect(() => {
    void startLoad();
    return () => {
      loadMoreControllerRef.current?.abort();
      loadMoreControllerRef.current = null;
      refreshControllerRef.current?.abort();
      refreshControllerRef.current = null;
    };
  }, [startLoad]);

  const handleRefresh = useCallback(async () => {
    refreshControllerRef.current?.abort();
    const controller = new AbortController();
    refreshControllerRef.current = controller;
    setRefreshing(true);
    try {
      await loadData({ showLoading: false, signal: controller.signal });
    } finally {
      if (refreshControllerRef.current === controller) {
        refreshControllerRef.current = null;
      }
    }
  }, [loadData]);

  const { pullDistance, isRefreshing: isPullRefreshing, touchHandlers } = usePullToRefresh(handleRefresh);
  const pullPercent = Math.min(100, (pullDistance / 70) * 100);

  const sortedItems = items;
  const visibleItems = items;
  const hasMore = items.length < total;
  const progressPercent = total > 0 ? Math.round((reviewedCount / total) * 100) : 0;
  const planCourseId = courseId || localStorage.getItem('zhixue:last-course:v1');

  const loadMore = useCallback(async () => {
    if (loadingMore || items.length >= total) return;
    const controller = new AbortController();
    loadMoreControllerRef.current?.abort();
    loadMoreControllerRef.current = controller;
    setLoadingMore(true);
    setLoadMoreError(null);
    const page = nextPageRef.current;
    try {
      const data = await getWrongAnswers(courseId, {
        page,
        pageSize: PAGE_SIZE,
        signal: controller.signal,
      });
      setItems(previous => {
        const existingIds = new Set(previous.map(item => item.id));
        return [...previous, ...data.items.filter(item => !existingIds.has(item.id))];
      });
      setReviewedCount(data.reviewedCount || 0);
      setTotal(data.total);
      nextPageRef.current = page + 1;
    } catch (requestError) {
      if (!isRequestCancelled(requestError)) setLoadMoreError(requestError);
    } finally {
      if (loadMoreControllerRef.current === controller) {
        loadMoreControllerRef.current = null;
        setLoadingMore(false);
      }
    }
  }, [courseId, items.length, loadingMore, total]);

  // 上滑加载更多 — IntersectionObserver
  useEffect(() => {
    if (!hasMore || loading) return;
    const sentinel = sentinelRef.current;
    if (!sentinel) return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0].isIntersecting) {
          void loadMore();
        }
      },
      { threshold: 0.1 }
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [hasMore, loadMore, loading]);

  if (loading) {
    return (
      <div className="page">
        <div className="page-header">
          <button className="btn-icon" onClick={() => navigate(-1)} aria-label="返回">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--text-dark)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="15 18 9 12 15 6" />
            </svg>
          </button>
          <h1>错题本</h1>
          <div style={{ width: 40 }} />
        </div>
        <div className="page-body">
          <CardSkeleton lines={2} />
          <CardSkeleton lines={2} />
          <CardSkeleton lines={2} />
        </div>
      </div>
    );
  }

  return (
    <div className="page" {...touchHandlers}>
      {/* 下拉刷新指示器 */}
      {(pullDistance > 0 || isPullRefreshing) && (
        <div className="ptr-indicator" style={{ height: isPullRefreshing ? 50 : pullDistance }}>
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
              animation: isPullRefreshing ? 'spin 0.8s linear infinite' : 'none',
            }}
          >
            <path d="M21 12a9 9 0 1 1-6.219-8.56" />
          </svg>
          <span className="ptr-text">{isPullRefreshing ? '刷新中...' : pullPercent >= 100 ? '释放刷新' : '下拉刷新'}</span>
        </div>
      )}
      <div className="page-header">
        <button className="btn-icon" onClick={() => navigate(-1)} aria-label="返回">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--text-dark)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="15 18 9 12 15 6" />
          </svg>
        </button>
        <h1>错题本</h1>
        <div style={{ width: 40 }} />
      </div>

      {error && <RequestError error={error} onRetry={startLoad} title="错题本加载失败" />}

      {/* 当日完成度进度条 */}
      {!error && sortedItems.length > 0 && (
        <button
          type="button"
          className="wa-progress-wrap"
          disabled={!planCourseId}
          onClick={() => planCourseId && navigate(`/course-plan/${planCourseId}`)}
          title={planCourseId ? '查看课程规划' : '请先从具体课程进入错题本'}
        >
          <div className="wa-progress-outer">
            <div className="wa-progress-fill" style={{ width: `${progressPercent}%` }} />
          </div>
          <span className="wa-progress-text">已复习 {reviewedCount}/{total}</span>
        </button>
      )}

      {/* 刷新按钮 */}
      {!error && <div className="wa-refresh-bar">
        <button className="wa-refresh-btn" onClick={handleRefresh} disabled={refreshing}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--text-light)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ animation: refreshing ? 'spin 1s linear infinite' : 'none' }}>
            <path d="M21 12a9 9 0 1 1-6.219-8.56" />
          </svg>
          {refreshing ? '刷新中...' : '刷新'}
        </button>
        <span className="wa-total-count">共 {total} 道错题</span>
      </div>}

      {!error && <div className="page-body">
        {sortedItems.length === 0 ? (
          <div className="empty-state">
            <svg width="80" height="80" viewBox="0 0 80 80" fill="none">
              <path d="M44 20H24a8 8 0 0 0-8 8v32a8 8 0 0 0 8 8h32a8 8 0 0 0 8-8V40" stroke="var(--text-light)" strokeWidth="2" opacity="0.3" />
              <polyline points="44 20 44 40 56 40" stroke="var(--text-light)" strokeWidth="2" opacity="0.3" />
              <circle cx="40" cy="44" r="8" fill="#e6f9ee" />
              <polyline points="36 44 39 47 44 42" stroke="#22c55e" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <p>暂无错题，继续保持哦</p>
          </div>
        ) : (
          <>
            {visibleItems.map((item) => (
              <button
                type="button"
                key={item.id}
                className="wrong-item card"
                onClick={() => navigate(`/wrong-redo/${item.id}`)}
              >
                <div className="wrong-topic">{item.topic}</div>
                <div className="wrong-meta">
                  {/* 展示知识点（如有） */}
                  {item.knowledgePoints && item.knowledgePoints.length > 0 ? (
                    item.knowledgePoints.slice(0, 2).map((kp, i) => (
                      <span key={i} className="wrong-tag">{kp}</span>
                    ))
                  ) : (
                    <span className="wrong-tag">{item.tag}</span>
                  )}
                  <span className="wrong-date">{item.date}</span>
                  <span className="wrong-action">点击重做 →</span>
                </div>
              </button>
            ))}

            {/* 上滑加载更多哨兵 */}
            {hasMore && !loadMoreError && (
              <div ref={sentinelRef} className="wa-load-more">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--text-light)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ animation: 'spin 1s linear infinite' }}>
                  <path d="M21 12a9 9 0 1 1-6.219-8.56" />
                </svg>
                <span>{loadingMore ? '正在加载更多...' : '上滑加载更多...'}</span>
              </div>
            )}

            {hasMore && loadMoreError && (
              <div className="wa-load-more" role="alert">
                <span>更多错题加载失败</span>
                <button type="button" className="wa-refresh-btn" onClick={loadMore}>
                  重试
                </button>
              </div>
            )}

            {/* 全部加载完提示 */}
            {!hasMore && sortedItems.length > PAGE_SIZE && (
              <div className="wa-load-done">已加载全部错题</div>
            )}
          </>
        )}
        {/* 提示：累计10道错题提示复习 */}
        {sortedItems.length >= 10 && (
          <div className="wa-review-tip">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#f59e0b" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M10.29 3.86L1.82 18a2 2 0 0 1 1.71 3h16.94a2 2 0 0 1 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
              <line x1="12" y1="9" x2="12" y2="13" />
              <line x1="12" y1="17" x2="12.01" y2="17" />
            </svg>
            已累计 {sortedItems.length} 道错题，建议尽快复习错题本
          </div>
        )}
      </div>}
    </div>
  );
}
