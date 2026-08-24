import { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { getUserProfile, getUserStats, logout, getErrorMessage, isRequestCancelled } from '../../shared/api/client';
import { useToast } from '../../components/Toast';
import AccessibleModal from '../../components/AccessibleModal';
import { clearLocalLearningCache } from '../../hooks/useStudyTimeReporter';
import useAbortableLoader from '../../hooks/useAbortableLoader';
import { CardSkeleton } from '../../components/Skeleton';
import { RequestError } from '../../components/RequestState';
import '../../components/Skeleton.css';
import './ProfilePage.css';

export default function ProfilePage() {
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [showClearConfirm, setShowClearConfirm] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [showAbout, setShowAbout] = useState(false);
  const [realStats, setRealStats] = useState({ totalTime: '0min', totalQuestions: 0, courses: 0 });

  const loadProfile = useCallback(async ({ signal } = {}) => {
    setLoading(true);
    setError(null);
    try {
      const [profileData, statsData] = await Promise.all([
        getUserProfile({ signal }),
        getUserStats({ signal }),
      ]);
      setProfile(profileData);
      setRealStats({
        totalTime: statsData?.totalTime || '0min',
        totalQuestions: statsData?.totalQuestions || 0,
        courses: statsData?.courses || 0,
      });
    } catch (requestError) {
      if (isRequestCancelled(requestError)) return;
      setProfile(null);
      setError(requestError);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);
  const startLoad = useAbortableLoader(loadProfile);

  useEffect(() => {
    void startLoad();
  }, [startLoad]);

  const handleLogout = async () => {
    try {
      await logout();
      showToast('已退出登录', 'warning');
      navigate('/auth', { replace: true });
    } catch (requestError) {
      showToast(getErrorMessage(requestError), 'error');
    }
  };

  const handleClearCache = async () => {
    setClearing(true);
    clearLocalLearningCache();
    setClearing(false);
    showToast('当前设备的页面缓存已清除');
    setShowClearConfirm(false);
  };

  if (loading) {
    return (
      <div className="page">
        <div className="page-header">
          <button className="btn-icon" onClick={() => navigate('/home')} aria-label="返回首页">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--text-dark)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="15 18 9 12 15 6" />
            </svg>
          </button>
          <h1>个人中心</h1>
          <div style={{ width: 40 }} />
        </div>
        <div className="page-body"><CardSkeleton lines={3} /></div>
      </div>
    );
  }

  if (error || !profile) return <RequestError error={error} onRetry={startLoad} title="个人信息加载失败" />;

  return (
    <div className="page">
      <div className="page-header">
        <button className="btn-icon" onClick={() => navigate('/home')} aria-label="返回首页">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--text-dark)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="15 18 9 12 15 6" />
          </svg>
        </button>
        <h1>个人中心</h1>
        <div style={{ width: 40 }} />
      </div>

      <div className="page-body">
        {/* 用户信息 */}
        <div className="profile-card card">
          <div className="profile-avatar">
            <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
              <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
              <circle cx="12" cy="7" r="4" />
            </svg>
          </div>
          <div className="profile-info">
            <span className="profile-name">{profile.name}</span>
            <span className="profile-status">已登录</span>
          </div>
          <button className="profile-logout-btn" onClick={handleLogout}>退出</button>
        </div>

        {/* 统计数据 */}
        <div className="stats-grid">
          <div className="stats-cell">
            <span className="stats-number">{realStats.totalTime}</span>
            <span className="stats-desc">累计学习时长</span>
          </div>
          <div className="stats-cell">
            <span className="stats-number">{realStats.totalQuestions}</span>
            <span className="stats-desc">累计做题</span>
          </div>
          <div className="stats-cell">
            <span className="stats-number">{realStats.courses}</span>
            <span className="stats-desc">创建课程</span>
          </div>
        </div>

        {/* 菜单 */}
        <div className="menu-list">
          <button className="menu-item" onClick={() => setShowClearConfirm(true)}>
            <div className="menu-left">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--warning)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="3 6 5 6 21 6" />
                <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
              </svg>
              <span>清除本地缓存</span>
            </div>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--text-light)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="9 18 15 12 9 6" />
            </svg>
          </button>
          <button className="menu-item" onClick={() => setShowAbout(true)}>
            <div className="menu-left">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--text-mid)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <line x1="12" y1="16" x2="12" y2="12" />
                <line x1="12" y1="8" x2="12.01" y2="8" />
              </svg>
              <span>关于我们</span>
            </div>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--text-light)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="9 18 15 12 9 6" />
            </svg>
          </button>
        </div>
      </div>

      {/* 清除缓存确认弹窗 */}
      {showClearConfirm && (
        <AccessibleModal
          overlayClassName="pf-modal-overlay"
          className="pf-modal"
          onClose={() => setShowClearConfirm(false)}
          labelledBy="clear-cache-title"
          describedBy="clear-cache-description"
        >
            <div className="pf-modal-icon">
              <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="#f59e0b" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="3 6 5 6 21 6" />
                <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
              </svg>
            </div>
            <p id="clear-cache-title" className="pf-modal-title">确认清除当前设备缓存？</p>
            <p id="clear-cache-description" className="pf-modal-desc">仅清除最近课程和未完成表单等浏览器缓存；服务端课程、题目、学习记录和运行中任务不会删除。</p>
            <div className="pf-modal-btns">
              <button className="pf-modal-cancel" onClick={() => setShowClearConfirm(false)}>取消</button>
              <button className="pf-modal-confirm" onClick={handleClearCache} disabled={clearing}>
                {clearing ? '清除中...' : '确认清除'}
              </button>
            </div>
        </AccessibleModal>
      )}

      {/* 关于我们弹窗 */}
      {showAbout && (
        <AccessibleModal
          overlayClassName="pf-modal-overlay"
          className="pf-modal"
          onClose={() => setShowAbout(false)}
          labelledBy="about-title"
        >
            <div className="pf-modal-icon">
              <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="#228BE6" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z" />
                <path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z" />
              </svg>
            </div>
            <p id="about-title" className="pf-modal-title">智学·刷题</p>
            <p className="pf-modal-desc">
              自主学习人群的移动端刷题平台<br />
              刷题 → 错题复盘 → 变式巩固<br /><br />
              <span style={{ fontSize: 12, color: '#aaa' }}>版本 1.0.0</span>
            </p>
            <div className="pf-modal-btns">
              <button className="pf-modal-confirm" style={{ background: '#228BE6' }} onClick={() => setShowAbout(false)}>
                知道了
              </button>
            </div>
        </AccessibleModal>
      )}
    </div>
  );
}
