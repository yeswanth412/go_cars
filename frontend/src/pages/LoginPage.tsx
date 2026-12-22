import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { requestEmailOtp } from '../api/auth';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';

type AuthMode = 'PASSWORD' | 'OTP';

export const LoginPage: React.FC = () => {
  const { login, loginWithOtp, isAuthenticated, user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const from = (location.state as { from?: { pathname?: string } })?.from?.pathname || '/';

  const [authMode, setAuthMode] = useState<AuthMode>('PASSWORD');
  const [email, setEmail] = useState<string>('');
  const [password, setPassword] = useState<string>('');
  const [otpCode, setOtpCode] = useState<string>('');
  const [rolePreference, setRolePreference] = useState<string>('');
  const [otpSent, setOtpSent] = useState<boolean>(false);
  const [cooldownSeconds, setCooldownSeconds] = useState<number>(0);

  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [infoMessage, setInfoMessage] = useState<string | null>(null);

  useEffect(() => {
    if (cooldownSeconds <= 0) return;
    const timer = window.setInterval(() => {
      setCooldownSeconds((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSeconds]);

  const resolveDestination = (targetUser: NonNullable<typeof user>): string => {
    if (from && from !== '/') return from;
    if (targetUser.onboarding_status?.recommended_destination) {
      return targetUser.onboarding_status.recommended_destination;
    }
    if (targetUser.role === 'ADMIN') return '/admin/drivers';
    if (targetUser.role === 'OWNER' || targetUser.role === 'CAR_OWNER') return '/owner/cars';
    if (targetUser.role === 'DRIVER') return '/driver/profile';
    return '/cars';
  };

  useEffect(() => {
    if (isAuthenticated && user) {
      navigate(resolveDestination(user), { replace: true });
    }
  }, [isAuthenticated, user, navigate, from]);

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);
    setInfoMessage(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !password) {
      setErrorMessage('Please provide both email and password.');
      return;
    }

    setIsSubmitting(true);
    try {
      const loggedInUser = await login({ email: trimmedEmail, password });
      navigate(resolveDestination(loggedInUser), { replace: true });
    } catch (err: unknown) {
      setErrorMessage(err instanceof Error ? err.message : 'Invalid email or password.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRequestOtp = async () => {
    setErrorMessage(null);
    setInfoMessage(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      setErrorMessage('Enter your registered email address to receive an OTP code.');
      return;
    }

    setIsSubmitting(true);
    try {
      const res = await requestEmailOtp(trimmedEmail, rolePreference || undefined);
      setOtpSent(true);
      setCooldownSeconds(30);
      setInfoMessage(res.message);
    } catch (err: unknown) {
      setErrorMessage(err instanceof Error ? err.message : 'Failed to send login code.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleOtpSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);

    const trimmedEmail = email.trim();
    const cleanedOtp = otpCode.trim();
    if (!trimmedEmail || cleanedOtp.length !== 6) {
      setErrorMessage('Please enter your email and the 6-digit numeric OTP code.');
      return;
    }

    setIsSubmitting(true);
    try {
      const loggedInUser = await loginWithOtp(trimmedEmail, cleanedOtp, rolePreference || undefined);
      navigate(resolveDestination(loggedInUser), { replace: true });
    } catch (err: unknown) {
      setErrorMessage(err instanceof Error ? err.message : 'Invalid or expired OTP code.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="auth-header">
          <Link to="/" className="auth-brand">
            <span className="brand-logo">🚗</span>
            <span className="brand-text">
              Go<span className="brand-highlight">Cars</span>
            </span>
          </Link>
          <h1 className="auth-title">Welcome to GoCars</h1>
          <p className="auth-subtitle">
            Sign in with Password or Email OTP. Supports Customer, Owner, Driver, and Admin roles.
          </p>
        </div>

        {/* Auth Method Switcher */}
        <div
          role="tablist"
          aria-label="Sign-in method"
          style={{
            display: 'grid',
            gridTemplateColumns: '1fr 1fr',
            gap: '0.5rem',
            marginBottom: '1.25rem',
            padding: '0.25rem',
            backgroundColor: '#f1f5f9',
            borderRadius: '10px',
          }}
        >
          <button
            type="button"
            role="tab"
            aria-selected={authMode === 'PASSWORD'}
            onClick={() => {
              setAuthMode('PASSWORD');
              setErrorMessage(null);
            }}
            className={`btn btn-sm ${authMode === 'PASSWORD' ? 'btn-primary' : 'btn-outline'}`}
            style={{ border: 'none' }}
          >
            Password Login
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={authMode === 'OTP'}
            onClick={() => {
              setAuthMode('OTP');
              setErrorMessage(null);
            }}
            className={`btn btn-sm ${authMode === 'OTP' ? 'btn-primary' : 'btn-outline'}`}
            style={{ border: 'none' }}
          >
            Email OTP Login
          </button>
        </div>

        {errorMessage && <ErrorAlert message={errorMessage} className="auth-error" />}

        {infoMessage && (
          <div className="alert alert-success" style={{ marginBottom: '1rem', fontSize: '0.84rem' }}>
            <span>{infoMessage}</span>
          </div>
        )}

        {authMode === 'PASSWORD' ? (
          <form onSubmit={handlePasswordSubmit} className="auth-form" noValidate>
            <div className="form-group">
              <label htmlFor="email" className="form-label">Email Address</label>
              <input
                id="email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="form-input"
                required
                autoComplete="email"
                disabled={isSubmitting}
              />
            </div>

            <div className="form-group">
              <div className="form-label-row" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <label htmlFor="password" className="form-label" style={{ marginBottom: 0 }}>Password</label>
                <Link to="/forgot-password" className="auth-link" style={{ fontSize: '0.8rem' }}>
                  Forgot password?
                </Link>
              </div>
              <input
                id="password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="form-input"
                required
                autoComplete="current-password"
                disabled={isSubmitting}
              />
            </div>

            <Button
              type="submit"
              variant="primary"
              size="lg"
              isLoading={isSubmitting}
              className="btn-full"
            >
              Sign In with Password
            </Button>
          </form>
        ) : (
          <form onSubmit={handleOtpSubmit} className="auth-form" noValidate>
            <div className="form-group">
              <label htmlFor="otp-email" className="form-label">Registered Email Address</label>
              <input
                id="otp-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="form-input"
                required
                autoComplete="email"
                disabled={isSubmitting}
              />
            </div>

            <div className="form-group">
              <label htmlFor="otp-role" className="form-label">Target Account Role (Optional)</label>
              <select
                id="otp-role"
                className="form-input"
                value={rolePreference}
                onChange={(e) => setRolePreference(e.target.value)}
                disabled={isSubmitting}
              >
                <option value="">Default Account Role</option>
                <option value="CUSTOMER">Customer</option>
                <option value="OWNER">Vehicle Owner</option>
                <option value="DRIVER">Driver / Chauffeur</option>
                <option value="ADMIN">Administrator (Strict RBAC)</option>
              </select>
            </div>

            <Button
              type="button"
              variant="outline"
              size="md"
              onClick={handleRequestOtp}
              disabled={isSubmitting || cooldownSeconds > 0}
              className="btn-full"
            >
              {cooldownSeconds > 0
                ? `Resend OTP available in ${cooldownSeconds}s`
                : otpSent
                ? 'Resend 6-Digit Email OTP'
                : 'Send 6-Digit Email OTP'}
            </Button>

            {otpSent && (
              <>
                <div className="form-group" style={{ marginTop: '0.5rem' }}>
                  <label htmlFor="otp-code" className="form-label">6-Digit One-Time Code</label>
                  <input
                    id="otp-code"
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    value={otpCode}
                    onChange={(e) => setOtpCode(e.target.value.replace(/\D/g, ''))}
                    placeholder="123456"
                    className="form-input"
                    style={{ fontFamily: 'monospace', letterSpacing: '0.25em', fontSize: '1.1rem', textAlign: 'center' }}
                    required
                    disabled={isSubmitting}
                  />
                </div>

                <Button
                  type="submit"
                  variant="primary"
                  size="lg"
                  isLoading={isSubmitting}
                  className="btn-full"
                >
                  Verify OTP &amp; Sign In
                </Button>
              </>
            )}
          </form>
        )}

        <div className="auth-footer" style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
          <p style={{ margin: 0 }}>
            Don&apos;t have an account?{' '}
            <Link to="/register" className="auth-link">Choose Purpose &amp; Register</Link>
          </p>
          <p style={{ margin: 0, fontSize: '0.82rem' }}>
            <Link to="/verify-email" className="auth-link">Verify Email Address</Link>
            {' • '}
            <Link to="/dev/emails" className="auth-link">Dev Email Outbox (Local Inbox)</Link>
          </p>
        </div>
      </div>
    </div>
  );
};

export default LoginPage;
