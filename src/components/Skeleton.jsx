/* ===== 通用骨架屏组件 =====
 * 用于页面加载状态，替代"加载中..."文字。
 */

/* 卡片骨架屏 */
export function CardSkeleton({ lines = 3 }) {
  return (
    <div className="skeleton-card">
      <div className="skeleton-line skeleton-line-title" />
      {Array.from({ length: lines }).map((_, i) => (
        <div key={i} className="skeleton-line" style={{ width: `${80 - i * 15}%` }} />
      ))}
    </div>
  );
}

/* 课程卡片骨架屏 */
export function CourseCardSkeleton() {
  return (
    <div className="skeleton-course-card">
      <div className="skeleton-line skeleton-line-title" />
      <div className="skeleton-progress-bar" />
      <div className="skeleton-line" style={{ width: '60%', height: '10px' }} />
    </div>
  );
}

/* 列表项骨架屏 */
export function ListSkeleton({ count = 3 }) {
  return (
    <>
      {Array.from({ length: count }).map((_, i) => (
        <CardSkeleton key={i} lines={2} />
      ))}
    </>
  );
}

/* 题目骨架屏 */
export function QuestionSkeleton() {
  return (
    <div className="skeleton-question">
      <div className="skeleton-line" style={{ width: '30%', height: '14px', marginBottom: '16px' }} />
      <div className="skeleton-line skeleton-line-title" />
      <div className="skeleton-line" style={{ width: '90%' }} />
      <div className="skeleton-option" />
      <div className="skeleton-option" />
      <div className="skeleton-option" />
      <div className="skeleton-option" />
    </div>
  );
}
