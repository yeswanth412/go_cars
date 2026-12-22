import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  getPayoutRuns,
  getPayoutRun,
  createPayoutRun,
  approvePayoutRun,
  processPayoutRun,
  reconcilePayoutRun,
  retryPayoutRun,
} from '../api/admin';
import type { PayoutRun, PayoutRunCreateRequest } from '../types/payouts';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import StatusBadge from '../components/common/StatusBadge';
import { ShieldCheckIcon, PlusIcon } from '../components/common/Icons';

export const AdminPayoutsPage: React.FC = () => {
  const [payoutRuns, setPayoutRuns] = useState<PayoutRun[]>([]);
  const [selectedRun, setSelectedRun] = useState<PayoutRun | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [runLoading, setRunLoading] = useState<boolean>(false);
  const [actionLoading, setActionLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Create Payout Run Modal state
  const [showCreateModal, setShowCreateModal] = useState<boolean>(false);
  const [periodStart, setPeriodStart] = useState<string>(() => {
    const d = new Date();
    d.setDate(d.getDate() - 14);
    return d.toISOString().split('T')[0] + 'T00:00';
  });
  const [periodEnd, setPeriodEnd] = useState<string>(() => {
    const d = new Date();
    return d.toISOString().split('T')[0] + 'T23:59';
  });
  const [partnerTypeFilter, setPartnerTypeFilter] = useState<'ALL' | 'OWNER' | 'DRIVER'>('ALL');
  const [creating, setCreating] = useState<boolean>(false);

  useEffect(() => {
    loadRuns();
  }, []);

  async function loadRuns() {
    setLoading(true);
    setError(null);
    try {
      const runs = await getPayoutRuns();
      setPayoutRuns(runs);
      if (runs.length > 0 && !selectedRun) {
        loadRunDetail(runs[0].id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load payout runs.');
    } finally {
      setLoading(false);
    }
  }

  async function loadRunDetail(runId: string) {
    setRunLoading(true);
    try {
      const run = await getPayoutRun(runId);
      setSelectedRun(run);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load payout run details.');
    } finally {
      setRunLoading(false);
    }
  }

  const handleCreateRun = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreating(true);
    setError(null);
    try {
      const payload: PayoutRunCreateRequest = {
        period_start: new Date(periodStart).toISOString(),
        period_end: new Date(periodEnd).toISOString(),
        currency: 'INR',
        partner_type: partnerTypeFilter === 'ALL' ? undefined : partnerTypeFilter,
      };
      const created = await createPayoutRun(payload);
      setShowCreateModal(false);
      await loadRuns();
      setSelectedRun(created);
      setSuccessMsg(`Draft payout run ${created.batch_reference} created with ${created.total_partners} partners.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create payout run.');
    } finally {
      setCreating(false);
    }
  };

  const handleApprove = async () => {
    if (!selectedRun) return;
    setActionLoading(true);
    setError(null);
    try {
      const approved = await approvePayoutRun(selectedRun.id);
      setSelectedRun(approved);
      setPayoutRuns(payoutRuns.map((r) => (r.id === approved.id ? approved : r)));
      setSuccessMsg(`Payout batch ${approved.batch_reference} is APPROVED for banking disbursement.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Batch approval failed.');
    } finally {
      setActionLoading(false);
    }
  };

  const handleProcess = async () => {
    if (!selectedRun) return;
    setActionLoading(true);
    setError(null);
    try {
      const processed = await processPayoutRun(selectedRun.id);
      setSelectedRun(processed);
      setPayoutRuns(payoutRuns.map((r) => (r.id === processed.id ? processed : r)));
      setSuccessMsg(`Banking disbursement simulated successfully for ${processed.total_partners} partners.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Disbursement execution failed.');
    } finally {
      setActionLoading(false);
    }
  };

  const handleReconcile = async () => {
    if (!selectedRun) return;
    setActionLoading(true);
    setError(null);
    try {
      const res = await reconcilePayoutRun(selectedRun.id);
      await loadRunDetail(selectedRun.id);
      setSuccessMsg(
        `Reconciliation complete: ${res.matched_count} matched, ${res.mismatch_count} mismatched, ${res.unknown_count} unknown.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Reconciliation failed.');
    } finally {
      setActionLoading(false);
    }
  };

  const handleRetryFailed = async () => {
    if (!selectedRun) return;
    setActionLoading(true);
    setError(null);
    try {
      const retried = await retryPayoutRun(selectedRun.id);
      setSelectedRun(retried);
      setPayoutRuns(payoutRuns.map((r) => (r.id === retried.id ? retried : r)));
      setSuccessMsg(`Failed payout items retried for batch ${retried.batch_reference}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Retry failed.');
    } finally {
      setActionLoading(false);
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
            Partner Payout Runs & Banking Disbursement
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.25rem' }}>
            Aggregate eligible owner and driver settlements, execute simulated disbursements, and reconcile General Ledger.
          </p>
        </div>
        <Button variant="primary" onClick={() => setShowCreateModal(true)}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
            <PlusIcon size={16} />
            <span>Create Payout Run</span>
          </span>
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
          <LoadingSpinner size="lg" text="Loading payout batches..." />
        </div>
      ) : payoutRuns.length === 0 ? (
        <div className="card" style={{ padding: '3rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          <ShieldCheckIcon size={48} color="var(--border-color)" />
          <h3 style={{ marginTop: '1rem', color: 'var(--text-main)' }}>No Payout Batches Created</h3>
          <p>Generate a new payout run above to aggregate eligible partner earnings.</p>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(280px, 1fr) 2fr', gap: '1.5rem' }}>
          {/* Payout Run Batches List */}
          <div className="card" style={{ padding: '1rem', height: 'fit-content', maxHeight: '750px', overflowY: 'auto' }}>
            <h2 style={{ fontSize: '1rem', fontWeight: 700, margin: '0 0 1rem', paddingBottom: '0.5rem', borderBottom: '1px solid var(--border-color)' }}>
              Payout Batches ({payoutRuns.length})
            </h2>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              {payoutRuns.map((run) => (
                <div
                  key={run.id}
                  onClick={() => loadRunDetail(run.id)}
                  style={{
                    padding: '0.85rem',
                    borderRadius: 'var(--radius-sm)',
                    border: `1px solid ${selectedRun?.id === run.id ? 'var(--primary)' : 'var(--border-color)'}`,
                    backgroundColor: selectedRun?.id === run.id ? 'rgba(225, 29, 72, 0.04)' : 'transparent',
                    cursor: 'pointer',
                    transition: 'all 0.15s ease',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.35rem' }}>
                    <span style={{ fontSize: '0.85rem', fontWeight: 700, fontFamily: 'monospace', color: 'var(--text-main)' }}>
                      {run.batch_reference}
                    </span>
                    <StatusBadge status={run.status} />
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    <span>{run.total_partners} partners</span>
                    <strong style={{ color: 'var(--text-main)' }}>
                      ₹{parseFloat(run.total_net_amount).toLocaleString('en-IN')}
                    </strong>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Selected Run Details */}
          <div className="card" style={{ padding: '1.5rem' }}>
            {runLoading ? (
              <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
                <LoadingSpinner size="md" text="Loading batch details..." />
              </div>
            ) : selectedRun ? (
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '1rem', paddingBottom: '1.25rem', borderBottom: '1px solid var(--border-color)', marginBottom: '1.5rem' }}>
                  <div>
                    <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)', fontFamily: 'monospace' }}>
                      Batch ID: {selectedRun.id}
                    </span>
                    <h2 style={{ fontSize: '1.45rem', fontWeight: 800, margin: '0.25rem 0', color: 'var(--text-main)' }}>
                      {selectedRun.batch_reference}
                    </h2>
                    <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                      Period: {new Date(selectedRun.period_start).toLocaleDateString()} → {new Date(selectedRun.period_end).toLocaleDateString()}
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                    <StatusBadge status={selectedRun.status} />

                    {selectedRun.status === 'DRAFT' && (
                      <Button variant="primary" size="sm" onClick={handleApprove} isLoading={actionLoading} style={{ backgroundColor: '#16a34a' }}>
                        Approve Batch
                      </Button>
                    )}

                    {selectedRun.status === 'APPROVED' && (
                      <Button variant="primary" size="sm" onClick={handleProcess} isLoading={actionLoading}>
                        Process Disbursement
                      </Button>
                    )}

                    {(selectedRun.status === 'PROCESSING' ||
                      selectedRun.status === 'SETTLED' ||
                      selectedRun.status === 'PARTIALLY_SETTLED') && (
                      <Button variant="outline" size="sm" onClick={handleReconcile} isLoading={actionLoading}>
                        Reconcile Bank
                      </Button>
                    )}

                    {(selectedRun.status === 'PARTIALLY_SETTLED' ||
                      selectedRun.status === 'FAILED' ||
                      (selectedRun.items || []).some((i) => i.status === 'FAILED')) && (
                      <Button variant="primary" size="sm" onClick={handleRetryFailed} isLoading={actionLoading}>
                        Retry Failed Items
                      </Button>
                    )}
                  </div>
                </div>

                {/* Batch Metrics */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '1rem', marginBottom: '1.5rem' }}>
                  <div style={{ padding: '0.75rem', backgroundColor: 'var(--bg-secondary)', borderRadius: 'var(--radius-sm)' }}>
                    <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Partners</span>
                    <div style={{ fontSize: '1.2rem', fontWeight: 700 }}>{selectedRun.total_partners}</div>
                  </div>
                  <div style={{ padding: '0.75rem', backgroundColor: 'var(--bg-secondary)', borderRadius: 'var(--radius-sm)' }}>
                    <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Gross Earnings</span>
                    <div style={{ fontSize: '1.2rem', fontWeight: 700 }}>
                      ₹{parseFloat(selectedRun.total_gross_amount).toLocaleString('en-IN')}
                    </div>
                  </div>
                  <div style={{ padding: '0.75rem', backgroundColor: 'var(--bg-secondary)', borderRadius: 'var(--radius-sm)' }}>
                    <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Deductions</span>
                    <div style={{ fontSize: '1.2rem', fontWeight: 700, color: '#be123c' }}>
                      - ₹{parseFloat(selectedRun.total_deductions_amount).toLocaleString('en-IN')}
                    </div>
                  </div>
                  <div style={{ padding: '0.75rem', backgroundColor: 'rgba(22, 163, 74, 0.08)', borderRadius: 'var(--radius-sm)' }}>
                    <span style={{ fontSize: '0.75rem', color: '#166534' }}>Net Disbursable</span>
                    <div style={{ fontSize: '1.2rem', fontWeight: 800, color: '#166534' }}>
                      ₹{parseFloat(selectedRun.total_net_amount).toLocaleString('en-IN')}
                    </div>
                  </div>
                </div>

                {/* Payout Items Table */}
                <h3 style={{ fontSize: '1.1rem', fontWeight: 700, margin: '0 0 0.75rem', color: 'var(--text-main)' }}>
                  Disbursement Line Items ({selectedRun.items?.length || 0})
                </h3>
                {selectedRun.items && selectedRun.items.length > 0 ? (
                  <div style={{ overflowX: 'auto', maxHeight: '350px' }}>
                    <table className="table" style={{ width: '100%', fontSize: '0.85rem' }}>
                      <thead>
                        <tr>
                          <th>Partner</th>
                          <th>Type</th>
                          <th>Net Payable</th>
                          <th>Bank Mask</th>
                          <th>IFSC</th>
                          <th>Banking Ref</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {selectedRun.items.map((item) => (
                          <tr key={item.id}>
                            <td>#{item.partner_id}</td>
                            <td>
                              <span className="badge badge-info" style={{ fontSize: '0.7rem' }}>
                                {item.partner_type}
                              </span>
                            </td>
                            <td style={{ fontWeight: 700, color: '#16a34a' }}>
                              ₹{parseFloat(item.net_amount).toLocaleString('en-IN')}
                            </td>
                            <td>{item.bank_account_mask || '••••••••'}</td>
                            <td>{item.bank_ifsc_code || '—'}</td>
                            <td style={{ fontFamily: 'monospace' }}>{item.banking_reference || 'Pending'}</td>
                            <td>
                              <StatusBadge status={item.status} />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                    No line items attached to this run.
                  </p>
                )}
              </div>
            ) : null}
          </div>
        </div>
      )}

      {/* Create Modal */}
      {showCreateModal && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="modal-header">
              <h3>Create Partner Payout Batch</h3>
              <button
                className="modal-close-btn"
                onClick={() => setShowCreateModal(false)}
                disabled={creating}
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleCreateRun}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="period-start">Period Start (UTC) *</label>
                  <input
                    id="period-start"
                    type="datetime-local"
                    className="form-input"
                    value={periodStart}
                    onChange={(e) => setPeriodStart(e.target.value)}
                    required
                  />
                </div>

                <div className="form-group">
                  <label className="form-label" htmlFor="period-end">Period End (UTC) *</label>
                  <input
                    id="period-end"
                    type="datetime-local"
                    className="form-input"
                    value={periodEnd}
                    onChange={(e) => setPeriodEnd(e.target.value)}
                    required
                  />
                </div>
              </div>

              <div className="form-group" style={{ marginBottom: '1.5rem' }}>
                <label className="form-label" htmlFor="partner-type-filter">Partner Filter</label>
                <select
                  id="partner-type-filter"
                  className="form-input"
                  value={partnerTypeFilter}
                  onChange={(e) => setPartnerTypeFilter(e.target.value as any)}
                >
                  <option value="ALL">All Partners (Owners & Chauffeurs)</option>
                  <option value="OWNER">Vehicle Owners Only</option>
                  <option value="DRIVER">Chauffeurs Only</option>
                </select>
              </div>

              <div className="modal-actions">
                <Button type="button" variant="outline" onClick={() => setShowCreateModal(false)} disabled={creating}>
                  Cancel
                </Button>
                <Button type="submit" variant="primary" isLoading={creating}>
                  Generate Payout Batch
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

export default AdminPayoutsPage;
