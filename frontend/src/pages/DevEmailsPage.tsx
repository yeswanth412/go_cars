import React, { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { getDevEmails } from '../api/auth';
import type { DevEmailItem } from '../types/auth';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';
import LoadingSpinner from '../components/common/LoadingSpinner';

function extractInternalActionPath(textBody: string): string | null {
  const match = textBody.match(
    /https?:\/\/[^\s<>"']+(\/(?:auth\/verify-access|verify-email|reset-password)\?[^\s<>"']+)/
  );
  return match ? match[1] : null;
}

export const DevEmailsPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const initialRecipient = searchParams.get('recipient') || '';
  const [emails, setEmails] = useState<DevEmailItem[]>([]);
  const [recipientFilter, setRecipientFilter] = useState<string>(initialRecipient);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const loadEmails = async (recipient?: string) => {
    setLoading(true);
    setError(null);
    try {
      const items = await getDevEmails(recipient);
      setEmails(items);
      if (items.length > 0 && !selectedId) {
        setSelectedId(items[0].id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load dev email outbox.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadEmails(initialRecipient);
  }, [initialRecipient]);

  const activeEmail = emails.find((e) => e.id === selectedId) || emails[0] || null;
  const actionPath = activeEmail ? extractInternalActionPath(activeEmail.text_body) : null;

  return (
    <div className="container" style={{ padding: '2rem 1rem', maxWidth: '1120px', margin: '0 auto' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem', marginBottom: '1.5rem' }}>
        <div>
          <span className="hero-pill">Local Development SMTP / Mock Inspector</span>
          <h1 style={{ margin: '0.4rem 0 0', fontSize: '1.75rem', fontWeight: 800 }}>
            Development Email Outbox
          </h1>
          <p style={{ margin: '0.25rem 0 0', color: 'var(--text-muted)', fontSize: '0.9rem' }}>
            Inspect verification links, 6-digit OTP login codes, password resets, and security emails locally. Disabled in production.
          </p>
        </div>
        <Link to="/login" className="btn btn-outline btn-sm">
          ← Back to Login
        </Link>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          loadEmails(recipientFilter);
        }}
        style={{ display: 'flex', gap: '0.75rem', marginBottom: '1.25rem', flexWrap: 'wrap' }}
      >
        <input
          type="text"
          className="form-input"
          style={{ maxWidth: '340px' }}
          placeholder="Filter by recipient email..."
          value={recipientFilter}
          onChange={(e) => setRecipientFilter(e.target.value)}
        />
        <Button type="submit" variant="primary" size="sm">
          Refresh / Filter
        </Button>
      </form>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

      {loading ? (
        <LoadingSpinner size="md" text="Loading local outbound emails..." />
      ) : emails.length === 0 ? (
        <div className="card" style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          No emails recorded yet. Register an account, request an Email OTP, or trigger a Password Reset.
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(260px, 340px) minmax(0, 1fr)', gap: '1.25rem' }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem' }}>
            {emails.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setSelectedId(item.id)}
                style={{
                  textAlign: 'left',
                  padding: '0.85rem',
                  borderRadius: '10px',
                  border: activeEmail?.id === item.id ? '2px solid var(--primary)' : '1px solid var(--border-color)',
                  backgroundColor: activeEmail?.id === item.id ? '#fff1f2' : '#ffffff',
                  cursor: 'pointer',
                }}
              >
                <div style={{ fontSize: '0.72rem', fontWeight: 700, color: 'var(--primary)', textTransform: 'uppercase' }}>
                  {item.purpose} • {item.delivery_mode}
                </div>
                <div style={{ fontWeight: 700, fontSize: '0.9rem', color: 'var(--text-main)', marginTop: '0.2rem' }}>
                  {item.subject}
                </div>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
                  To: {item.recipient_email}
                </div>
              </button>
            ))}
          </div>

          {activeEmail && (
            <div className="card" style={{ padding: '1.5rem' }}>
              <div style={{ borderBottom: '1px solid var(--border-color)', paddingBottom: '0.85rem', marginBottom: '1rem' }}>
                <div style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)' }}>
                  {activeEmail.delivery_mode} • {activeEmail.status} • {new Date(activeEmail.created_at).toLocaleString()}
                </div>
                <h2 style={{ margin: '0.25rem 0', fontSize: '1.2rem' }}>{activeEmail.subject}</h2>
                <div style={{ fontSize: '0.85rem', color: 'var(--text-secondary)' }}>
                  From: <strong>{activeEmail.sender_email}</strong> → To: <strong>{activeEmail.recipient_email}</strong>
                </div>
                {actionPath && (
                  <div style={{ marginTop: '0.85rem' }}>
                    <Link to={actionPath} className="btn btn-primary btn-sm">
                      Click Verification Link &amp; Continue →
                    </Link>
                  </div>
                )}
              </div>
              <pre
                style={{
                  whiteSpace: 'pre-wrap',
                  backgroundColor: '#f8fafc',
                  border: '1px solid #e2e8f0',
                  borderRadius: '8px',
                  padding: '1rem',
                  fontSize: '0.84rem',
                  lineHeight: 1.55,
                  fontFamily: 'monospace',
                }}
              >
                {activeEmail.text_body}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default DevEmailsPage;
