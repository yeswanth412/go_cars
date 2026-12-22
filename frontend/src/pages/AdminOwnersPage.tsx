import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  getPendingOwners,
  approveOwner,
  rejectOwner,
  type AdminOwnerReviewItem,
} from '../api/admin';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import StatusBadge from '../components/common/StatusBadge';
import { UserIcon, CheckCircleIcon, XCircleIcon } from '../components/common/Icons';

export const AdminOwnersPage: React.FC = () => {
  const [owners, setOwners] = useState<AdminOwnerReviewItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [actionOwnerId, setActionOwnerId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const [rejectingOwner, setRejectingOwner] = useState<AdminOwnerReviewItem | null>(null);
  const [rejectReason, setRejectReason] = useState<string>('');

  const loadPending = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getPendingOwners();
      setOwners(data || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load pending owner applications.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadPending();
  }, []);

  const handleApprove = async (ownerId: number) => {
    setActionOwnerId(ownerId);
    setError(null);
    try {
      await approveOwner(ownerId);
      setOwners(owners.filter((o) => o.owner_id !== ownerId));
      setSuccessMsg(`Owner #${ownerId} approved for fleet onboarding.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Owner approval failed.');
    } finally {
      setActionOwnerId(null);
    }
  };

  const handleRejectSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!rejectingOwner) return;
    setActionOwnerId(rejectingOwner.owner_id);
    setError(null);
    try {
      await rejectOwner(rejectingOwner.owner_id, rejectReason.trim() || undefined);
      setOwners(owners.filter((o) => o.owner_id !== rejectingOwner.owner_id));
      setRejectingOwner(null);
      setRejectReason('');
      setSuccessMsg(`Owner #${rejectingOwner.owner_id} application rejected.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Owner rejection failed.');
    } finally {
      setActionOwnerId(null);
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
            Vehicle Owner Verification Queue
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.25rem' }}>
            Review owner business profiles, PAN/GST credentials, and fleet partner readiness.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={loadPending} isLoading={loading}>
          Refresh Queue
        </Button>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
      {successMsg && (
        <div className="alert alert-success" style={{ marginBottom: '1.5rem', padding: '1rem', borderRadius: 'var(--radius-sm)' }}>
          {successMsg}
        </div>
      )}

      {loading ? (
        <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" text="Loading pending owner profiles..." />
        </div>
      ) : owners.length === 0 ? (
        <div className="card" style={{ padding: '3rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          <UserIcon size={48} color="var(--border-color)" />
          <h3 style={{ marginTop: '1rem', color: 'var(--text-main)' }}>Owner Verification Queue Clear</h3>
          <p>No vehicle owner profiles are currently awaiting administrative review.</p>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
          {owners.map((owner) => (
            <div
              key={owner.owner_id}
              className="card"
              style={{
                padding: '1.5rem',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'flex-start',
                flexWrap: 'wrap',
                gap: '1.5rem',
              }}
            >
              <div style={{ flex: 1, minWidth: '280px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.5rem' }}>
                  <StatusBadge status={owner.verification_status} />
                  <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    Owner ID #{owner.owner_id} • {owner.business_type}
                  </span>
                </div>
                <h2 style={{ fontSize: '1.3rem', fontWeight: 700, margin: '0 0 0.5rem', color: 'var(--text-main)' }}>
                  {owner.business_name || owner.name}
                </h2>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.75rem', fontSize: '0.875rem' }}>
                  <div><span style={{ color: 'var(--text-muted)' }}>Contact:</span> <strong>{owner.name}</strong></div>
                  <div><span style={{ color: 'var(--text-muted)' }}>Email:</span> <strong>{owner.email}</strong></div>
                  <div><span style={{ color: 'var(--text-muted)' }}>City/State:</span> <strong>{owner.city || '—'}, {owner.state || '—'}</strong></div>
                  <div><span style={{ color: 'var(--text-muted)' }}>PAN:</span> <strong style={{ fontFamily: 'monospace' }}>{owner.pan_number || '—'}</strong></div>
                  <div><span style={{ color: 'var(--text-muted)' }}>GST:</span> <strong style={{ fontFamily: 'monospace' }}>{owner.gst_number || '—'}</strong></div>
                  <div><span style={{ color: 'var(--text-muted)' }}>Registered Cars:</span> <strong>{owner.total_cars}</strong></div>
                </div>
              </div>

              <div style={{ display: 'flex', gap: '0.75rem', alignSelf: 'center' }}>
                <Button
                  variant="outline"
                  onClick={() => setRejectingOwner(owner)}
                  disabled={actionOwnerId === owner.owner_id}
                >
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                    <XCircleIcon size={16} />
                    <span>Reject</span>
                  </span>
                </Button>
                <Button
                  variant="primary"
                  onClick={() => handleApprove(owner.owner_id)}
                  isLoading={actionOwnerId === owner.owner_id}
                  style={{ backgroundColor: '#16a34a' }}
                >
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                    <CheckCircleIcon size={16} />
                    <span>Approve Owner</span>
                  </span>
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      {rejectingOwner && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="modal-header">
              <h3>Reject Owner Profile</h3>
              <button className="modal-close-btn" onClick={() => setRejectingOwner(null)}>✕</button>
            </div>
            <form onSubmit={handleRejectSubmit}>
              <p style={{ fontSize: '0.9rem', marginBottom: '1rem' }}>
                Rejecting owner verification for <strong>{rejectingOwner.business_name || rejectingOwner.name}</strong> (#{rejectingOwner.owner_id}).
              </p>
              <div className="form-group" style={{ marginBottom: '1.25rem' }}>
                <label className="form-label" htmlFor="owner-reject-reason">Rejection Reason *</label>
                <textarea
                  id="owner-reject-reason"
                  className="form-input"
                  rows={3}
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  placeholder="Specify missing documents or compliance issue..."
                  required
                />
              </div>
              <div className="modal-actions">
                <Button type="button" variant="outline" onClick={() => setRejectingOwner(null)}>Cancel</Button>
                <Button type="submit" variant="primary" style={{ backgroundColor: '#be123c' }}>Confirm Rejection</Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

export default AdminOwnersPage;
