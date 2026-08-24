/* ===== 下拉刷新 Hook =====
 * 使用：const { pullDistance, isRefreshing } = usePullToRefresh(onRefresh);
 * 在页面容器上绑定 onTouchStart/onTouchMove/onTouchEnd
 */
import { useState, useRef, useCallback } from 'react';

const THRESHOLD = 70; // 触发刷新的距离
const MAX_PULL = 100;  // 最大下拉距离

export function usePullToRefresh(onRefresh) {
  const [pullDistance, setPullDistance] = useState(0);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const startYRef = useRef(0);
  const pullingRef = useRef(false);

  const onTouchStart = useCallback((e) => {
    // 只有页面在顶部时才触发下拉
    if (window.scrollY > 0 || isRefreshing) return;
    startYRef.current = e.touches[0].clientY;
    pullingRef.current = true;
  }, [isRefreshing]);

  const onTouchMove = useCallback((e) => {
    if (!pullingRef.current || isRefreshing) return;
    const delta = e.touches[0].clientY - startYRef.current;
    if (delta <= 0) {
      setPullDistance(0);
      return;
    }
    // 阻尼效果
    const dampened = Math.min(MAX_PULL, delta * 0.5);
    setPullDistance(dampened);
  }, [isRefreshing]);

  const onTouchEnd = useCallback(async () => {
    if (!pullingRef.current) return;
    pullingRef.current = false;

    if (pullDistance >= THRESHOLD) {
      setIsRefreshing(true);
      setPullDistance(THRESHOLD);
      try {
        if (onRefresh) await onRefresh();
      } finally {
        setIsRefreshing(false);
        setPullDistance(0);
      }
    } else {
      setPullDistance(0);
    }
  }, [pullDistance, onRefresh]);

  return {
    pullDistance,
    isRefreshing,
    touchHandlers: { onTouchStart, onTouchMove, onTouchEnd },
  };
}
