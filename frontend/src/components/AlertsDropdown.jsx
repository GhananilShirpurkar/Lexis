import React, { useState, useRef, useEffect } from 'react';
import { Bell, CheckCircle, AlertTriangle, AlertCircle, Info, X } from './icons';

const formatAlertTime = (dateStr) => {
  if (!dateStr) return 'JUST NOW';
  const diffMs = Date.now() - new Date(dateStr).getTime();
  if (Number.isNaN(diffMs) || diffMs < 60000) return 'JUST NOW';
  const mins = Math.floor(diffMs / 60000);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
};

const AlertsDropdown = ({ notifications = [], onDismiss }) => {
  const [open, setOpen] = useState(false);
  const dropdownRef = useRef(null);

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const unreadCount = notifications.length;

  return (
    <div className="alerts-dropdown-container" ref={dropdownRef}>
      <button 
        className="alerts-trigger-btn"
        onClick={() => setOpen(!open)}
        aria-label={unreadCount > 0 ? `Alerts (${unreadCount} unread)` : 'Alerts'}
        title="Alerts"
      >
        <Bell className="icon" />
        {unreadCount > 0 && (
          <span className="alerts-badge">{unreadCount}</span>
        )}
      </button>

      {open && (
        <div className="alerts-dropdown-panel">
          <div className="alerts-dropdown-header">
            <span className="alerts-title">System Alerts</span>
            {notifications.length > 0 && (
              <span className="alerts-count-label">{notifications.length} ACTIVE</span>
            )}
          </div>

          <div className="alerts-list">
            {notifications.length === 0 ? (
              <div className="alerts-empty">
                <CheckCircle className="icon-large" />
                <span>All systems nominal</span>
              </div>
            ) : (
              notifications.map(n => {
                const type = n.type || 'warning';
                return (
                  <div 
                    key={n.id} 
                    className={`alert-item ${type} unread`}
                  >
                    <div className="alert-icon">
                      {type === 'warning' && <AlertTriangle className="icon" />}
                      {type === 'error' && <AlertCircle className="icon" />}
                      {type === 'success' && <CheckCircle className="icon" />}
                      {type === 'info' && <Info className="icon" />}
                    </div>
                    <div className="alert-content">
                      {n.title && <span className="alert-title" style={{ fontWeight: 600, fontSize: '12px', display: 'block' }}>{n.title}</span>}
                      <span className="alert-message">{n.message}</span>
                      <span className="alert-time">{n.timeAgo || formatAlertTime(n.created_at)}</span>
                    </div>
                    <button 
                      className="alert-dismiss"
                      onClick={(e) => {
                        e.stopPropagation();
                        onDismiss(n.id, e);
                      }}
                      title="Dismiss Alert"
                    >
                      <X className="icon-small" />
                    </button>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export default AlertsDropdown;
