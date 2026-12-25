import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import {
  LexisLogo,
  CheckCircle,
  AlertTriangle,
  Eye,
  EyeOff,
  Sun,
  Moon,
  Monitor,
  Loader2,
  FileText,
  Sparkles,
  BookOpen,
} from '../components/icons';

const AuthPage = () => {
  const { user, login, register } = useAuth();
  const { theme, setTheme } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();

  const [isLogin, setIsLogin] = useState(true);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);

  const [emailError, setEmailError] = useState('');
  const [passwordError, setPasswordError] = useState('');
  const [confirmPasswordError, setConfirmPasswordError] = useState('');
  const [serverError, setServerError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  const cycleTheme = () => {
    const order = ['system', 'light', 'dark'];
    setTheme(order[(order.indexOf(theme) + 1) % order.length]);
  };
  const ThemeIcon = theme === 'dark' ? Moon : theme === 'light' ? Sun : Monitor;

  useEffect(() => {
    if (user) {
      const from = location.state?.from?.pathname || '/';
      navigate(from, { replace: true });
    }
  }, [user, navigate, location]);

  const validateEmail = (val) => {
    if (!val) {
      setEmailError('Email is required');
      return false;
    }
    const regex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!regex.test(val)) {
      setEmailError('Enter a valid email address');
      return false;
    }
    setEmailError('');
    return true;
  };

  const validatePassword = (val) => {
    if (!val) {
      setPasswordError('Password is required');
      return false;
    }
    if (val.length < 8) {
      setPasswordError('Use at least 8 characters');
      return false;
    }
    setPasswordError('');
    return true;
  };

  const validateConfirmPassword = (val) => {
    if (!isLogin && val !== password) {
      setConfirmPasswordError('Passwords do not match');
      return false;
    }
    setConfirmPasswordError('');
    return true;
  };

  useEffect(() => {
    if (email) validateEmail(email);
  }, [email]);

  useEffect(() => {
    if (password) validatePassword(password);
    if (confirmPassword) validateConfirmPassword(confirmPassword);
  }, [password, confirmPassword, isLogin]);

  const switchMode = () => {
    setIsLogin((prev) => !prev);
    setServerError('');
    setEmailError('');
    setPasswordError('');
    setConfirmPasswordError('');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setServerError('');

    const isEmailValid = validateEmail(email);
    const isPasswordValid = validatePassword(password);
    const isConfirmValid = isLogin || validateConfirmPassword(confirmPassword);

    if (!isEmailValid || !isPasswordValid || !isConfirmValid) {
      return;
    }

    setIsSubmitting(true);
    try {
      if (isLogin) {
        await login(email, password);
      } else {
        await register(email, password);
      }
    } catch (err) {
      console.error(err);
      const detail = err.response?.data?.detail;
      const message =
        typeof detail === 'string'
          ? detail
          : detail?.error?.message || 'Authentication failed. Check your credentials and try again.';
      setServerError(message);
    } finally {
      setIsSubmitting(false);
    }
  };

  const isFormInvalid =
    !email ||
    !password ||
    !!emailError ||
    !!passwordError ||
    (!isLogin && (!confirmPassword || !!confirmPasswordError)) ||
    isSubmitting;

  return (
    <div className="auth-min-shell">
      <div className="auth-min-grid-bg" aria-hidden="true" />
      <div className="auth-min-glow" aria-hidden="true" />

      {/* Top Chrome Bar */}
      <header className="auth-min-topbar">
        <div className="auth-min-topbar-brand">
          <LexisLogo size={18} />
          <span>Lexis</span>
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
      </header>

      <main className="auth-min-stage">
        {/* Ambient Left Product Artifact (wide desktop only) */}
        <div className="auth-artifact auth-artifact-left" aria-hidden="true">
          <div className="auth-artifact-head">
            <FileText className="icon-tiny" />
            <span>Q3_Architecture_Spec.pdf</span>
            <span className="auth-artifact-tag">p.14</span>
          </div>
          <div className="auth-artifact-lines">
            <span className="auth-line w-90" />
            <span className="auth-line w-75" />
            <div className="auth-artifact-highlight">
              Failover converges in &lt;450ms with zero data loss across regions.
            </div>
            <span className="auth-line w-85" />
            <span className="auth-line w-60" />
          </div>
        </div>

        {/* Center Auth Card */}
        <div className="auth-min-center">
          <div className="auth-min-mark-wrap">
            <div className="auth-min-mark">
              <LexisLogo size={22} />
            </div>
          </div>

          <div className="auth-min-card">
            <div className="auth-min-card-body">
              <div className="auth-min-header">
                <h1 className="auth-min-title">
                  {isLogin ? 'Sign in to Lexis' : 'Create your account'}
                </h1>
                <p className="auth-min-subtitle">
                  {isLogin
                    ? 'Enter your email and password to continue.'
                    : 'Start researching documents with cited answers.'}
                </p>
              </div>

              {location.state?.message && !serverError && (
                <div className="auth-min-alert info" role="status">
                  <CheckCircle className="icon-small" />
                  <span>{location.state.message}</span>
                </div>
              )}

              {serverError && (
                <div className="auth-min-alert error" role="alert">
                  <AlertTriangle className="icon-small" />
                  <span>{serverError}</span>
                </div>
              )}

              <form onSubmit={handleSubmit} noValidate className="auth-min-form">
                <div className="auth-min-field">
                  <label htmlFor="email" className="auth-min-label">
                    Email address
                  </label>
                  <input
                    id="email"
                    type="email"
                    placeholder="name@company.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className={`auth-min-input ${emailError ? 'invalid' : ''}`}
                    autoComplete="email"
                    autoFocus
                    required
                  />
                  {emailError && <span className="auth-min-error">{emailError}</span>}
                </div>

                <div className="auth-min-field">
                  <label htmlFor="password" className="auth-min-label">
                    Password
                  </label>
                  <div className="auth-min-input-wrap">
                    <input
                      id="password"
                      type={showPassword ? 'text' : 'password'}
                      placeholder="Enter your password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      className={`auth-min-input has-action ${passwordError ? 'invalid' : ''}`}
                      autoComplete={isLogin ? 'current-password' : 'new-password'}
                      required
                    />
                    <button
                      type="button"
                      className="auth-min-eye-btn"
                      onClick={() => setShowPassword((prev) => !prev)}
                      aria-label={showPassword ? 'Hide password' : 'Show password'}
                      tabIndex={-1}
                    >
                      {showPassword ? <EyeOff className="icon-small" /> : <Eye className="icon-small" />}
                    </button>
                  </div>
                  {passwordError && <span className="auth-min-error">{passwordError}</span>}
                </div>

                {!isLogin && (
                  <div className="auth-min-field">
                    <label htmlFor="confirmPassword" className="auth-min-label">
                      Confirm password
                    </label>
                    <input
                      id="confirmPassword"
                      type={showPassword ? 'text' : 'password'}
                      placeholder="Re-enter your password"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      className={`auth-min-input ${confirmPasswordError ? 'invalid' : ''}`}
                      autoComplete="new-password"
                      required
                    />
                    {confirmPasswordError && (
                      <span className="auth-min-error">{confirmPasswordError}</span>
                    )}
                  </div>
                )}

                <button
                  type="submit"
                  className="auth-min-submit"
                  disabled={isFormInvalid}
                >
                  {isSubmitting ? (
                    <>
                      <Loader2 className="icon-small animate-spin" />
                      <span>{isLogin ? 'Signing in...' : 'Creating account...'}</span>
                    </>
                  ) : isLogin ? (
                    'Continue'
                  ) : (
                    'Create account'
                  )}
                </button>
              </form>
            </div>

            <div className="auth-min-card-footer">
              <span>{isLogin ? "Don't have an account?" : 'Already have an account?'}</span>
              <button type="button" className="auth-min-link" onClick={switchMode}>
                {isLogin ? 'Sign up' : 'Sign in'}
              </button>
            </div>
          </div>

          <div className="auth-min-capabilities" aria-hidden="true">
            <span>
              <BookOpen className="icon-tiny" />
              Side-by-side viewer
            </span>
            <span>
              <Sparkles className="icon-tiny" />
              Cited answers
            </span>
          </div>
        </div>

        {/* Ambient Right Product Artifact (wide desktop only) */}
        <div className="auth-artifact auth-artifact-right" aria-hidden="true">
          <div className="auth-artifact-head">
            <Sparkles className="icon-tiny" style={{ color: 'var(--accent)' }} />
            <span>Grounded Answer</span>
            <span className="auth-artifact-chip">Hybrid</span>
          </div>
          <p className="auth-artifact-answer">
            Multi-region failover completes in under <strong>450ms</strong> with zero RPO{' '}
            <span className="auth-artifact-cite">p.14</span>.
          </p>
          <div className="auth-artifact-foot">
            <CheckCircle className="icon-tiny" style={{ color: 'var(--status-success)' }} />
            <span>1 source verified</span>
          </div>
        </div>
      </main>

      {/* Bottom Chrome Bar */}
      <footer className="auth-min-bottombar">
        <span className="auth-min-formats">PDF · DOCX · XLSX · Markdown · HTML</span>
        <span>Terms · Privacy</span>
      </footer>
    </div>
  );
};

export default AuthPage;
