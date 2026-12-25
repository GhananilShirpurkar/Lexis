import React from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { User, Sliders } from './icons';

const SidebarNudgeBanner = () => {
  const { user } = useAuth();
  const navigate = useNavigate();

  if (!user || user.onboarding_completed) {
    return null;
  }

  const handleResume = () => {
    // Clear previous tour progress to start fresh per spec
    localStorage.removeItem('lexis_spotlight_tour_step');
    navigate('/onboarding', { state: { forceResume: true } });
  };

  return (
    <div className="rail-nudge">
      <div className="rail-nudge-row">
        <Sliders className="icon-xs" style={{ color: 'var(--accent)', marginTop: 2, flexShrink: 0 }} />
        <div style={{ minWidth: 0, flex: 1 }}>
          <div className="rail-nudge-title">Setup incomplete</div>
          <p className="rail-nudge-desc">
            Finish setting up your profile and indexing defaults.
          </p>
        </div>
      </div>
      <button onClick={handleResume} className="rail-nudge-btn">
        <User className="icon-xs" />
        <span>Complete profile</span>
      </button>
    </div>
  );
};

export default SidebarNudgeBanner;
