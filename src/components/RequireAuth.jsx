import { useCallback, useEffect, useState } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { AUTH_REQUIRED_EVENT, getAuthSession, isRequestCancelled } from '../shared/api/client';
import useAbortableLoader from '../hooks/useAbortableLoader';
import { RequestError } from './RequestState';
import './RequireAuth.css';

export default function RequireAuth() {
  const location = useLocation();
  const [status, setStatus] = useState('loading');
  const [error, setError] = useState(null);

  const checkSession = useCallback(async ({ signal } = {}) => {
    setStatus('loading');
    setError(null);
    try {
      const user = await getAuthSession({ signal });
      setStatus(user ? 'authenticated' : 'anonymous');
    } catch (requestError) {
      if (isRequestCancelled(requestError)) return;
      if ([2002, 2003, 2004, 2006].includes(requestError?.code)) {
        setStatus('anonymous');
      } else {
        setError(requestError);
        setStatus('error');
      }
    }
  }, []);
  const startSessionCheck = useAbortableLoader(checkSession);

  useEffect(() => {
    void startSessionCheck();
    const requireLogin = () => setStatus('anonymous');
    window.addEventListener(AUTH_REQUIRED_EVENT, requireLogin);
    return () => window.removeEventListener(AUTH_REQUIRED_EVENT, requireLogin);
  }, [startSessionCheck]);

  if (status === 'loading') {
    return (
      <div className="auth-checking" role="status" aria-live="polite">
        <span className="auth-checking-spinner" />
        <span>正在确认登录状态</span>
      </div>
    );
  }

  if (status === 'anonymous') {
    const from = `${location.pathname}${location.search}${location.hash}`;
    return <Navigate to="/auth" replace state={{ from }} />;
  }

  if (status === 'error') {
    return <RequestError error={error} onRetry={startSessionCheck} title="登录状态检查失败" />;
  }

  return <Outlet />;
}
