import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  getAdminPayments,
  getAdminRefunds,
  getPaymentReconciliation,
  reconcilePaymentById,
  triggerOperationalSweep,
  getSystemReadiness,
  type AdminPaymentItem,
  type AdminRefundItem,
  type AdminSweepResponse,
  type SystemReadinessResponse,
} from '../api/admin';
import { getAdminNotifications, retryAdminNotification } from '../api/notifications';
import { getAdminDamageReviews, reviewTripDamage } from '../api/trips';
import type { NotificationItem } from '../types/notifications';
import type { TripReturnResponse } from '../types/trips';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import StatusBadge from '../components/common/StatusBadge';

export const AdminOperationsPage: React.FC = () => {
  const [activeTab, setActiveTab] = useState<'overview' | 'payments' | 'notifications' | 'reconciliation' | 'damage_reviews'>('overview');
  const [readiness, setReadiness] = useState<SystemReadinessResponse | null>(null);
  const [payments, setPayments] = useState<AdminPaymentItem[]>([]);
  const [refunds, setRefunds] = useState<AdminRefundItem[]>([]);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [notifStatusFilter, setNotifStatusFilter] = useState<string>('');
  const [discrepancies, setDiscrepancies] = useState<Array<Record<string, unknown>>>([]);
  const [damageReviews, setDamageReviews] = useState<TripReturnResponse[]>([]);
  const [approvedCharges, setApprovedCharges] = useState<Record<string, string>>({});
  const [reviewNotes, setReviewNotes] = useState<Record<string, string>>({});
  const [sweepResult, setSweepResult] = useState<AdminSweepResponse | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [sweeping, setSweeping] = useState<boolean>(false);
  const [actionId, setActionId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    try {
      const [readyData, payData, refData, notifData, reconData, dmgData] = await Promise.all([
        getSystemReadiness().catch(() => null),
        getAdminPayments({ limit: 50 }).catch(() => ({ items: [], total: 0 })),
        getAdminRefunds({ limit: 50 }).catch(() => ({ items: [], total: 0 })),
        getAdminNotifications({ status_filter: notifStatusFilter || undefined, limit: 100 }).catch(() => ({ items: [], total: 0 })),
        getPaymentReconciliation().catch(() => []),
        getAdminDamageReviews('PENDING_REVIEW').catch(() => []),
      ]);
      setReadiness(readyData);
      setPayments(payData.items || []);
      setRefunds(refData.items || []);
      setNotifications(notifData.items || []);
      setDiscrepancies(reconData || []);
      setDamageReviews(dmgData || []);
      const initialCharges: Record<string, string> = {};
      (dmgData || []).forEach((d) => {
        initialCharges[d.booking_id] = String(d.claimed_damage_charge ?? d.new_damage_charge ?? 0);
      });
      setApprovedCharges(initialCharges);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load operations telemetry.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [notifStatusFilter]);

  const handleRunSweep = async () => {
    setSweeping(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const res = await triggerOperationalSweep();
      setSweepResult(res);
      setSuccessMsg(
        `Operational sweep completed (${res.status}): ${res.expired_payments_count} stale payments expired, ${res.discrepancies_audited_count} discrepancies audited, ${res.auto_repaired_count} auto-repaired.`
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Operational sweep failed.');
    } finally {
      setSweeping(false);
    }
  };

  const handleRetryNotification = async (id: string) => {
    setActionId(id);
    setError(null);
    try {
      const updated = await retryAdminNotification(id);
      setNotifications(notifications.map((n) => (n.id === id ? updated : n)));
      setSuccessMsg(`Notification ${id.slice(0, 8)} retry completed (status: ${updated.status}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Notification retry failed.');
    } finally {
      setActionId(null);
    }
  };

  const handleReconcilePayment = async (paymentId: string) => {
    setActionId(paymentId);
    setError(null);
    try {
      await reconcilePaymentById(paymentId);
      setSuccessMsg(`Reconciled payment ${paymentId.slice(0, 8)} successfully.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Payment reconciliation failed.');
    } finally {
      setActionId(null);
    }
  };

  const handleDamageDecision = async (bookingId: string, decision: 'APPROVED' | 'REJECTED') => {
    setActionId(bookingId);
    setError(null);
    try {
      const charge = decision === 'APPROVED' ? Number(approvedCharges[bookingId] || 0) : 0;
      await reviewTripDamage(bookingId, {
        decision,
        approved_damage_charge: charge,
        review_notes: reviewNotes[bookingId] || undefined,
      });
      setSuccessMsg(`Damage claim for booking ${bookingId.slice(0, 8)} ${decision}.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit damage review.');
    } finally {
      setActionId(null);
    }
  };

  const failedNotifCount = notifications.filter((n) => n.status === 'FAILED').length;

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <Link to="/admin/dashboard" style={{ fontSize: '0.85rem', color: 'var(--primary)', fontWeight: 600 }}>
            ← Back to Admin Command Center
          </Link>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: '0.25rem 0 0', color: 'var(--text-main)' }}>
            Operations, Payments & Notification Monitoring
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.25rem' }}>
            Real-time health diagnostics, payment & refund visibility, reconciliation audits, and failed notification retries.
          </p>
        </div>
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <Button variant="primary" size="sm" onClick={handleRunSweep} isLoading={sweeping}>
            Run Operational Sweep
          </Button>
          <Button variant="outline" size="sm" onClick={loadAll} isLoading={loading}>
            Refresh
          </Button>
        </div>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
      {successMsg && (
        <div className="alert alert-success" style={{ marginBottom: '1.25rem', padding: '1rem', borderRadius: 'var(--radius-sm)' }}>
          {successMsg}
        </div>
      )}

      {/* Navigation Tabs */}
      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '1.5rem', borderBottom: '1px solid var(--border-color)', paddingBottom: '0.75rem' }}>
        <Button variant={activeTab === 'overview' ? 'primary' : 'outline'} size="sm" onClick={() => setActiveTab('overview')}>
          System Health & Sweep
        </Button>
        <Button variant={activeTab === 'payments' ? 'primary' : 'outline'} size="sm" onClick={() => setActiveTab('payments')}>
          Payments ({payments.length}) & Refunds ({refunds.length})
        </Button>
        <Button variant={activeTab === 'notifications' ? 'primary' : 'outline'} size="sm" onClick={() => setActiveTab('notifications')}>
          Notifications ({notifications.length}{failedNotifCount > 0 ? ` • ${failedNotifCount} Failed` : ''})
        </Button>
        <Button variant={activeTab === 'reconciliation' ? 'primary' : 'outline'} size="sm" onClick={() => setActiveTab('reconciliation')}>
          Operational Failures ({discrepancies.length})
        </Button>
        <Button variant={activeTab === 'damage_reviews' ? 'primary' : 'outline'} size="sm" onClick={() => setActiveTab('damage_reviews')}>
          Damage Reviews ({damageReviews.length})
        </Button>
      </div>

      {loading ? (
        <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" text="Loading operational telemetry..." />
        </div>
      ) : (
        <>
          {activeTab === 'overview' && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '1.25rem' }}>
              <div className="card" style={{ padding: '1.5rem' }}>
                <h2 style={{ fontSize: '1.1rem', fontWeight: 700, margin: '0 0 1rem' }}>Live Backend Readiness</h2>
                {readiness ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', fontSize: '0.9rem' }}>
                    <div>Status: <StatusBadge status={readiness.status.toUpperCase()} /></div>
                    <div>Database: <strong>{readiness.database}</strong> ({readiness.db_latency_ms ?? '—'} ms)</div>
                    <div>Alembic Revision: <code style={{ fontWeight: 700 }}>{readiness.alembic_revision || '—'}</code></div>
                    <div>Environment: <strong>{readiness.environment}</strong></div>
                  </div>
                ) : (
                  <p style={{ color: 'var(--text-muted)' }}>Readiness probe unavailable.</p>
                )}
              </div>

              <div className="card" style={{ padding: '1.5rem' }}>
                <h2 style={{ fontSize: '1.1rem', fontWeight: 700, margin: '0 0 1rem' }}>Active Provider Modes</h2>
                {readiness?.providers ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', fontSize: '0.9rem' }}>
                    <div>Payment Gateway: <span className="badge badge-info">{readiness.providers.payment}</span></div>
                    <div>Banking / Payouts: <span className="badge badge-info">{readiness.providers.banking}</span></div>
                    <div>Notifications: <span className="badge badge-info">{readiness.providers.notifications}</span></div>
                    <div>Document Storage: <span className="badge badge-secondary">{readiness.providers.storage}</span></div>
                  </div>
                ) : (
                  <p style={{ color: 'var(--text-muted)' }}>Provider metadata unavailable.</p>
                )}
              </div>

              <div className="card" style={{ padding: '1.5rem' }}>
                <h2 style={{ fontSize: '1.1rem', fontWeight: 700, margin: '0 0 1rem' }}>Last Sweep Summary</h2>
                {sweepResult ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem', fontSize: '0.9rem' }}>
                    <div>Outcome: <StatusBadge status={sweepResult.status} /></div>
                    <div>Stale Pending Expired: <strong>{sweepResult.expired_payments_count}</strong></div>
                    <div>Discrepancies Audited: <strong>{sweepResult.discrepancies_audited_count}</strong></div>
                    <div>Auto-Repaired: <strong>{sweepResult.auto_repaired_count}</strong></div>
                    <div>Manual Review Needed: <strong>{sweepResult.manual_review_count}</strong></div>
                  </div>
                ) : (
                  <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem' }}>
                    Click "Run Operational Sweep" above to expire stale pending payments and audit ledger/booking discrepancies.
                  </p>
                )}
              </div>
            </div>
          )}

          {activeTab === 'payments' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
              <div className="card" style={{ padding: '1.25rem', overflowX: 'auto' }}>
                <h2 style={{ fontSize: '1.15rem', fontWeight: 700, margin: '0 0 1rem' }}>Platform Payments ({payments.length})</h2>
                {payments.length === 0 ? (
                  <p style={{ color: 'var(--text-muted)' }}>No payment records found.</p>
                ) : (
                  <table className="table" style={{ width: '100%', fontSize: '0.85rem' }}>
                    <thead>
                      <tr>
                        <th>Payment ID</th>
                        <th>Booking</th>
                        <th>Gateway</th>
                        <th>Stage</th>
                        <th>Amount</th>
                        <th>Status</th>
                        <th>Date</th>
                      </tr>
                    </thead>
                    <tbody>
                      {payments.map((p) => (
                        <tr key={p.id}>
                          <td style={{ fontFamily: 'monospace' }}>{p.id.slice(0, 8)}...</td>
                          <td style={{ fontFamily: 'monospace' }}>{p.booking_id.slice(0, 8)}...</td>
                          <td><span className="badge badge-secondary">{p.payment_gateway}</span></td>
                          <td>{p.payment_stage}</td>
                          <td style={{ fontWeight: 700 }}>₹{parseFloat(p.amount).toLocaleString('en-IN')}</td>
                          <td><StatusBadge status={p.status} /></td>
                          <td>{p.created_at ? new Date(p.created_at).toLocaleString('en-IN') : '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>

              <div className="card" style={{ padding: '1.25rem', overflowX: 'auto' }}>
                <h2 style={{ fontSize: '1.15rem', fontWeight: 700, margin: '0 0 1rem' }}>Platform Refunds ({refunds.length})</h2>
                {refunds.length === 0 ? (
                  <p style={{ color: 'var(--text-muted)' }}>No refund records found.</p>
                ) : (
                  <table className="table" style={{ width: '100%', fontSize: '0.85rem' }}>
                    <thead>
                      <tr>
                        <th>Refund ID</th>
                        <th>Booking</th>
                        <th>Amount</th>
                        <th>Reason</th>
                        <th>Status</th>
                        <th>Date</th>
                      </tr>
                    </thead>
                    <tbody>
                      {refunds.map((r) => (
                        <tr key={r.id}>
                          <td style={{ fontFamily: 'monospace' }}>{r.id.slice(0, 8)}...</td>
                          <td style={{ fontFamily: 'monospace' }}>{r.booking_id.slice(0, 8)}...</td>
                          <td style={{ fontWeight: 700, color: '#0369a1' }}>₹{parseFloat(r.amount).toLocaleString('en-IN')}</td>
                          <td>{r.reason}</td>
                          <td><StatusBadge status={r.status} /></td>
                          <td>{r.created_at ? new Date(r.created_at).toLocaleString('en-IN') : '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          )}

          {activeTab === 'notifications' && (
            <div className="card" style={{ padding: '1.25rem', overflowX: 'auto' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.75rem' }}>
                <h2 style={{ fontSize: '1.15rem', fontWeight: 700, margin: 0 }}>Notification Delivery Monitor</h2>
                <select
                  aria-label="Filter notifications by delivery status"
                  className="form-input"
                  value={notifStatusFilter}
                  onChange={(e) => setNotifStatusFilter(e.target.value)}
                >
                  <option value="">All Statuses</option>
                  <option value="FAILED">FAILED Only</option>
                  <option value="SENT">SENT Only</option>
                  <option value="PENDING">PENDING Only</option>
                </select>
              </div>
              {notifications.length === 0 ? (
                <p style={{ color: 'var(--text-muted)' }}>No notifications match the selected filter.</p>
              ) : (
                <table className="table" style={{ width: '100%', fontSize: '0.85rem' }}>
                  <thead>
                    <tr>
                      <th>Event</th>
                      <th>Channel</th>
                      <th>Recipient</th>
                      <th>Adapter</th>
                      <th>Retries</th>
                      <th>Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {notifications.map((n) => (
                      <tr key={n.id}>
                        <td>
                          <div style={{ fontWeight: 600 }}>{n.event_type}</div>
                          {n.last_error && <div style={{ fontSize: '0.75rem', color: '#be123c' }}>{n.last_error}</div>}
                        </td>
                        <td><span className="badge badge-info">{n.channel}</span></td>
                        <td>{n.recipient}</td>
                        <td>{n.provider_name || '—'}</td>
                        <td>{n.retry_count}</td>
                        <td><StatusBadge status={n.status} /></td>
                        <td>
                          {n.status === 'FAILED' ? (
                            <Button
                              variant="primary"
                              size="sm"
                              onClick={() => handleRetryNotification(n.id)}
                              isLoading={actionId === n.id}
                            >
                              Retry Delivery
                            </Button>
                          ) : (
                            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Delivered</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {activeTab === 'reconciliation' && (
            <div className="card" style={{ padding: '1.25rem', overflowX: 'auto' }}>
              <h2 style={{ fontSize: '1.15rem', fontWeight: 700, margin: '0 0 1rem' }}>
                Payment & Booking Reconciliation Discrepancies ({discrepancies.length})
              </h2>
              {discrepancies.length === 0 ? (
                <div style={{ padding: '2rem', textAlign: 'center', color: '#166534' }}>
                  ✓ Zero reconciliation discrepancies detected. All payments, bookings, and General Ledger entries are synchronized.
                </div>
              ) : (
                <table className="table" style={{ width: '100%', fontSize: '0.85rem' }}>
                  <thead>
                    <tr>
                      <th>Payment ID</th>
                      <th>Booking ID</th>
                      <th>Issue / Action Required</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {discrepancies.map((d, idx) => {
                      const pid = String(d.payment_id || '');
                      return (
                        <tr key={pid || idx}>
                          <td style={{ fontFamily: 'monospace' }}>{pid ? `${pid.slice(0, 8)}...` : '—'}</td>
                          <td style={{ fontFamily: 'monospace' }}>{String(d.booking_id || '—').slice(0, 8)}</td>
                          <td>{String(d.requires_action || d.reason || 'MANUAL_REVIEW')}</td>
                          <td>
                            {pid && (
                              <Button
                                variant="primary"
                                size="sm"
                                onClick={() => handleReconcilePayment(pid)}
                                isLoading={actionId === pid}
                              >
                                Reconcile
                              </Button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {activeTab === 'damage_reviews' && (
            <div className="card" style={{ padding: '1.25rem', overflowX: 'auto' }}>
              <h2 style={{ fontSize: '1.15rem', fontWeight: 700, margin: '0 0 1rem' }}>
                Pending Post-Trip Damage Reviews ({damageReviews.length})
              </h2>
              {damageReviews.length === 0 ? (
                <div style={{ padding: '2rem', textAlign: 'center', color: '#166534' }}>
                  ✓ No pending post-trip damage inspections awaiting review.
                </div>
              ) : (
                <table className="table" style={{ width: '100%', fontSize: '0.85rem' }}>
                  <thead>
                    <tr>
                      <th>Booking ID</th>
                      <th>Observations</th>
                      <th>Claimed Charge (₹)</th>
                      <th>Approved Charge (₹)</th>
                      <th>Notes</th>
                      <th>Decision</th>
                    </tr>
                  </thead>
                  <tbody>
                    {damageReviews.map((d) => (
                      <tr key={d.id}>
                        <td style={{ fontFamily: 'monospace' }}>{d.booking_id.slice(0, 8)}...</td>
                        <td>{d.new_damage_observations || d.return_condition}</td>
                        <td>₹{Number(d.claimed_damage_charge || 0).toLocaleString('en-IN')}</td>
                        <td>
                          <input
                            type="number"
                            min="0"
                            step="0.01"
                            className="form-input"
                            style={{ width: '110px' }}
                            value={approvedCharges[d.booking_id] ?? '0'}
                            onChange={(e) =>
                              setApprovedCharges({ ...approvedCharges, [d.booking_id]: e.target.value })
                            }
                          />
                        </td>
                        <td>
                          <input
                            type="text"
                            placeholder="Review notes"
                            className="form-input"
                            style={{ width: '160px' }}
                            value={reviewNotes[d.booking_id] ?? ''}
                            onChange={(e) =>
                              setReviewNotes({ ...reviewNotes, [d.booking_id]: e.target.value })
                            }
                          />
                        </td>
                        <td>
                          <div style={{ display: 'flex', gap: '0.4rem' }}>
                            <Button
                              variant="primary"
                              size="sm"
                              onClick={() => handleDamageDecision(d.booking_id, 'APPROVED')}
                              isLoading={actionId === d.booking_id}
                            >
                              Approve
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => handleDamageDecision(d.booking_id, 'REJECTED')}
                              isLoading={actionId === d.booking_id}
                            >
                              Reject
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
};

export default AdminOperationsPage;
