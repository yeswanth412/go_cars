import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { requestEmailAccessLink, requestEmailOtp } from '../api/auth';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';
import { ShieldCheckIcon } from '../components/common/Icons';

type AuthMode = 'OTP' | 'PASSWORD';

export const LoginPage: React.FC = () => {
  const { login, loginWithOtp, isAuthenticated, user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();

  const from = (location.state as { from?: { pathname?: string } })?.from?.pathname || '/';

  // Launch straight into SMTP Email OTP verification login (Password tab also available)
  const [authMode, setAuthMode] = useState<AuthMode>(() =>
    searchParams.get('method') === 'password' ? 'PASSWORD' : 'OTP'
  );
  const [email, setEmail] = useState<string>('');
  const [password, setPassword] = useState<string>('');
  const [otpCode, setOtpCode] = useState<string>('');
  const [rolePreference, setRolePreference] = useState<string>('');
  const [otpSent, setOtpSent] = useState<boolean>(false);
  const [linkSent, setLinkSent] = useState<boolean>(false);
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
    return '/choose-purpose';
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

  const formatSafeDeliveryError = (err: unknown, fallback: string): string => {
    if (!(err instanceof Error) || !err.message.trim()) return fallback;
    const raw = err.message.trim();
    if (raw.toLowerCase() === 'unauthorized') {
      return 'Email verification request rejected. Please try again later.';
    }
    return raw;
  };

  const handleRequestVerificationLink = async () => {
    setErrorMessage(null);
    setInfoMessage(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      setErrorMessage('Enter a valid email address to receive your verification link.');
      return;
    }

    setIsSubmitting(true);
    try {
      const res = await requestEmailAccessLink(trimmedEmail);
      setLinkSent(true);
      setInfoMessage(res.message);
    } catch (err: unknown) {
      setErrorMessage(
        formatSafeDeliveryError(
          err,
          'Unable to send verification email. Please try again later.'
        )
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRequestOtp = async () => {
    setErrorMessage(null);
    setInfoMessage(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      setErrorMessage('Enter your registered email address to receive your SMTP verification code.');
      return;
    }

    setIsSubmitting(true);
    try {
      const res = await requestEmailOtp(trimmedEmail, rolePreference || undefined);
      setOtpSent(true);
      setCooldownSeconds(30);
      setInfoMessage(res.message);
    } catch (err: unknown) {
      setErrorMessage(
        formatSafeDeliveryError(
          err,
          'Unable to send verification code. Please try again later.'
        )
      );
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
      setErrorMessage('Please enter your email and the 6-digit numeric SMTP OTP code.');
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
              go_<span className="brand-highlight">cars</span>
            </span>
          </Link>
          <h1 className="auth-title">Welcome to GoCars</h1>
          <p className="auth-subtitle">
            Sign in with your verified email address using SMTP One-Time Code or Password.
          </p>
        </div>

        <div
          style={{
            display: 'flex',
            justifyContent: 'center',
            marginBottom: '0.85rem',
          }}
        >
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.35rem',
              fontSize: '0.75rem',
              color: '#047857',
              backgroundColor: '#ecfdf5',
              border: '1px solid #a7f3d0',
              borderRadius: '999px',
              padding: '0.2rem 0.65rem',
              fontWeight: 600,
            }}
          >
            <ShieldCheckIcon size={12} color="#047857" />
            <span>SMTP Email Access Verification</span>
          </span>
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
        </div>

        {errorMessage && <ErrorAlert message={errorMessage} className="auth-error" />}

        {infoMessage && (
          <div className="alert alert-success" style={{ marginBottom: '1rem', fontSize: '0.84rem' }}>
            <span>{infoMessage}</span>
          </div>
        )}

        {authMode === 'OTP' ? (
          <form onSubmit={handleOtpSubmit} className="auth-form" noValidate>
            <div className="form-group">
              <label htmlFor="otp-email" className="form-label">Email Address</label>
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
              <label htmlFor="otp-role" className="form-label">Account Role (Optional)</label>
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

            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem' }}>
              <Button
                type="button"
                variant="primary"
                size="lg"
                onClick={handleRequestVerificationLink}
                disabled={isSubmitting}
                className="btn-full"
              >
                {linkSent ? 'Resend Verification Link (SMTP Email)' : 'Send Verification Link (SMTP Email)'}
              </Button>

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
            </div>

            {linkSent && (
              <div
                style={{
                  marginTop: '0.65rem',
                  padding: '0.75rem 0.9rem',
                  borderRadius: '10px',
                  backgroundColor: '#f8fafc',
                  border: '1px solid #cbd5e1',
                  fontSize: '0.82rem',
                  color: '#334155',
                  lineHeight: 1.5,
                }}
              >
                <div>
                  Check your inbox for the verification link. Clicking it verifies your email and opens the{' '}
                  <strong>GoCars service selection</strong> page.
                </div>
                {import.meta.env.DEV && (
                  <div style={{ marginTop: '0.45rem' }}>
                    <Link
                      to={`/dev/emails?recipient=${encodeURIComponent(email.trim())}`}
                      style={{ color: '#e11d48', fontWeight: 600 }}
                    >
                      Open Local Dev Email Outbox →
                    </Link>
                  </div>
                )}
              </div>
            )}

            {otpSent && (
              <>
                <div className="form-group" style={{ marginTop: '0.5rem' }}>
                  <label htmlFor="otp-code" className="form-label">
                    6-Digit One-Time Code
                  </label>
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
        ) : (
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
        )}

        <div className="auth-footer" style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
          <p style={{ margin: 0 }}>
            Don&apos;t have an account?{' '}
            <Link to="/register" className="auth-link">Create GoCars Account</Link>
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
