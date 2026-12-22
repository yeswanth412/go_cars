import React, { useEffect, useState } from 'react';
import { getMyNotifications } from '../api/notifications';
import type { NotificationItem } from '../types/notifications';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import StatusBadge from '../components/common/StatusBadge';

export const NotificationsPage: React.FC = () => {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [channelFilter, setChannelFilter] = useState<'ALL' | 'EMAIL' | 'SMS'>('ALL');
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const loadNotifications = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getMyNotifications(100, 0);
      setItems(data.items || []);
      setTotal(data.total || 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load notifications.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadNotifications();
  }, []);

  const filtered = items.filter((n) =>
    channelFilter === 'ALL' ? true : n.channel.toUpperCase() === channelFilter
  );

  return (
    <div className="container" style={{ padding: '2rem 1rem', maxWidth: '960px' }}>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: '1rem',
          marginBottom: '1.75rem',
        }}
      >
        <div>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>
            Notifications & Activity Alerts
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.35rem' }}>
            Persistent email and SMS alerts for bookings, payments, verifications, trips, and payouts ({total} total).
          </p>
        </div>
        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
          <select
            aria-label="Filter notifications by channel"
            className="form-input"
            value={channelFilter}
            onChange={(e) => setChannelFilter(e.target.value as 'ALL' | 'EMAIL' | 'SMS')}
            style={{ minWidth: '130px' }}
          >
            <option value="ALL">All Channels</option>
            <option value="EMAIL">Email Only</option>
            <option value="SMS">SMS Only</option>
          </select>
          <Button variant="outline" size="sm" onClick={loadNotifications} isLoading={loading}>
            Refresh
          </Button>
        </div>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

      {loading ? (
        <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" text="Loading your notifications..." />
        </div>
      ) : filtered.length === 0 ? (
        <div className="card" style={{ padding: '3rem 1.5rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          <div style={{ fontSize: '2.5rem', marginBottom: '0.75rem' }}>🔔</div>
          <h3 style={{ margin: '0 0 0.5rem', color: 'var(--text-main)' }}>No notifications yet</h3>
          <p style={{ margin: 0 }}>
            Updates for bookings, payments, verification reviews, trips, and payouts will appear here automatically.
          </p>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
          {filtered.map((n) => (
            <div
              key={n.id}
              className="card"
              style={{
                padding: '1.25rem',
                borderLeft: `4px solid ${
                  n.status === 'FAILED' ? '#be123c' : n.channel === 'SMS' ? '#0284c7' : '#16a34a'
                }`,
              }}
            >
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: '0.5rem',
                  marginBottom: '0.5rem',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                  <span className="badge badge-info">{n.channel}</span>
                  <span className="badge badge-secondary">{n.event_type.replace(/_/g, ' ')}</span>
                  <StatusBadge status={n.status} />
                </div>
                <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                  {new Date(n.created_at).toLocaleString('en-IN')}
                </span>
              </div>

              {n.subject && (
                <h3 style={{ margin: '0.25rem 0 0.35rem', fontSize: '1.05rem', fontWeight: 700, color: 'var(--text-main)' }}>
                  {n.subject}
                </h3>
              )}
              <p style={{ margin: '0 0 0.5rem', fontSize: '0.9rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                {n.message}
              </p>
              <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
                <span>Recipient: <strong>{n.recipient}</strong></span>
                {n.provider_name && <span>Adapter: {n.provider_name}</span>}
                {n.last_error && <span style={{ color: '#be123c' }}>Error: {n.last_error}</span>}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export default NotificationsPage;
