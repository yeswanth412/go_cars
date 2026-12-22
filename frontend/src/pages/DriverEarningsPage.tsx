import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getDriverEarnings, getDriverPayouts } from '../api/drivers';
import type { DriverEarningsSummaryResponse } from '../types/earnings';
import type { PayoutItem } from '../types/payouts';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import StatusBadge from '../components/common/StatusBadge';

export const DriverEarningsPage: React.FC = () => {
  const [earnings, setEarnings] = useState<DriverEarningsSummaryResponse | null>(null);
  const [payouts, setPayouts] = useState<PayoutItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function loadData() {
      setLoading(true);
      setError(null);
      try {
        const [earnData, payoutData] = await Promise.all([
          getDriverEarnings(),
          getDriverPayouts().catch(() => []),
        ]);
        setEarnings(earnData);
        setPayouts(payoutData);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to retrieve chauffeur earnings records.');
      } finally {
        setLoading(false);
      }
    }
    loadData();
  }, []);

  if (loading) {
    return (
      <div className="container" style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner size="lg" text="Loading chauffeur earnings..." />
      </div>
    );
  }

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '2rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>
            Chauffeur Earnings & Payout Ledger
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.35rem' }}>
            Driver charge accruals, cash trip deductions, and simulated banking disbursement records.
          </p>
        </div>
        <Link to="/driver/dashboard" className="btn btn-outline btn-sm">
          ← Back to Driver Portal
        </Link>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

      {/* KPI Stats */}
      <div
        className="kpi-grid"
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
          gap: '1.25rem',
          marginBottom: '2.5rem',
        }}
      >
        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Total Chauffeur Charges
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: 'var(--text-main)' }}>
            ₹{parseFloat(earnings?.total_driver_charges || '0').toLocaleString('en-IN')}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Across {earnings?.total_bookings || 0} completed trips
          </span>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Cash Collected by Driver
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: '#be123c' }}>
            - ₹{parseFloat(earnings?.total_cash_collected || '0').toLocaleString('en-IN')}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Deducted from payable ledger
          </span>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Total Settled (Disbursed)
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: '#16a34a' }}>
            ₹{parseFloat(earnings?.settled_amount || '0').toLocaleString('en-IN')}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Paid to registered bank account
          </span>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Net Remaining Balance
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: 'var(--primary)' }}>
            ₹{parseFloat(earnings?.remaining_payable_amount || '0').toLocaleString('en-IN')}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Eligible for upcoming payout run
          </span>
        </div>
      </div>

      {/* Disbursed Bank Payouts */}
      <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem' }}>
        <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: '0 0 1rem', color: 'var(--text-main)' }}>
          Disbursement Transfer History
        </h2>
        {payouts.length === 0 ? (
          <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem', margin: 0 }}>
            No bank disbursement transfers processed yet.
          </p>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="table" style={{ width: '100%', fontSize: '0.875rem' }}>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Bank Mask</th>
                  <th>IFSC</th>
                  <th>Banking Reference</th>
                  <th>Disbursed Net</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {payouts.map((p) => (
                  <tr key={p.id}>
                    <td>{p.disbursed_at ? new Date(p.disbursed_at).toLocaleDateString() : new Date(p.created_at).toLocaleDateString()}</td>
                    <td>{p.bank_account_mask || '••••••••'}</td>
                    <td>{p.bank_ifsc_code || '—'}</td>
                    <td style={{ fontFamily: 'monospace' }}>{p.banking_reference || 'Pending'}</td>
                    <td style={{ fontWeight: 700, color: '#16a34a' }}>
                      ₹{parseFloat(p.net_amount).toLocaleString('en-IN')}
                    </td>
                    <td>
                      <StatusBadge status={p.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Trip Settlements Breakdown Table */}
      <div className="card" style={{ padding: '1.5rem' }}>
        <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: '0 0 1rem', color: 'var(--text-main)' }}>
          Trip Settlement Items
        </h2>
        {!earnings?.items || earnings.items.length === 0 ? (
          <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem', margin: 0 }}>
            No trip earnings logged yet.
          </p>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="table" style={{ width: '100%', fontSize: '0.875rem' }}>
              <thead>
                <tr>
                  <th>Booking ID</th>
                  <th>Product</th>
                  <th>Gross Charge</th>
                  <th>Cash Collected</th>
                  <th>Net Entitlement</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {earnings.items.map((item) => (
                  <tr key={item.booking_id}>
                    <td style={{ fontFamily: 'monospace' }}>
                      <Link to={`/driver/trips/${item.booking_id}`} style={{ color: 'var(--primary)', fontWeight: 600 }}>
                        {item.booking_id.slice(0, 8)}...
                      </Link>
                    </td>
                    <td>{item.booking_type}</td>
                    <td>₹{parseFloat(item.driver_charge_gross).toLocaleString('en-IN')}</td>
                    <td style={{ color: '#be123c' }}>- ₹{parseFloat(item.cash_collected_by_driver).toLocaleString('en-IN')}</td>
                    <td style={{ fontWeight: 700, color: '#16a34a' }}>
                      ₹{parseFloat(item.net_driver_entitlement).toLocaleString('en-IN')}
                    </td>
                    <td>
                      <StatusBadge status={item.settlement_status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};

export default DriverEarningsPage;
