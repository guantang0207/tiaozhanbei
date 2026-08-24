import { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { getAuthSession, getErrorMessage, isRequestCancelled, login, register } from '../../shared/api/client';
import './AuthPage.css';

const ONBOARDING_KEY = 'zhi-xue-onboarding-done';

export default function AuthPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [mode, setMode] = useState('login');
  const [form, setForm] = useState({ name: '', email: '', password: '', confirmPassword: '' });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    getAuthSession({ signal: controller.signal })
      .then(user => {
        if (user) navigate('/home', { replace: true });
      })
      .catch(error => {
        if (!isRequestCancelled(error)) return;
      });
    return () => controller.abort();
  }, [navigate]);

  const updateField = event => {
    setForm(current => ({ ...current, [event.target.name]: event.target.value }));
    setError('');
  };

  const switchMode = nextMode => {
    setMode(nextMode);
    setError('');
  };

  const handleSubmit = async event => {
    event.preventDefault();
    if (mode === 'register' && form.password !== form.confirmPassword) {
      setError('两次输入的密码不一致');
      return;
    }

    setSubmitting(true);
    setError('');
    try {
      if (mode === 'register') {
        await register({ name: form.name, email: form.email, password: form.password });
      } else {
        await login({ email: form.email, password: form.password });
      }
      localStorage.setItem(ONBOARDING_KEY, '1');
      const destination = location.state?.from?.startsWith('/')
        ? location.state.from
        : '/home';
      navigate(destination, { replace: true });
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="auth-page">
      <div className="auth-brand" aria-label="智学刷题">
        <span className="auth-brand-mark">智</span>
        <div>
          <h1>智学·刷题</h1>
          <p>{mode === 'login' ? '登录后继续你的学习进度' : '创建账号，开始建立学习体系'}</p>
        </div>
      </div>

      <div className="auth-mode" role="tablist" aria-label="登录方式">
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'login'}
          className={mode === 'login' ? 'active' : ''}
          onClick={() => switchMode('login')}
        >
          登录
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'register'}
          className={mode === 'register' ? 'active' : ''}
          onClick={() => switchMode('register')}
        >
          注册
        </button>
      </div>

      <form className="auth-form" onSubmit={handleSubmit}>
        {mode === 'register' && (
          <label>
            <span>昵称</span>
            <input
              name="name"
              value={form.name}
              onChange={updateField}
              autoComplete="name"
              maxLength={80}
              placeholder="请输入昵称"
              required
            />
          </label>
        )}

        <label>
          <span>邮箱</span>
          <input
            name="email"
            type="email"
            value={form.email}
            onChange={updateField}
            autoComplete="email"
            maxLength={320}
            placeholder="name@example.com"
            required
          />
        </label>

        <label>
          <span>密码</span>
          <input
            name="password"
            type="password"
            value={form.password}
            onChange={updateField}
            autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
            minLength={mode === 'register' ? 8 : 1}
            maxLength={128}
            placeholder={mode === 'register' ? '至少 8 位' : '请输入密码'}
            required
          />
        </label>

        {mode === 'register' && (
          <label>
            <span>确认密码</span>
            <input
              name="confirmPassword"
              type="password"
              value={form.confirmPassword}
              onChange={updateField}
              autoComplete="new-password"
              minLength={8}
              maxLength={128}
              placeholder="请再次输入密码"
              required
            />
          </label>
        )}

        <div className="auth-error" role="alert" aria-live="polite">{error}</div>

        <button className="auth-submit" type="submit" disabled={submitting}>
          {submitting ? '提交中...' : mode === 'login' ? '登录' : '创建账号'}
        </button>
      </form>
    </main>
  );
}
