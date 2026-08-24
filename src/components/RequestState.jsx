import { getErrorMessage } from '../shared/api/client';
import './RequestState.css';

export function RequestError({ error, onRetry, title = '数据加载失败' }) {
  return (
    <div className="request-state" role="alert">
      <div className="request-state-icon">!</div>
      <h2>{title}</h2>
      <p>{getErrorMessage(error)}</p>
      {onRetry && <button onClick={onRetry}>重新加载</button>}
    </div>
  );
}

export function RequestEmpty({ title, description, action }) {
  return (
    <div className="request-state request-state-empty">
      <div className="request-state-empty-icon" aria-hidden="true">◇</div>
      <h2>{title}</h2>
      {description && <p>{description}</p>}
      {action}
    </div>
  );
}
