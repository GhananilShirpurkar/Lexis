import React, { useState, useEffect } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import apiClient from '../api/client';
import ProfileDropdown from './ProfileDropdown';
import AlertsDropdown from './AlertsDropdown';
import {
  LexisLogo,
  PanelLeft,
  Search,
  Library,
  Settings as SettingsIcon,
  User,
  CreditCard,
  Terminal,
  Plus,
  Sun,
  Moon,
  Monitor,
} from './icons';

const SIDEBAR_STORAGE_KEY = 'lexis_sidebar_open';

const readStoredSidebar = () => {
  if (typeof window === 'undefined') return true;
  if (window.innerWidth < 768) return false;
  const saved = localStorage.getItem(SIDEBAR_STORAGE_KEY);
  return saved === null ? true : saved === 'true';
};

const AppShell = ({
  title,
  titleBadge = null,
  headerRight = null,
  sidebarContent = null,
  sidebarOpen: controlledSidebarOpen,
  onToggleSidebar: controlledToggle,
  onBrandClick = null,
  banners = null,
  rightPanel = null,
  scrollable = true,
  showDefaultAlerts = true,
  children,
}) => {
  const { user, logout } = useAuth();
  const { theme, setTheme } = useTheme();
  const location = useLocation();
  const navigate = useNavigate();

  const [internalOpen, setInternalOpen] = useState(readStoredSidebar);
  const [alerts, setAlerts] = useState([]);

  const isControlled = typeof controlledSidebarOpen === 'boolean';
  const sidebarOpen = isControlled ? controlledSidebarOpen : internalOpen;

  const setOpen = (next) => {
    const val = typeof next === 'function' ? next(sidebarOpen) : next;
    if (isControlled && controlledToggle) {
      if (val !== sidebarOpen) controlledToggle();
    } else {
      setInternalOpen(val);
      if (typeof window !== 'undefined' && window.innerWidth >= 768) {
        localStorage.setItem(SIDEBAR_STORAGE_KEY, String(val));
      }
    }
  };

  useEffect(() => {
    if (!showDefaultAlerts || headerRight) return;
    let cancelled = false;
    apiClient
      .get('/notifications')
      .then((res) => {
        if (!cancelled) {
          setAlerts((res.data || []).filter((n) => n.status !== 'read'));
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [showDefaultAlerts, headerRight]);

  const handleDismissAlert = async (id, e) => {
    if (e) e.stopPropagation();
    const prev = alerts;
    setAlerts((cur) => cur.filter((n) => n.id !== id));
    try {
      await apiClient.patch(`/notifications/${id}`, { status: 'read' });
    } catch {
      setAlerts(prev);
    }
  };

  const cycleTheme = () => {
    const order = ['system', 'light', 'dark'];
    setTheme(order[(order.indexOf(theme) + 1) % order.length]);
  };
  const ThemeIcon = theme === 'dark' ? Moon : theme === 'light' ? Sun : Monitor;

  const isActive = (path) => {
    if (path === '/') return location.pathname === '/';
    return location.pathname.startsWith(path);
  };

  return (
    <div className="saas-shell">
      {sidebarOpen && (
        <div
          className="rail-backdrop md:hidden"
          onClick={() => setOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside className={`app-rail ${sidebarOpen ? 'open-mobile' : 'collapsed'}`}>
        <div className="rail-brand-row">
          {sidebarOpen && (
            <Link
              to="/"
              className="rail-brand-link"
              onClick={() => {
                if (onBrandClick) onBrandClick();
              }}
            >
              <LexisLogo size={18} />
              <span>Lexis</span>
            </Link>
          )}
          <button
            type="button"
            className="rail-icon-btn"
            onClick={() => setOpen(!sidebarOpen)}
            title={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
            aria-label={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
          >
            <PanelLeft className="icon-small" />
          </button>
        </div>

        <nav className="rail-nav" aria-label="Primary">
          <Link
            id="nav-query"
            to="/"
            className={`rail-nav-item ${isActive('/') ? 'active' : ''}`}
            title="Research"
          >
            <Search className="icon" />
            {sidebarOpen && <span>Research</span>}
          </Link>
          <Link
            id="nav-library"
            to="/library"
            className={`rail-nav-item ${isActive('/library') ? 'active' : ''}`}
            title="Library"
          >
            <Library className="icon" />
            {sidebarOpen && <span>Library</span>}
          </Link>
          <Link
            id="nav-settings"
            to="/settings"
            className={`rail-nav-item ${isActive('/settings') ? 'active' : ''}`}
            title="Settings"
          >
            <SettingsIcon className="icon" />
            {sidebarOpen && <span>Settings</span>}
          </Link>
        </nav>

        {sidebarContent ? (
          sidebarContent
        ) : (
          <>
            <div className="rail-actions">
              <button
                type="button"
                className="rail-new-btn"
                onClick={() => navigate('/')}
                title="New research session"
              >
                <span className="rail-new-btn-label">
                  <Plus className="icon-small" />
                  {sidebarOpen && <span>New session</span>}
                </span>
              </button>
            </div>

            <div className="rail-scroll">
              <div className="rail-secondary-group">
                {sidebarOpen && <div className="rail-group-title">Workspace</div>}
                <Link
                  to="/profile"
                  className={`rail-nav-item ${isActive('/profile') ? 'active' : ''}`}
                  title="Profile"
                >
                  <User className="icon" />
                  {sidebarOpen && <span>Profile</span>}
                </Link>
                <Link
                  to="/billing"
                  className={`rail-nav-item ${isActive('/billing') ? 'active' : ''}`}
                  title="Billing"
                >
                  <CreditCard className="icon" />
                  {sidebarOpen && <span>Billing</span>}
                </Link>
                <Link
                  to="/dev-console"
                  className={`rail-nav-item ${isActive('/dev-console') ? 'active' : ''}`}
                  title="Dev Console"
                >
                  <Terminal className="icon" />
                  {sidebarOpen && <span>Dev Console</span>}
                </Link>
              </div>
            </div>
          </>
        )}

        <div className="rail-footer">
          <div className="rail-footer-account">
            <ProfileDropdown
              user={user}
              onLogout={logout}
              variant="rail"
              placement="up"
              collapsed={!sidebarOpen}
            />
          </div>
          <button
            type="button"
            className="rail-icon-btn"
            onClick={cycleTheme}
            title={`Theme: ${theme} (click to switch)`}
            aria-label={`Switch theme (current: ${theme})`}
          >
            <ThemeIcon className="icon-small" />
          </button>
        </div>
      </aside>

      <div className="saas-main">
        <header className="workspace-topbar">
          <div className="workspace-topbar-left">
            <button
              type="button"
              className="rail-icon-btn mobile-rail-trigger"
              onClick={() => setOpen(true)}
              aria-label="Open menu"
            >
              <PanelLeft className="icon-small" />
            </button>
            <span className="workspace-topbar-title">{title}</span>
            {titleBadge}
          </div>
          <div className="workspace-topbar-right">
            {headerRight ? (
              headerRight
            ) : showDefaultAlerts ? (
              <AlertsDropdown notifications={alerts} onDismiss={handleDismissAlert} />
            ) : null}
          </div>
        </header>

        {banners}

        {scrollable ? <main className="saas-page-scroll">{children}</main> : children}
      </div>

      {rightPanel}
    </div>
  );
};

export default AppShell;
