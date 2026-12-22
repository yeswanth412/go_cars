import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getOwnerEarnings, getOwnerPayouts } from '../api/owner';
import type { OwnerEarningsSummaryResponse } from '../types/earnings';
import type { PayoutItem } from '../types/payouts';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import StatusBadge from '../components/common/StatusBadge';

export const OwnerEarningsPage: React.FC = () => {
  const [earnings, setEarnings] = useState<OwnerEarningsSummaryResponse | null>(null);
  const [payouts, setPayouts] = useState<PayoutItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function loadData() {
      setLoading(true);
      setError(null);
      try {
        const [earnData, payoutData] = await Promise.all([
          getOwnerEarnings(),
          getOwnerPayouts().catch(() => []),
        ]);
        setEarnings(earnData);
        setPayouts(payoutData);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to retrieve owner financial records.');
      } finally {
        setLoading(false);
      }
    }
    loadData();
  }, []);

  if (loading) {
    return (
      <div className="container" style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner size="lg" text="Loading financial records..." />
      </div>
    );
  }

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '2rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>
            Owner Earnings & Banking Disbursements
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.35rem' }}>
            Authoritative double-entry settlement records, platform commissions, and banking disbursement ledger.
          </p>
        </div>
        <Link to="/owner/dashboard" className="btn btn-outline btn-sm">
          ← Back to Dashboard
        </Link>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

      {/* KPI Financial Overview Cards */}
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
            Gross Rental Bookings
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: 'var(--text-main)' }}>
            ₹{parseFloat(earnings?.gross_rental_earnings || '0').toLocaleString('en-IN')}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Across {earnings?.total_bookings || 0} completed rentals
          </span>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Platform Fee Deductions
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: '#be123c' }}>
            - ₹{parseFloat(earnings?.platform_deductions || '0').toLocaleString('en-IN')}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Standard 20% platform commission
          </span>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Total Disbursed (Settled)
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: '#16a34a' }}>
            ₹{parseFloat(earnings?.settled_amount || '0').toLocaleString('en-IN')}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Sent to registered bank account
          </span>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Net Payable (Pending Payout)
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: 'var(--primary)' }}>
            ₹{parseFloat(earnings?.remaining_payable_amount || '0').toLocaleString('en-IN')}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Scheduled for next payout cycle
          </span>
        </div>
      </div>

      {/* Disbursed Bank Payouts */}
      <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem' }}>
        <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: '0 0 1rem', color: 'var(--text-main)' }}>
          Disbursement Banking History
        </h2>
        {payouts.length === 0 ? (
          <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem', margin: 0 }}>
            No disbursement transfers processed yet. Pending earnings will appear here once payout runs are executed.
          </p>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="table" style={{ width: '100%', fontSize: '0.875rem' }}>
              <thead>
                <tr>
                  <th>Disbursement Date</th>
                  <th>Bank Account</th>
                  <th>IFSC</th>
                  <th>Banking Reference</th>
                  <th>Disbursed Amount</th>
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

      {/* Booking Settlements Breakdown Table */}
      <div className="card" style={{ padding: '1.5rem' }}>
        <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: '0 0 1rem', color: 'var(--text-main)' }}>
          Trip Settlement Ledger
        </h2>
        {!earnings?.items || earnings.items.length === 0 ? (
          <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem', margin: 0 }}>
            No settled trip records found.
          </p>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="table" style={{ width: '100%', fontSize: '0.875rem' }}>
              <thead>
                <tr>
                  <th>Booking ID</th>
                  <th>Vehicle</th>
                  <th>Trip Date</th>
                  <th>Gross Rental</th>
                  <th>Platform Fee</th>
                  <th>Net Entitlement</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {earnings.items.map((item) => (
                  <tr key={item.booking_id}>
                    <td style={{ fontFamily: 'monospace' }}>
                      <Link to={`/bookings/${item.booking_id}`} style={{ color: 'var(--primary)', fontWeight: 600 }}>
                        {item.booking_id.slice(0, 8)}...
                      </Link>
                    </td>
                    <td>{item.car_name || 'Vehicle'}</td>
                    <td>{new Date(item.created_at).toLocaleDateString()}</td>
                    <td>₹{parseFloat(item.gross_rental_amount).toLocaleString('en-IN')}</td>
                    <td style={{ color: '#be123c' }}>- ₹{parseFloat(item.platform_deduction).toLocaleString('en-IN')}</td>
                    <td style={{ fontWeight: 700, color: 'var(--primary)' }}>
                      ₹{parseFloat(item.net_owner_entitlement).toLocaleString('en-IN')}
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

export default OwnerEarningsPage;
