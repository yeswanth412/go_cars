import React, { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { resetPassword } from '../api/auth';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';

export const ResetPasswordPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const [token, setToken] = useState<string>(searchParams.get('token') || '');
  const [newPassword, setNewPassword] = useState<string>('');
  const [confirmPassword, setConfirmPassword] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccessMsg(null);
    if (!token.trim()) {
      setError('Reset token is required.');
      return;
    }
    if (newPassword.length < 6) {
      setError('New password must be at least 6 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }
    setLoading(true);
    try {
      const res = await resetPassword(token.trim(), newPassword);
      setSuccessMsg(res.message);
      setNewPassword('');
      setConfirmPassword('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Password reset failed.');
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
          <h1 className="auth-title">Set New Password</h1>
          <p className="auth-subtitle">Enter the token from your reset email and choose a new password.</p>
        </div>

        {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
        {successMsg && (
          <div className="alert alert-success" style={{ marginBottom: '1rem' }}>
            <span>✓ {successMsg}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="auth-form">
          <div className="form-group">
            <label htmlFor="reset-token" className="form-label">Password Reset Token</label>
            <input
              id="reset-token"
              type="text"
              className="form-input"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              disabled={loading}
              required
            />
          </div>
          <div className="form-group">
            <label htmlFor="reset-pw" className="form-label">New Password</label>
            <input
              id="reset-pw"
              type="password"
              className="form-input"
              placeholder="Min 6 characters"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              disabled={loading}
              required
            />
          </div>
          <div className="form-group">
            <label htmlFor="reset-pw-confirm" className="form-label">Confirm New Password</label>
            <input
              id="reset-pw-confirm"
              type="password"
              className="form-input"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              disabled={loading}
              required
            />
          </div>
          <Button type="submit" variant="primary" size="lg" isLoading={loading} className="btn-full">
            Update Password
          </Button>
        </form>

        <div className="auth-footer">
          <Link to="/login" className="auth-link">← Proceed to Sign In</Link>
        </div>
      </div>
    </div>
  );
};

export default ResetPasswordPage;
