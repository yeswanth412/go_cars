import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  getPendingCustomers,
  approveCustomer,
  rejectCustomer,
  getAdminCustomersDirectory,
  type AdminCustomerDirectoryItem,
} from '../api/admin';
import StatusBadge from '../components/common/StatusBadge';
import type { CustomerVerification } from '../types/verification';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import { UserIcon, CheckCircleIcon, XCircleIcon } from '../components/common/Icons';

export const AdminCustomersPage: React.FC = () => {
  const [activeTab, setActiveTab] = useState<'pending' | 'directory'>('pending');
  const [customers, setCustomers] = useState<CustomerVerification[]>([]);
  const [directory, setDirectory] = useState<AdminCustomerDirectoryItem[]>([]);
  const [directoryTotal, setDirectoryTotal] = useState<number>(0);
  const [loading, setLoading] = useState<boolean>(true);
  const [actionUserId, setActionUserId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Reject modal state
  const [rejectingCustomer, setRejectingCustomer] = useState<CustomerVerification | null>(null);
  const [rejectReason, setRejectReason] = useState<string>('');

  useEffect(() => {
    loadPending();
  }, []);

  async function loadPending() {
    setLoading(true);
    setError(null);
    try {
      const [pendingData, dirData] = await Promise.all([
        getPendingCustomers(),
        getAdminCustomersDirectory(100, 0).catch(() => ({ items: [], total: 0 })),
      ]);
      setCustomers(pendingData);
      setDirectory(dirData.items || []);
      setDirectoryTotal(dirData.total || 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to retrieve customer verification records.');
    } finally {
      setLoading(false);
    }
  }

  const handleApprove = async (userId: number) => {
    setActionUserId(userId);
    setError(null);
    try {
      await approveCustomer(userId);
      setCustomers(customers.filter((c) => c.user_id !== userId));
      setSuccessMsg(`Customer KYC approved. User #${userId} is now authorized for self-drive rentals.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Approval failed.');
    } finally {
      setActionUserId(null);
    }
  };

  const handleRejectSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!rejectingCustomer) return;

    setActionUserId(rejectingCustomer.user_id);
    setError(null);
    try {
      await rejectCustomer(rejectingCustomer.user_id, rejectReason.trim() || undefined);
      setCustomers(customers.filter((c) => c.user_id !== rejectingCustomer.user_id));
      setRejectingCustomer(null);
      setRejectReason('');
      setSuccessMsg(`Customer verification application rejected.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Rejection failed.');
    } finally {
      setActionUserId(null);
    }
  };

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '2rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <Link to="/admin/dashboard" style={{ fontSize: '0.85rem', color: 'var(--primary)', fontWeight: 600 }}>
            ← Back to Admin Command Center
          </Link>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: '0.25rem 0 0', color: 'var(--text-main)' }}>
            Customer Self-Drive KYC Approvals
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.25rem' }}>
            Verify driving licenses to authorize customers for self-drive vehicle reservations.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={loadPending}>
          Refresh Queue
        </Button>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
      {successMsg && (
        <div className="alert alert-success" style={{ marginBottom: '1.5rem', padding: '1rem', borderRadius: 'var(--radius-sm)' }}>
          {successMsg}
        </div>
      )}

      {/* Section Tabs */}
      <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1.5rem' }}>
        <Button variant={activeTab === 'pending' ? 'primary' : 'outline'} size="sm" onClick={() => setActiveTab('pending')}>
          Pending KYC Queue ({customers.length})
        </Button>
        <Button variant={activeTab === 'directory' ? 'primary' : 'outline'} size="sm" onClick={() => setActiveTab('directory')}>
          Customer Directory ({directoryTotal})
        </Button>
      </div>

      {loading ? (
        <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" text="Loading customer records..." />
        </div>
      ) : activeTab === 'directory' ? (
        directory.length === 0 ? (
          <div className="card" style={{ padding: '3rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            <UserIcon size={48} color="var(--border-color)" />
            <h3 style={{ marginTop: '1rem', color: 'var(--text-main)' }}>No Registered Customers Found</h3>
          </div>
        ) : (
          <div className="card" style={{ padding: '1rem', overflowX: 'auto' }}>
            <table className="table" style={{ width: '100%', fontSize: '0.875rem' }}>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Customer</th>
                  <th>Contact</th>
                  <th>KYC Status</th>
                  <th>License #</th>
                  <th>Bookings</th>
                  <th>Account</th>
                </tr>
              </thead>
              <tbody>
                {directory.map((c) => (
                  <tr key={c.id}>
                    <td>#{c.id}</td>
                    <td style={{ fontWeight: 600 }}>{c.first_name} {c.last_name}</td>
                    <td>
                      <div>{c.email}</div>
                      <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{c.phone}</div>
                    </td>
                    <td><StatusBadge status={c.kyc_status} /></td>
                    <td style={{ fontFamily: 'monospace' }}>{c.license_number || '—'}</td>
                    <td><strong>{c.bookings_count}</strong></td>
                    <td>
                      <span className={`badge ${c.is_active ? 'badge-success' : 'badge-secondary'}`}>
                        {c.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : customers.length === 0 ? (
        <div className="card" style={{ padding: '3rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          <UserIcon size={48} color="var(--border-color)" />
          <h3 style={{ marginTop: '1rem', color: 'var(--text-main)' }}>No Pending Customer Applications</h3>
          <p>All submitted customer driving licenses have been reviewed.</p>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          {customers.map((app) => (
            <div
              key={app.user_id}
              className="card"
              style={{
                padding: '1.5rem',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                flexWrap: 'wrap',
                gap: '1.5rem',
              }}
            >
              <div style={{ flex: 1, minWidth: '280px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.5rem' }}>
                  <span className="badge badge-warning">KYC Submitted</span>
                  <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    User ID: #{app.user_id}
                  </span>
                </div>

                <h2 style={{ fontSize: '1.3rem', fontWeight: 700, margin: '0 0 0.5rem', color: 'var(--text-main)' }}>
                  {app.legal_name}
                </h2>

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.75rem', fontSize: '0.875rem' }}>
                  <div>
                    <span style={{ color: 'var(--text-muted)' }}>License Number:</span>{' '}
                    <strong style={{ fontFamily: 'monospace' }}>{app.license_number}</strong>
                  </div>
                  <div>
                    <span style={{ color: 'var(--text-muted)' }}>Expiry Date:</span>{' '}
                    <strong>{app.license_expiry_date}</strong>
                  </div>
                  <div>
                    <span style={{ color: 'var(--text-muted)' }}>Doc Type:</span>{' '}
                    <strong>{app.identity_doc_type}</strong>
                  </div>
                  <div>
                    <span style={{ color: 'var(--text-muted)' }}>Submitted:</span>{' '}
                    <strong>{new Date(app.submitted_at).toLocaleDateString()}</strong>
                  </div>
                </div>
              </div>

              <div style={{ display: 'flex', gap: '0.75rem' }}>
                <Button
                  variant="outline"
                  onClick={() => setRejectingCustomer(app)}
                  disabled={actionUserId === app.user_id}
                >
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                    <XCircleIcon size={16} />
                    <span>Reject</span>
                  </span>
                </Button>
                <Button
                  variant="primary"
                  onClick={() => handleApprove(app.user_id)}
                  isLoading={actionUserId === app.user_id}
                  style={{ backgroundColor: '#16a34a' }}
                >
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                    <CheckCircleIcon size={16} />
                    <span>Approve KYC</span>
                  </span>
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Reject Modal */}
      {rejectingCustomer && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="modal-header">
              <h3>Reject Customer KYC Application</h3>
              <button
                className="modal-close-btn"
                onClick={() => setRejectingCustomer(null)}
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleRejectSubmit}>
              <p style={{ fontSize: '0.9rem', color: 'var(--text-main)', marginBottom: '1rem' }}>
                Rejecting license application for <strong>{rejectingCustomer.legal_name}</strong> (License: {rejectingCustomer.license_number}).
              </p>

              <div className="form-group" style={{ marginBottom: '1.25rem' }}>
                <label className="form-label" htmlFor="cust-reject-reason">Rejection Reason</label>
                <textarea
                  id="cust-reject-reason"
                  className="form-input"
                  rows={3}
                  placeholder="e.g. License image expired, illegible name, or jurisdiction mismatch..."
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  required
                />
              </div>

              <div className="modal-actions">
                <Button type="button" variant="outline" onClick={() => setRejectingCustomer(null)}>
                  Cancel
                </Button>
                <Button type="submit" variant="primary" style={{ backgroundColor: '#be123c' }}>
                  Confirm Rejection
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

export default AdminCustomersPage;
