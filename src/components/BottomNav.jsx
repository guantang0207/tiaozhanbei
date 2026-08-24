import { useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import './BottomNav.css';

export default function BottomNav() {
  const navigate = useNavigate();
  const location = useLocation();
  const courseMatch = location.pathname.match(/^\/course\/([^/]+)/);
  const currentCourseId = courseMatch?.[1];
  const recentCourseId = currentCourseId || localStorage.getItem('zhixue:last-course:v1');

  useEffect(() => {
    if (currentCourseId) localStorage.setItem('zhixue:last-course:v1', currentCourseId);
  }, [currentCourseId]);

  /* 底部 Tab 定义：path 为静态路径，"学习"使用 getPath 动态计算 */
  const tabs = [
    { key: 'home', label: '首页', icon: 'home',
      getPath: () => '/home',
      isActive: () => location.pathname === '/home',
    },
    { key: 'study', label: '学习', icon: 'study',
      getPath: () => location.pathname.startsWith('/course/')
        ? location.pathname
        : recentCourseId ? `/course/${recentCourseId}` : '/home',
      isActive: () => location.pathname.startsWith('/course/'),
    },
    { key: 'wrong', label: '错题本', icon: 'wrong',
      getPath: () => '/wrong-answers',
      isActive: () => location.pathname.startsWith('/wrong-'),
    },
    { key: 'graph', label: '知识图谱', icon: 'graph',
      getPath: () => recentCourseId ? `/knowledge-graph/${recentCourseId}` : '/knowledge-graph',
      isActive: () => location.pathname.startsWith('/knowledge-graph'),
    },
    { key: 'profile', label: '我的', icon: 'profile',
      getPath: () => '/profile',
      isActive: () => location.pathname === '/profile',
    },
  ];

  return (
    <nav className="bottom-nav" aria-label="主导航">
      {tabs.map((tab) => {
        const active = tab.isActive();
        return (
          <button
            key={tab.key}
            className={`nav-item ${active ? 'active' : ''}`}
            onClick={() => navigate(tab.getPath())}
            aria-current={active ? 'page' : undefined}
          >
            <span className="nav-icon">
              <TabIcon name={tab.icon} active={active} />
            </span>
            <span className="nav-label">{tab.label}</span>
          </button>
        );
      })}
    </nav>
  );
}

function TabIcon({ name, active }) {
  const color = active ? '#228be6' : '#7a8fa6';
  switch (name) {
    case 'home':
      return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
          <polyline points="9 22 9 12 15 12 15 22" />
        </svg>
      );
    case 'study':
      return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
          <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
          <line x1="8" y1="7" x2="16" y2="7" />
          <line x1="8" y1="11" x2="14" y2="11" />
        </svg>
      );
    case 'wrong':
      return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <polyline points="14 2 14 8 20 8" />
          <line x1="16" y1="13" x2="8" y2="13" />
          <line x1="16" y1="17" x2="8" y2="17" />
          <polyline points="10 9 9 9 8 9" />
        </svg>
      );
    case 'graph':
      return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="5" r="3" />
          <circle cx="5" cy="19" r="3" />
          <circle cx="19" cy="19" r="3" />
          <line x1="10" y1="7.5" x2="7" y2="16.5" />
          <line x1="14" y1="7.5" x2="17" y2="16.5" />
          <line x1="6.5" y1="16" x2="17.5" y2="16" />
        </svg>
      );
    case 'profile':
      return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
          <circle cx="12" cy="7" r="4" />
        </svg>
      );
    default:
      return null;
  }
}
