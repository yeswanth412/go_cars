import React, { useEffect, useState } from 'react';
import {
  getUnsettledBookings,
  previewBookingSettlement,
  postBookingSettlement,
} from '../api/admin';
import type {
  UnsettledBookingItem,
  BookingSettlementBreakdown,
  AdminPostSettlementResponse,
} from '../types/earnings';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';
import LoadingSpinner from '../components/common/LoadingSpinner';

export const AdminSettlementsPage: React.FC = () => {
  const [unsettledList, setUnsettledList] = useState<UnsettledBookingItem[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  // Preview & Posting state
  const [selectedBookingId, setSelectedBookingId] = useState<string | null>(null);
  const [previewData, setPreviewData] = useState<BookingSettlementBreakdown | null>(null);
  const [isLoadingPreview, setIsLoadingPreview] = useState<boolean>(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const [isPosting, setIsPosting] = useState<boolean>(false);
  const [postResult, setPostResult] = useState<AdminPostSettlementResponse | null>(null);
  const [postError, setPostError] = useState<string | null>(null);

  const fetchUnsettled = async () => {
    setIsLoading(true);
    setErrorMessage(null);
    try {
      const data = await getUnsettledBookings();
      setUnsettledList(data);
    } catch (err: any) {
      setErrorMessage(err.message || 'Failed to retrieve unsettled bookings list.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchUnsettled();
  }, []);

  const handleOpenInspect = async (bookingId: string) => {
    setSelectedBookingId(bookingId);
    setPreviewData(null);
    setPreviewError(null);
    setPostResult(null);
    setPostError(null);
    setIsLoadingPreview(true);

    try {
      const breakdown = await previewBookingSettlement(bookingId);
      setPreviewData(breakdown);
    } catch (err: any) {
      setPreviewError(err.message || 'Failed to generate settlement calculation preview.');
    } finally {
      setIsLoadingPreview(false);
    }
  };

  const handleCloseModal = () => {
    setSelectedBookingId(null);
    setPreviewData(null);
    setPreviewError(null);
    setPostResult(null);
    setPostError(null);
  };

  const handleConfirmPost = async () => {
    if (!selectedBookingId) return;
    setIsPosting(true);
    setPostError(null);

    try {
      const result = await postBookingSettlement(selectedBookingId);
      setPostResult(result);
      setSuccessMessage(
        `Settlement posted successfully to General Ledger! Reference: ${result.reference_id}`
      );
      // Refresh unsettled list in background
      await fetchUnsettled();
    } catch (err: any) {
      setPostError(err.message || 'Failed to post settlement obligation to General Ledger.');
    } finally {
      setIsPosting(false);
    }
  };

  return (
    <div style={{ maxWidth: '1200px', margin: '0 auto', padding: '2rem 1rem' }}>
      {/* Header */}
      <div style={{ marginBottom: '2rem' }}>
        <h1 style={{ fontSize: '2rem', fontWeight: '700', color: 'var(--secondary)' }}>
          Financial Settlement Operations
        </h1>
        <p style={{ color: 'var(--text-secondary)', marginTop: '0.25rem', maxWidth: '800px' }}>
          Inspect completed trip calculations and post authoritative revenue recognition and partner settlement
          obligations directly to GoCars' append-only General Ledger.
        </p>
      </div>

      {/* Global Alerts */}
      {successMessage && (
        <div style={{
          padding: '1rem',
          backgroundColor: 'var(--success-light)',
          border: '1px solid var(--success-border)',
          borderRadius: 'var(--radius-md)',
          color: '#065f46',
          marginBottom: '1.5rem',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
        }}>
          <span>✓ {successMessage}</span>
          <button
            onClick={() => setSuccessMessage(null)}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#065f46', fontWeight: 'bold' }}
          >
            ✕
          </button>
        </div>
      )}

      {errorMessage && (
        <ErrorAlert
          message={errorMessage}
          onRetry={fetchUnsettled}
          className="mb-6"
        />
      )}

      {/* Main Table */}
      {isLoading ? (
        <div style={{ padding: '4rem 0', textAlign: 'center' }}>
          <LoadingSpinner size="lg" text="Loading unsettled bookings from server..." />
        </div>
      ) : unsettledList.length === 0 ? (
        <div style={{
          backgroundColor: 'var(--bg-card)',
          border: '1px solid var(--border-color)',
          borderRadius: 'var(--radius-lg)',
          padding: '4rem 2rem',
          textAlign: 'center',
        }}>
          <span style={{ fontSize: '3rem', display: 'block', marginBottom: '1rem' }}>🎉</span>
          <h3 style={{ fontSize: '1.25rem', fontWeight: '600', color: 'var(--secondary)' }}>
            All Completed Bookings Are Settled
          </h3>
          <p style={{ color: 'var(--text-secondary)', maxWidth: '480px', margin: '0.5rem auto 1.5rem auto' }}>
            There are currently no completed bookings awaiting revenue recognition or partner obligation posting.
          </p>
          <Button variant="outline" onClick={fetchUnsettled}>
            Refresh Ledger Status
          </Button>
        </div>
      ) : (
        <div style={{ backgroundColor: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', overflow: 'hidden' }}>
          <div style={{ padding: '1.25rem 1.5rem', borderBottom: '1px solid var(--border-color)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <h2 style={{ fontSize: '1.125rem', fontWeight: '600', color: 'var(--secondary)' }}>
                Completed Bookings Awaiting Settlement ({unsettledList.length})
              </h2>
              <span style={{ fontSize: '0.8125rem', color: 'var(--text-muted)' }}>
                Terminal completed trips ready for double-entry obligation posting
              </span>
            </div>
            <Button variant="outline" size="sm" onClick={fetchUnsettled}>
              Refresh
            </Button>
          </div>

          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '0.875rem' }}>
              <thead>
                <tr style={{ backgroundColor: 'var(--bg-alt)', borderBottom: '1px solid var(--border-color)', color: 'var(--text-muted)', fontSize: '0.75rem', textTransform: 'uppercase' }}>
                  <th style={{ padding: '0.75rem 1rem' }}>Booking ID</th>
                  <th style={{ padding: '0.75rem 1rem' }}>Product</th>
                  <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Total Paid</th>
                  <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Owner Share</th>
                  <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Driver Share</th>
                  <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Platform Fee</th>
                  <th style={{ padding: '0.75rem 1rem', textAlign: 'center' }}>Eligibility</th>
                  <th style={{ padding: '0.75rem 1rem' }}>Completed At</th>
                  <th style={{ padding: '0.75rem 1rem', textAlign: 'center' }}>Action</th>
                </tr>
              </thead>
              <tbody>
                {unsettledList.map((item) => (
                  <tr key={item.booking_id} style={{ borderBottom: '1px solid var(--border-color)' }}>
                    <td style={{ padding: '0.75rem 1rem', fontFamily: 'monospace', fontWeight: '600' }}>
                      {item.booking_id.slice(0, 8)}...
                    </td>
                    <td style={{ padding: '0.75rem 1rem' }}>
                      <span style={{ fontSize: '0.75rem', padding: '0.2rem 0.5rem', backgroundColor: 'var(--bg-alt)', borderRadius: 'var(--radius-sm)' }}>
                        {item.booking_type}
                      </span>
                    </td>
                    <td style={{ padding: '0.75rem 1rem', textAlign: 'right', fontWeight: '600' }}>
                      ₹{Number(item.total_paid).toFixed(2)}
                    </td>
                    <td style={{ padding: '0.75rem 1rem', textAlign: 'right', color: 'var(--primary)' }}>
                      ₹{Number(item.owner_entitlement).toFixed(2)}
                    </td>
                    <td style={{ padding: '0.75rem 1rem', textAlign: 'right', color: 'var(--text-secondary)' }}>
                      ₹{Number(item.driver_entitlement).toFixed(2)}
                    </td>
                    <td style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>
                      ₹{Number(item.platform_fee).toFixed(2)}
                    </td>
                    <td style={{ padding: '0.75rem 1rem', textAlign: 'center' }}>
                      <span style={{
                        padding: '0.2rem 0.6rem',
                        borderRadius: 'var(--radius-sm)',
                        fontSize: '0.75rem',
                        fontWeight: '600',
                        backgroundColor: item.is_eligible ? 'var(--success-light)' : '#fee2e2',
                        color: item.is_eligible ? '#065f46' : '#991b1b',
                        border: `1px solid ${item.is_eligible ? 'var(--success-border)' : '#fca5a5'}`,
                      }}>
                        {item.is_eligible ? 'Eligible' : 'Ineligible'}
                      </span>
                    </td>
                    <td style={{ padding: '0.75rem 1rem', color: 'var(--text-muted)', fontSize: '0.8125rem' }}>
                      {new Date(item.end_time).toLocaleDateString()}
                    </td>
                    <td style={{ padding: '0.75rem 1rem', textAlign: 'center' }}>
                      <Button
                        variant={item.is_eligible ? 'primary' : 'outline'}
                        size="sm"
                        onClick={() => handleOpenInspect(item.booking_id)}
                      >
                        Inspect & Settle
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Settlement Inspection Modal */}
      {selectedBookingId && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          backgroundColor: 'rgba(15, 23, 42, 0.6)',
          backdropFilter: 'blur(4px)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          zIndex: 1000,
          padding: '1rem',
        }}>
          <div style={{
            backgroundColor: 'var(--bg-card)',
            borderRadius: 'var(--radius-lg)',
            width: '100%',
            maxWidth: '680px',
            maxHeight: '90vh',
            overflowY: 'auto',
            padding: '2rem',
            boxShadow: 'var(--shadow-lg)',
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem', borderBottom: '1px solid var(--border-color)', paddingBottom: '1rem' }}>
              <div>
                <h3 style={{ fontSize: '1.25rem', fontWeight: '700', color: 'var(--secondary)' }}>
                  Settlement Calculation Breakdown
                </h3>
                <span style={{ fontSize: '0.8125rem', color: 'var(--text-muted)', fontFamily: 'monospace' }}>
                  Booking ID: {selectedBookingId}
                </span>
              </div>
              <button
                type="button"
                onClick={handleCloseModal}
                style={{ background: 'none', border: 'none', fontSize: '1.5rem', cursor: 'pointer', color: 'var(--text-muted)' }}
              >
                ✕
              </button>
            </div>

            {previewError && (
              <ErrorAlert message={previewError} className="mb-4" />
            )}

            {postError && (
              <div style={{ padding: '1rem', backgroundColor: '#fee2e2', border: '1px solid #fca5a5', borderRadius: 'var(--radius-md)', color: '#991b1b', marginBottom: '1rem' }}>
                ⚠️ {postError}
              </div>
            )}

            {isLoadingPreview ? (
              <div style={{ padding: '3rem 0', textAlign: 'center' }}>
                <LoadingSpinner size="md" text="Calculating authoritative settlement breakdown..." />
              </div>
            ) : postResult ? (
              /* Success Screen */
              <div style={{ textAlign: 'center', padding: '1rem 0' }}>
                <div style={{ fontSize: '3rem', marginBottom: '0.5rem' }}>✅</div>
                <h4 style={{ fontSize: '1.25rem', fontWeight: '700', color: '#065f46', marginBottom: '0.5rem' }}>
                  Settlement Obligation Successfully Posted!
                </h4>
                <p style={{ color: 'var(--text-secondary)', marginBottom: '1.5rem', fontSize: '0.875rem' }}>
                  Double-entry journal transaction committed atomically to the General Ledger.
                </p>

                <div style={{ backgroundColor: 'var(--bg-alt)', borderRadius: 'var(--radius-md)', padding: '1.25rem', textAlign: 'left', marginBottom: '1.5rem', fontSize: '0.875rem' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '0.5rem' }}>
                    <span style={{ color: 'var(--text-muted)' }}>GL Reference ID:</span>
                    <strong style={{ fontFamily: 'monospace' }}>{postResult.reference_id}</strong>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '0.5rem' }}>
                    <span style={{ color: 'var(--text-muted)' }}>Transaction ID:</span>
                    <span style={{ fontFamily: 'monospace' }}>{postResult.financial_transaction_id}</span>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '0.5rem' }}>
                    <span style={{ color: 'var(--text-muted)' }}>LIABILITY_CUSTOMER_HOLD Released:</span>
                    <strong>₹{Number(postResult.customer_hold_debited).toFixed(2)}</strong>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '0.5rem' }}>
                    <span style={{ color: 'var(--text-muted)' }}>LIABILITY_OWNER_PAYABLE Credited:</span>
                    <strong>₹{Number(postResult.owner_payable_recorded).toFixed(2)}</strong>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '0.5rem' }}>
                    <span style={{ color: 'var(--text-muted)' }}>LIABILITY_DRIVER_PAYABLE Credited:</span>
                    <strong>₹{Number(postResult.driver_payable_recorded).toFixed(2)}</strong>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span style={{ color: 'var(--text-muted)' }}>REVENUE_PLATFORM_COMMISSION Credited:</span>
                    <strong>₹{Number(postResult.platform_revenue_recorded).toFixed(2)}</strong>
                  </div>
                </div>

                <Button variant="primary" onClick={handleCloseModal}>
                  Close & Return
                </Button>
              </div>
            ) : previewData ? (
              /* Breakdown Details */
              <div>
                {/* Policy alert */}
                <div style={{ padding: '0.75rem 1rem', backgroundColor: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: 'var(--radius-md)', color: '#1e40af', fontSize: '0.8125rem', marginBottom: '1.25rem' }}>
                  ℹ️ {previewData.policy_note}
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '1rem', marginBottom: '1.5rem', fontSize: '0.875rem' }}>
                  <div style={{ padding: '1rem', backgroundColor: 'var(--bg-alt)', borderRadius: 'var(--radius-md)' }}>
                    <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase' }}>Product & Status</span>
                    <strong>{previewData.booking_type}</strong>
                    <span style={{ display: 'block', color: 'var(--text-muted)', fontSize: '0.75rem', marginTop: '0.25rem' }}>
                      Status: {previewData.booking_status}
                    </span>
                  </div>

                  <div style={{ padding: '1rem', backgroundColor: 'var(--bg-alt)', borderRadius: 'var(--radius-md)' }}>
                    <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase' }}>Gross Customer Obligation</span>
                    <strong>₹{Number(previewData.customer_obligation_amount).toFixed(2)}</strong>
                    <span style={{ display: 'block', color: 'var(--text-muted)', fontSize: '0.75rem', marginTop: '0.25rem' }}>
                      Paid: ₹{Number(previewData.gross_amount_paid).toFixed(2)}
                    </span>
                  </div>
                </div>

                {/* Double Entry Distribution Preview */}
                <h4 style={{ fontSize: '0.95rem', fontWeight: '600', color: 'var(--secondary)', marginBottom: '0.75rem' }}>
                  General Ledger Entry Preview (Double-Entry Reclassification)
                </h4>

                <div style={{ border: '1px solid var(--border-color)', borderRadius: 'var(--radius-md)', overflow: 'hidden', marginBottom: '1.5rem', fontSize: '0.85rem' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', padding: '0.6rem 1rem', backgroundColor: 'var(--bg-alt)', fontWeight: '600', borderBottom: '1px solid var(--border-color)' }}>
                    <span>Account Line</span>
                    <span>Amount (INR)</span>
                  </div>

                  <div style={{ display: 'flex', justifyContent: 'space-between', padding: '0.6rem 1rem', borderBottom: '1px solid var(--border-color)' }}>
                    <span>Debit: LIABILITY_CUSTOMER_HOLD (Release held funds)</span>
                    <strong style={{ color: '#065f46' }}>₹{Number(previewData.customer_hold_released).toFixed(2)}</strong>
                  </div>

                  {Number(previewData.promotional_discount) > 0 && (
                    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '0.6rem 1rem', borderBottom: '1px solid var(--border-color)' }}>
                      <span>Debit: EXPENSE_PROMOTIONAL_SUBSIDY (Platform discount subsidy)</span>
                      <strong>₹{Number(previewData.promotional_discount).toFixed(2)}</strong>
                    </div>
                  )}

                  {Number(previewData.net_owner_payable) > 0 && (
                    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '0.6rem 1rem', borderBottom: '1px solid var(--border-color)' }}>
                      <span>Credit: LIABILITY_OWNER_PAYABLE (Owner rental tariff)</span>
                      <strong style={{ color: 'var(--primary)' }}>₹{Number(previewData.net_owner_payable).toFixed(2)}</strong>
                    </div>
                  )}

                  {Number(previewData.net_driver_payable) > 0 && (
                    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '0.6rem 1rem', borderBottom: '1px solid var(--border-color)' }}>
                      <span>Credit: LIABILITY_DRIVER_PAYABLE (Chauffeur fee)</span>
                      <strong>₹{Number(previewData.net_driver_payable).toFixed(2)}</strong>
                    </div>
                  )}

                  {Number(previewData.platform_commission_to_recognize) > 0 && (
                    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '0.6rem 1rem' }}>
                      <span>Credit: REVENUE_PLATFORM_COMMISSION (GoCars platform fee)</span>
                      <strong style={{ color: 'var(--secondary)' }}>₹{Number(previewData.platform_commission_to_recognize).toFixed(2)}</strong>
                    </div>
                  )}
                </div>

                {/* Direct Collection notes */}
                {Number(previewData.driver_cash_collected) > 0 && (
                  <div style={{ padding: '0.75rem 1rem', backgroundColor: '#fff7ed', border: '1px solid #fed7aa', borderRadius: 'var(--radius-md)', color: '#9a3412', fontSize: '0.8125rem', marginBottom: '1.5rem' }}>
                    💵 Chauffeur collected ₹{Number(previewData.driver_cash_collected).toFixed(2)} directly in cash. Platform commission of ₹{Number(previewData.direct_commission_accrued).toFixed(2)} was already debited to ASSET_AR_DRIVER.
                  </div>
                )}

                {/* Actions */}
                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
                  <Button variant="outline" onClick={handleCloseModal}>
                    Cancel
                  </Button>
                  <Button
                    variant="primary"
                    onClick={handleConfirmPost}
                    isLoading={isPosting}
                    disabled={!previewData.is_eligible || previewData.is_settled}
                  >
                    {previewData.is_settled ? 'Already Settled' : 'Post Settlement to Ledger'}
                  </Button>
                </div>
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
};

export default AdminSettlementsPage;
