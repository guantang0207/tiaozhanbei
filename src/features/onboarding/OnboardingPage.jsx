import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import './OnboardingPage.css';

const ONBOARDING_KEY = 'zhi-xue-onboarding-done';

export default function OnboardingPage() {
  const navigate = useNavigate();

  /* 非首次访问 → 进入课程列表，不依赖硬编码示例课程 */
  useEffect(() => {
    if (localStorage.getItem(ONBOARDING_KEY)) {
      navigate('/auth', { replace: true });
    }
  }, [navigate]);

  return (
    <div className="onboarding-page">
      {/* Logo */}
      <div className="onboarding-logo">
        <div className="logo-circles">
          <svg width="120" height="120" viewBox="0 0 120 120">
            <defs>
              <linearGradient id="logoGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#4dabf7" />
                <stop offset="100%" stopColor="#1c7ed6" />
              </linearGradient>
            </defs>
            <circle cx="60" cy="60" r="58" fill="none" stroke="#b8d9f7" strokeWidth="1.5" />
            <circle cx="60" cy="60" r="48" fill="none" stroke="#8ec5f5" strokeWidth="1.5" />
            <circle cx="60" cy="60" r="38" fill="url(#logoGrad)" />
            <text x="60" y="55" textAnchor="middle" fill="#fff" fontSize="20" fontWeight="700" fontFamily="sans-serif">刷题</text>
            <rect x="45" y="62" width="30" height="3" rx="1.5" fill="rgba(255,255,255,0.6)" />
            <rect x="48" y="68" width="24" height="2.5" rx="1.25" fill="rgba(255,255,255,0.4)" />
          </svg>
        </div>
      </div>

      {/* 标题 */}
      <h1 className="onboarding-title">
        智学<span className="dot">·</span>刷题
      </h1>

      {/* 描述 */}
      <p className="onboarding-desc">
        通过 <strong>「刷题 → 错题复盘 → 变式巩固」</strong>
        <br />
        将碎片化知识转化为体系化能力
      </p>

      {/* CTA 按钮 */}
      <button
        className="btn btn-primary btn-large onboarding-btn"
        onClick={() => {
          localStorage.setItem(ONBOARDING_KEY, '1');
          navigate('/auth');
        }}
      >
        选择课程开始
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
          <line x1="5" y1="12" x2="19" y2="12" />
          <polyline points="12 5 19 12 12 19" />
        </svg>
      </button>
    </div>
  );
}
