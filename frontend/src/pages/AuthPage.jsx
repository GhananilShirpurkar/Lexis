import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { LexisLogo, Eye, EyeOff, Sun, Moon, Monitor, FileText } from '../components/icons';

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
    <div className="auth-shell">
      <main className="auth-left">
        <div className="auth-header">
          <div className="auth-brand">
            <LexisLogo size={18} />
            <span className="brand-name">Lexis</span>
          </div>
          <button
            type="button"
            className="theme-toggle"
            onClick={cycleTheme}
            title={`Theme: ${theme} (click to switch)`}
            aria-label={`Switch theme (current: ${theme})`}
          >
            <ThemeIcon className="icon-small" />
          </button>
        </div>

        <div className="auth-form-wrapper">
          <form onSubmit={handleSubmit} noValidate className="auth-form">
            <div className="auth-header-content">
              <h1 className="auth-title">
                {isLogin ? 'Sign in to Lexis' : 'Create your account'}
              </h1>
              <p className="auth-subtitle">
                {isLogin
                  ? 'Enter your email and password to continue.'
                  : 'Start researching documents with cited answers.'}
              </p>
            </div>

            {location.state?.message && !serverError && (
              <div className="auth-alert info" role="status">
                <span>{location.state.message}</span>
              </div>
            )}

            {serverError && (
              <div className="auth-alert error" role="alert">
                <span>{serverError}</span>
              </div>
            )}

            <div className="auth-field">
              <label htmlFor="email" className="auth-label">Email address</label>
              <input
                id="email"
                type="email"
                placeholder="name@company.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className={`auth-input ${emailError ? 'invalid' : ''}`}
                autoComplete="email"
                autoFocus
                required
              />
              {emailError && <span className="auth-error">{emailError}</span>}
            </div>

            <div className="auth-field">
              <div className="auth-password-wrapper">
                <label htmlFor="password" className="auth-label">Password</label>
                <button
                  type="button"
                  className="auth-toggle-password"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  tabIndex={-1}
                >
                  {showPassword ? <EyeOff className="icon-small" /> : <Eye className="icon-small" />}
                </button>
              </div>
              <input
                id="password"
                type={showPassword ? 'text' : 'password'}
                placeholder="Enter your password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={`auth-input ${passwordError ? 'invalid' : ''}`}
                autoComplete={isLogin ? 'current-password' : 'new-password'}
                required
              />
              {passwordError && <span className="auth-error">{passwordError}</span>}
            </div>

            {!isLogin && (
              <div className="auth-field">
                <label htmlFor="confirmPassword" className="auth-label">Confirm password</label>
                <input
                  id="confirmPassword"
                  type={showPassword ? 'text' : 'password'}
                  placeholder="Re-enter your password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className={`auth-input ${confirmPasswordError ? 'invalid' : ''}`}
                  autoComplete="new-password"
                  required
                />
                {confirmPasswordError && (
                  <span className="auth-error">{confirmPasswordError}</span>
                )}
              </div>
            )}

            <button type="submit" className="auth-submit" disabled={isFormInvalid}>
              {isSubmitting ? (
                <>
                  <div className="spinner" />
                  <span>{isLogin ? 'Signing in...' : 'Creating account...'}</span>
                </>
              ) : isLogin ? (
                'Sign in'
              ) : (
                'Create account'
              )}
            </button>
          </form>

          <div className="auth-footer">
            <span>{isLogin ? "Don't have an account?" : 'Already have an account?'}</span>
            <button type="button" className="auth-link" onClick={switchMode}>
              {isLogin ? 'Sign up' : 'Sign in'}
            </button>
          </div>

          <div className="auth-footer-bottom">
            <span className="auth-formats">PDF · DOCX · XLSX · Markdown · HTML</span>
            <span className="auth-terms">Terms · Privacy</span>
          </div>
        </div>
      </main>

      <aside className="auth-right" aria-hidden="true">
        <div className="auth-demo">
          <div className="auth-demo-header">
            <FileText className="icon-tiny" />
            <span>Q3_Architecture_Spec.pdf</span>
            <span className="auth-doc-page">p.14</span>
          </div>
          <div className="auth-doc-content">
            <span className="auth-line w-90" />
            <span className="auth-line w-75" />
            <div className="auth-highlight" id="highlight">
              Failover converges in &lt;450ms with zero data loss across regions.
            </div>
            <span className="auth-line w-85" />
            <span className="auth-line w-60" />
          </div>
          <div className="auth-answer-overlay">
            <span className="auth-citation" id="citation-chip" tabIndex="0">
              [Page 14]
            </span>
            <span>Multi-region failover completes in under 450ms with zero RPO.</span>
          </div>
        </div>
        <div className="auth-demo-caption">
          <span>Every answer links to its source.</span>
          <span className="auth-supported-formats">PDF · DOCX · XLSX · Markdown · HTML</span>
        </div>
      </aside>
    </div>
  );
};

export default AuthPage;
