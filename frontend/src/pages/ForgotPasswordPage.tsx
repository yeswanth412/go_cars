import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { forgotPassword } from '../api/auth';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';

export const ForgotPasswordPage: React.FC = () => {
  const [email, setEmail] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [sentMessage, setSentMessage] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSentMessage(null);
    if (!email.trim()) {
      setError('Please enter your account email address.');
      return;
    }
    setLoading(true);
    try {
      const res = await forgotPassword(email.trim());
      setSentMessage(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to send reset request.');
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
          <h1 className="auth-title">Reset Your Password</h1>
          <p className="auth-subtitle">Enter your email address and we will send a secure password reset link.</p>
        </div>

        {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
        {sentMessage && (
          <div className="alert alert-success" style={{ marginBottom: '1rem' }}>
            <span>✓ {sentMessage}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="auth-form">
          <div className="form-group">
            <label htmlFor="forgot-email" className="form-label">Email Address</label>
            <input
              id="forgot-email"
              type="email"
              className="form-input"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={loading}
              required
            />
          </div>
          <Button type="submit" variant="primary" size="lg" isLoading={loading} className="btn-full">
            Send Password Reset Link
          </Button>
        </form>

        <div className="auth-footer" style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
          <Link to="/reset-password" className="auth-link">Already have a reset token?</Link>
          <Link to="/login" className="auth-link">← Back to Sign In</Link>
          <Link to="/dev/emails" className="auth-link" style={{ fontSize: '0.82rem' }}>
            Inspect Local Emails (/dev/emails)
          </Link>
        </div>
      </div>
    </div>
  );
};

export default ForgotPasswordPage;
