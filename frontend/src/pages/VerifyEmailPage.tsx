import React, { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { resendVerificationEmail, verifyEmailToken } from '../api/auth';
import { useAuth } from '../context/AuthContext';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';

export const VerifyEmailPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const { refreshUser } = useAuth();
  const initialToken = searchParams.get('token') || '';

  const [token, setToken] = useState<string>(initialToken);
  const [resendEmail, setResendEmail] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const runVerification = async (tok: string) => {
    const cleaned = tok.trim();
    if (!cleaned) {
      setError('Please enter the verification token from your email.');
      return;
    }
    setLoading(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const res = await verifyEmailToken(cleaned);
      setSuccessMsg(res.message);
      await refreshUser();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Email verification failed.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (initialToken) {
      runVerification(initialToken);
    }
  }, [initialToken]);

  const handleResend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!resendEmail.trim()) {
      setError('Enter your registered email address to resend verification.');
      return;
    }
    setLoading(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const res = await resendVerificationEmail(resendEmail.trim());
      setSuccessMsg(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to resend verification email.');
    } finally {
      setLoading(false);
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
          <h1 className="auth-title">Verify Your Email</h1>
          <p className="auth-subtitle">Confirm your inbox using the emailed token or request a new link.</p>
        </div>

        {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
        {successMsg && (
          <div className="alert alert-success" style={{ marginBottom: '1rem' }}>
            <span>✓ {successMsg}</span>
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            runVerification(token);
          }}
          className="auth-form"
        >
          <div className="form-group">
            <label htmlFor="verify-token" className="form-label">Verification Token</label>
            <input
              id="verify-token"
              type="text"
              className="form-input"
              placeholder="Paste verification token"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              disabled={loading}
            />
          </div>
          <Button type="submit" variant="primary" size="md" isLoading={loading} className="btn-full">
            Verify Email Token
          </Button>
        </form>

        <hr style={{ margin: '1.5rem 0', border: 'none', borderTop: '1px solid var(--border-color)' }} />

        <form onSubmit={handleResend} className="auth-form">
          <div className="form-group">
            <label htmlFor="resend-email" className="form-label">Need a fresh verification link?</label>
            <input
              id="resend-email"
              type="email"
              className="form-input"
              placeholder="you@example.com"
              value={resendEmail}
              onChange={(e) => setResendEmail(e.target.value)}
              disabled={loading}
            />
          </div>
          <Button type="submit" variant="outline" size="md" isLoading={loading} className="btn-full">
            Resend Verification Email
          </Button>
        </form>

        <div className="auth-footer" style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
          <Link to="/login" className="auth-link">← Back to Sign In</Link>
          <Link to="/dev/emails" className="auth-link" style={{ fontSize: '0.82rem' }}>
            Inspect Local Emails (/dev/emails)
          </Link>
        </div>
      </div>
    </div>
  );
};

export default VerifyEmailPage;
