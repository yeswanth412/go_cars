import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import ErrorAlert from '../components/common/ErrorAlert';

export const VerifyAccessLinkPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { loginWithEmailLink } = useAuth();
  const token = searchParams.get('token') || '';
  const startedRef = useRef<string | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [verifying, setVerifying] = useState<boolean>(Boolean(token));

  const verifyToken = async (rawToken: string) => {
    const cleaned = rawToken.replace(/\s+/g, '').trim();
    if (!cleaned) {
      setVerifying(false);
      setError('Missing verification token. Please request a fresh verification link from the login page.');
      return;
    }
    setVerifying(true);
    setError(null);
    try {
      await loginWithEmailLink(cleaned);
      navigate('/choose-purpose', { replace: true });
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Verification link is invalid or expired. Please request a new link.'
      );
      setVerifying(false);
    }
  };

  useEffect(() => {
    const cleaned = token.replace(/\s+/g, '').trim();
    if (!cleaned) {
      setVerifying(false);
      setError('Missing verification token. Please request a fresh verification link from the login page.');
      return;
    }
    if (startedRef.current === cleaned) {
      return;
    }
    startedRef.current = cleaned;
    verifyToken(cleaned);
  }, [token, loginWithEmailLink, navigate]);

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
          <h1 className="auth-title">
            {verifying ? 'Verifying Your Email Access...' : 'Email Access Verification'}
          </h1>
          <p className="auth-subtitle">
            {verifying
              ? 'Confirming your SMTP verification link and opening your GoCars service selector.'
              : 'Unable to complete verification with this link.'}
          </p>
        </div>

        {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

        {verifying ? (
          <div style={{ textAlign: 'center', padding: '1.5rem 0', color: '#475569' }}>
            Please wait a moment while we verify your email...
          </div>
        ) : (
          <div style={{ marginTop: '1rem', display: 'flex', flexDirection: 'column', gap: '0.6rem', textAlign: 'center' }}>
            {token.trim() && (
              <button
                type="button"
                className="btn btn-primary btn-full"
                onClick={() => verifyToken(token)}
              >
                Retry Verification
              </button>
            )}
            <Link to="/login" className="btn btn-outline btn-full">
              Back to Email Login
            </Link>
          </div>
        )}
      </div>
    </div>
  );
};

export default VerifyAccessLinkPage;
