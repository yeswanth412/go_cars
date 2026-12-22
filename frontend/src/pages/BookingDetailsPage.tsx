import React, { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { getBookingById, cancelBooking, requestBookingRefund, getBookingRefunds } from '../api/bookings';
import { getBookingPayments } from '../api/payments';
import { startTrip, completeTrip, submitTripHandoff, submitTripReturn } from '../api/trips';
import { getCustomerBookingTrip } from '../api/customer';
import type { BookingDetail, CustomerRefundResponse } from '../types/bookings';
import type { CustomerPaymentResponse } from '../types/payments';
import type { CustomerTripDetail } from '../types/customer';
import BookingStatusBadge from '../components/booking/BookingStatus';
import BookingSummary from '../components/booking/BookingSummary';
import BookingTimeline from '../components/booking/BookingTimeline';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import PaymentModal from '../components/booking/PaymentModal';

export const BookingDetailsPage: React.FC = () => {
  const { bookingId } = useParams<{ bookingId: string }>();
  const [booking, setBooking] = useState<BookingDetail | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Cancellation state
  const [showCancelModal, setShowCancelModal] = useState<boolean>(false);
  const [cancelReason, setCancelReason] = useState<string>('');
  const [cancelling, setCancelling] = useState<boolean>(false);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [cancelSuccessMsg, setCancelSuccessMsg] = useState<string | null>(null);
  const [refunding, setRefunding] = useState<boolean>(false);
  const [refundError, setRefundError] = useState<string | null>(null);
  const [refundSuccessMsg, setRefundSuccessMsg] = useState<string | null>(null);

  // Payment & Refund state
  const [showPaymentModal, setShowPaymentModal] = useState<boolean>(false);
  const [paymentSuccessMsg, setPaymentSuccessMsg] = useState<string | null>(null);
  const [payments, setPayments] = useState<CustomerPaymentResponse[]>([]);
  const [refunds, setRefunds] = useState<CustomerRefundResponse[]>([]);

  // Trip Lifecycle state
  const [showStartModal, setShowStartModal] = useState<boolean>(false);
  const [starting, setStarting] = useState<boolean>(false);
  const [startError, setStartError] = useState<string | null>(null);

  const [showCompleteModal, setShowCompleteModal] = useState<boolean>(false);
  const [completing, setCompleting] = useState<boolean>(false);
  const [completeError, setCompleteError] = useState<string | null>(null);

  const [tripSuccessMsg, setTripSuccessMsg] = useState<string | null>(null);
  const [tripDetail, setTripDetail] = useState<CustomerTripDetail | null>(null);

  // Self-drive pre-trip handoff & post-trip return inspection inputs
  const [startOdometer, setStartOdometer] = useState<number>(15000);
  const [startFuel, setStartFuel] = useState<number>(100);
  const [endOdometer, setEndOdometer] = useState<number>(15080);
  const [endFuel, setEndFuel] = useState<number>(90);
  const [returnCondition, setReturnCondition] = useState<string>('GOOD');

  const fetchBooking = async (silent = false) => {
    if (!bookingId) {
      setError('No booking ID specified.');
      setLoading(false);
      return;
    }

    if (!silent) {
      setLoading(true);
    }
    setError(null);
    try {
      const data = await getBookingById(bookingId);
      setBooking(data);
      try {
        const [payList, refList] = await Promise.all([
          getBookingPayments(bookingId).catch(() => []),
          getBookingRefunds(bookingId).catch(() => []),
        ]);
        setPayments(payList || []);
        setRefunds(refList || []);
      } catch {
        setPayments([]);
        setRefunds([]);
      }
      if (['IN_PROGRESS', 'COMPLETED', 'CONFIRMED'].includes(data.status)) {
        try {
          const trip = await getCustomerBookingTrip(bookingId);
          setTripDetail(trip);
        } catch {
          // Trip might not exist yet if not initiated
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load booking details.');
      setBooking(null);
    } finally {
      if (!silent) {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    fetchBooking();
  }, [bookingId]);

  const handleCancelSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!booking) return;

    setCancelling(true);
    setCancelError(null);
    try {
      const res = await cancelBooking(booking.id, cancelReason);
      setCancelSuccessMsg(res.message || 'Booking cancelled successfully.');
      setShowCancelModal(false);
      // Refresh authoritative state from backend
      await fetchBooking();
    } catch (err) {
      setCancelError(err instanceof Error ? err.message : 'Cancellation failed.');
    } finally {
      setCancelling(false);
    }
  };

  const handleProcessRefund = async () => {
    if (!booking) return;
    const eligibleRefundAmt = parseFloat(booking.refund_amount || '0');
    const refundedAmt = parseFloat(booking.amount_refunded || '0');
    const remaining = Math.max(0, eligibleRefundAmt - refundedAmt);
    if (remaining <= 0) return;

    setRefunding(true);
    setRefundError(null);
    setRefundSuccessMsg(null);
    try {
      const amountStr = remaining.toFixed(2);
      const res = await requestBookingRefund(
        booking.id,
        amountStr,
        booking.cancellation_reason || 'Customer cancellation refund',
        `refund-${booking.id}-${amountStr}`
      );
      setRefundSuccessMsg(`Demo refund of ₹${parseFloat(res.amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })} processed (${res.status}).`);
      await fetchBooking();
    } catch (err) {
      setRefundError(err instanceof Error ? err.message : 'Refund processing failed.');
    } finally {
      setRefunding(false);
    }
  };

  const handleStartTripSubmit = async () => {
    if (!booking) return;

    setStarting(true);
    setStartError(null);
    try {
      if (booking.car_id && !tripDetail?.handoff) {
        await submitTripHandoff(booking.id, {
          start_odometer: Number(startOdometer),
          start_fuel_percentage: Number(startFuel),
          customer_acknowledged: true,
        });
      }
      await startTrip(booking.id);
      setTripSuccessMsg('Vehicle handoff verified & Trip Started');
      setShowStartModal(false);
      // Authoritatively refresh booking state from backend
      await fetchBooking();
    } catch (err) {
      setStartError(err instanceof Error ? err.message : 'Failed to start trip.');
    } finally {
      setStarting(false);
    }
  };

  const handleCompleteTripSubmit = async () => {
    if (!booking) return;

    setCompleting(true);
    setCompleteError(null);
    try {
      if (booking.car_id && !tripDetail?.trip_return) {
        await submitTripReturn(booking.id, {
          end_odometer: Number(endOdometer),
          end_fuel_percentage: Number(endFuel),
          return_condition: returnCondition,
          customer_acknowledged: true,
        });
      }
      await completeTrip(booking.id);
      setTripSuccessMsg('Vehicle return recorded & Trip Completed Successfully');
      setShowCompleteModal(false);
      // Authoritatively refresh booking state from backend
      await fetchBooking();
    } catch (err) {
      setCompleteError(err instanceof Error ? err.message : 'Failed to complete trip.');
    } finally {
      setCompleting(false);
    }
  };

  const formatDate = (dateStr: string) => {
    try {
      const d = new Date(dateStr);
      return d.toLocaleDateString('en-IN', {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      });
    } catch {
      return dateStr;
    }
  };

  const isCancellable =
    booking && ['PENDING', 'AWAITING_PAYMENT', 'CONFIRMED'].includes(booking.status);

  if (loading) {
    return (
      <div className="booking-detail-page-container">
        <div className="booking-detail-loading">
          <LoadingSpinner size="lg" text="Retrieving booking records..." />
        </div>
      </div>
    );
  }

  if (error || !booking) {
    return (
      <div className="booking-detail-page-container">
        <div className="booking-detail-error-card">
          <div className="error-icon">⚠️</div>
          <h2>Booking Not Found</h2>
          <p className="error-text">
            {error || 'The requested reservation could not be found or you do not have permission to view it.'}
          </p>
          <Link to="/bookings" className="btn btn-primary btn-md">
            ← Return to My Bookings
          </Link>
        </div>
      </div>
    );
  }

  const numDue = parseFloat(booking.amount_due || '0');

  return (
    <div className="booking-detail-page-container">
      {/* Breadcrumb Navigation */}
      <div className="booking-detail-nav">
        <Link to="/bookings" className="back-link">
          ← Back to My Bookings
        </Link>
        <span className="booking-breadcrumb">
          / #{booking.id.substring(0, 8)} / {booking.car ? `${booking.car.make} ${booking.car.model}` : 'Driver Only Service'}
        </span>
      </div>

      {cancelSuccessMsg && (
        <div className="alert alert-success mb-6">
          <span>✓ {cancelSuccessMsg}</span>
        </div>
      )}

      {paymentSuccessMsg && (
        <div className="alert alert-success mb-6" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <span>🎉 {paymentSuccessMsg}</span>
        </div>
      )}

      {tripSuccessMsg && (
        <div className="alert alert-success mb-6" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <span>🚀 {tripSuccessMsg}</span>
        </div>
      )}

      {/* Main Grid */}
      <div className="booking-detail-layout">
        {/* Left Column: Trip & Vehicle Info & Timeline */}
        <div className="booking-detail-main">
          {/* Header Card */}
          <div className="booking-info-header-card">
            <div className="header-top-row">
              <span className="booking-type-badge">
                {booking.booking_type === 'SELF_DRIVE'
                  ? '🚗 Self-Drive Rental'
                  : booking.booking_type === 'DRIVER_ONLY'
                  ? '👔 Driver Only Service'
                  : '👔 Chauffeur Rental'}
              </span>
              <BookingStatusBadge status={booking.status} paymentStage={booking.payment_stage} />
            </div>

            <h1 className="booking-main-title">
              {booking.car ? `${booking.car.make} ${booking.car.model}` : 'Personal Vehicle (Driver Service)'}
            </h1>

            <div className="booking-meta-ids">
              <span><strong>Booking ID:</strong> {booking.id}</span>
              <span><strong>Booked On:</strong> {formatDate(booking.created_at)}</span>
            </div>
          </div>

          {/* Schedule & Routing Details */}
          <div className="booking-section-card">
            <h2 className="section-title">Schedule & Routing</h2>
            <div className="route-grid">
              <div className="route-item">
                <span className="route-label">Pickup Schedule</span>
                <span className="route-val">{formatDate(booking.start_time)}</span>
                <div className="location-tag">
                  <span className="loc-bullet green">●</span> {booking.pickup_location}
                </div>
              </div>

              <div className="route-item">
                <span className="route-label">Drop-off Schedule</span>
                <span className="route-val">{formatDate(booking.end_time)}</span>
                <div className="location-tag">
                  <span className="loc-bullet red">●</span> {booking.dropoff_location}
                </div>
              </div>
            </div>
          </div>

          {/* Vehicle / Service Information */}
          {booking.car ? (
            <div className="booking-section-card">
              <h2 className="section-title">Vehicle Information</h2>
              <div className="specs-table-grid">
                <div className="spec-item">
                  <span className="spec-name">Brand & Model</span>
                  <span className="spec-val">{booking.car.make} {booking.car.model}</span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Model Year</span>
                  <span className="spec-val">{booking.car.year}</span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Operating City</span>
                  <span className="spec-val">{booking.car.location_city}</span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Transmission</span>
                  <span className="spec-val">{booking.car.transmission}</span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Fuel System</span>
                  <span className="spec-val">{booking.car.fuel_type}</span>
                </div>
                {booking.car.color && (
                  <div className="spec-item">
                    <span className="spec-name">Exterior Color</span>
                    <span className="spec-val">{booking.car.color}</span>
                  </div>
                )}
                {booking.booking_type === 'WITH_DRIVER' && (
                  <div className="spec-item">
                    <span className="spec-name">Chauffeur Assignment</span>
                    <span className="spec-val">
                      {booking.driver_id
                        ? `Assigned (Verified Driver #${booking.driver_id})`
                        : 'Pending Chauffeur Dispatch'}
                    </span>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="booking-section-card">
              <h2 className="section-title">Service Details</h2>
              <div className="specs-table-grid">
                <div className="spec-item">
                  <span className="spec-name">Service Category</span>
                  <span className="spec-val">Driver Only (Chauffeur Service)</span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Vehicle Provision</span>
                  <span className="spec-val">Customer-Supplied Personal Vehicle</span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Driver Partner</span>
                  <span className="spec-val">
                    {booking.driver_id
                      ? `Assigned (Verified Driver #${booking.driver_id})`
                      : 'Unassigned (Dispatch Pending)'}
                  </span>
                </div>
              </div>
            </div>
          )}

          {/* Timeline of Booking & Trip Lifecycle */}
          <BookingTimeline booking={booking} />

          {/* Frozen Commercial Price Snapshot */}
          <div className="booking-section-card" style={{ marginTop: '1.25rem' }}>
            <h2 className="section-title">Commercial Price Breakdown (Frozen Snapshot)</h2>
            <div className="specs-table-grid">
              <div className="spec-item">
                <span className="spec-name">Base Vehicle Rental</span>
                <span className="spec-val">
                  ₹{parseFloat(booking.base_rental_amount || '0').toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </span>
              </div>
              <div className="spec-item">
                <span className="spec-name">Chauffeur Charge</span>
                <span className="spec-val">
                  ₹{parseFloat(booking.driver_charge || '0').toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </span>
              </div>
              <div className="spec-item">
                <span className="spec-name">Platform Fee &amp; GST</span>
                <span className="spec-val">
                  ₹{parseFloat(booking.platform_fee || '0').toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                  {booking.pricing_snapshot?.tax_amount && parseFloat(booking.pricing_snapshot.tax_amount) > 0
                    ? ` (incl. ₹${parseFloat(booking.pricing_snapshot.tax_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })} GST)`
                    : ''}
                </span>
              </div>
              <div className="spec-item">
                <span className="spec-name">Security Deposit</span>
                <span className="spec-val">
                  ₹{parseFloat(booking.security_deposit_amount || '0').toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </span>
              </div>
              {booking.pricing_snapshot?.vehicle_category && (
                <div className="spec-item">
                  <span className="spec-name">Rate Category &amp; Mileage</span>
                  <span className="spec-val">
                    {booking.pricing_snapshot.vehicle_category} • {booking.pricing_snapshot.included_km || 0} km incl.
                  </span>
                </div>
              )}
              {booking.pricing_snapshot?.selected_add_ons && booking.pricing_snapshot.selected_add_ons.length > 0 && (
                <div className="spec-item">
                  <span className="spec-name">Selected Add-Ons</span>
                  <span className="spec-val">
                    {booking.pricing_snapshot.selected_add_ons.map((a) => a.label).join(', ')}
                  </span>
                </div>
              )}
            </div>
          </div>

          {/* Demo Payment Attempts & Transaction Receipts */}
          <div className="booking-section-card" style={{ marginTop: '1.25rem' }}>
            <h2 className="section-title">Payment Transactions &amp; Receipts</h2>
            {payments.length === 0 ? (
              <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: '0.88rem' }}>
                No payment transactions initiated yet for this reservation.
              </p>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                {payments.map((p) => (
                  <div
                    key={p.id}
                    style={{
                      padding: '0.85rem 1rem',
                      border: '1px solid var(--border-color)',
                      borderRadius: 'var(--radius-sm)',
                      backgroundColor: '#f8fafc',
                      fontSize: '0.84rem',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '0.35rem',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                      <strong>
                        Payment #{p.id.slice(0, 8).toUpperCase()} ({p.payment_stage})
                      </strong>
                      <span
                        className={`pill-badge ${
                          p.status === 'SUCCESSFUL'
                            ? 'pill-available'
                            : p.status === 'FAILED'
                            ? 'pill-unavailable'
                            : 'pill-year'
                        }`}
                      >
                        {p.status}
                      </span>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem', color: 'var(--text-secondary)' }}>
                      <span>
                        Amount: <strong>₹{parseFloat(p.amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</strong>
                      </span>
                      <span>
                        Method: <strong>{p.payment_method || p.payment_gateway}</strong>
                      </span>
                      <span>{formatDate(p.updated_at || p.created_at)}</span>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem', fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                      <span>Gateway Ref: {p.gateway_payment_id || p.gateway_order_id || 'Pending'}</span>
                      <span>
                        Refund Status:{' '}
                        {parseFloat(booking.amount_refunded || '0') > 0
                          ? `₹${parseFloat(booking.amount_refunded).toLocaleString('en-IN', { minimumFractionDigits: 2 })} Refunded`
                          : 'None'}
                      </span>
                    </div>
                    {p.failure_reason && (
                      <div style={{ fontSize: '0.78rem', color: '#dc2626', fontWeight: 600 }}>
                        Note: {p.failure_reason}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}

            {refunds.length > 0 && (
              <div style={{ marginTop: '1.25rem', borderTop: '1px solid var(--border-color)', paddingTop: '1rem' }}>
                <h3 style={{ fontSize: '0.95rem', fontWeight: 700, margin: '0 0 0.65rem', color: 'var(--text-main)' }}>
                  Refund Records ({refunds.length})
                </h3>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem' }}>
                  {refunds.map((rf) => (
                    <div
                      key={rf.id}
                      style={{
                        padding: '0.75rem 1rem',
                        border: '1px solid #bae6fd',
                        borderRadius: 'var(--radius-sm)',
                        backgroundColor: '#f0f9ff',
                        fontSize: '0.84rem',
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        flexWrap: 'wrap',
                        gap: '0.5rem',
                      }}
                    >
                      <div>
                        <strong>Refund #{rf.id.slice(0, 8).toUpperCase()}</strong>
                        <div style={{ fontSize: '0.78rem', color: 'var(--text-secondary)' }}>
                          {rf.reason} · {formatDate(rf.created_at)}
                        </div>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                        <strong style={{ color: '#0369a1' }}>
                          ₹{parseFloat(rf.amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                        </strong>
                        <span className="pill-badge pill-available">{rf.status}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Trip Telemetry and Inspection Progress */}
          {tripDetail && (tripDetail.handoff || tripDetail.latest_telemetry || tripDetail.trip_return) && (
            <div className="booking-section-card" style={{ marginTop: '1.25rem' }}>
              <h2 className="section-title">Trip Inspection & Live Telemetry</h2>

              {tripDetail.handoff && (
                <div style={{ marginBottom: '1.25rem', padding: '1rem', backgroundColor: 'var(--bg-secondary)', borderRadius: 'var(--radius-sm)' }}>
                  <h3 style={{ fontSize: '0.95rem', fontWeight: 700, margin: '0 0 0.5rem', color: 'var(--text-main)' }}>
                    ✓ Pre-Trip Handoff Verified
                  </h3>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: '0.75rem', fontSize: '0.85rem' }}>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Start Odometer:</span>{' '}
                      <strong>{tripDetail.handoff.start_odometer} km</strong>
                    </div>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Start Fuel:</span>{' '}
                      <strong>{tripDetail.handoff.start_fuel_percentage}%</strong>
                    </div>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Customer Acknowledged:</span>{' '}
                      <strong>{tripDetail.handoff.customer_acknowledged ? 'Yes' : 'Pending'}</strong>
                    </div>
                  </div>
                  {tripDetail.handoff.existing_damage && (
                    <div style={{ marginTop: '0.5rem', fontSize: '0.8rem', color: '#b45309' }}>
                      Pre-existing condition notes: {tripDetail.handoff.existing_damage}
                    </div>
                  )}
                </div>
              )}

              {tripDetail.latest_telemetry && (
                <div style={{ marginBottom: '1.25rem', padding: '1rem', backgroundColor: 'rgba(2, 132, 199, 0.05)', border: '1px solid rgba(2, 132, 199, 0.2)', borderRadius: 'var(--radius-sm)' }}>
                  <h3 style={{ fontSize: '0.95rem', fontWeight: 700, margin: '0 0 0.5rem', color: '#0369a1' }}>
                    📡 Latest GPS & Odometer Ping
                  </h3>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: '0.75rem', fontSize: '0.85rem' }}>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Current Odometer:</span>{' '}
                      <strong>{tripDetail.latest_telemetry.current_odometer ? `${tripDetail.latest_telemetry.current_odometer} km` : 'N/A'}</strong>
                    </div>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Event:</span>{' '}
                      <strong>{tripDetail.latest_telemetry.event_type}</strong>
                    </div>
                    {tripDetail.latest_telemetry.latitude && (
                      <div>
                        <span style={{ color: 'var(--text-muted)' }}>Coordinates:</span>{' '}
                        <strong>{Number(tripDetail.latest_telemetry.latitude).toFixed(4)}, {Number(tripDetail.latest_telemetry.longitude).toFixed(4)}</strong>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {tripDetail.trip_return && (
                <div style={{ padding: '1rem', backgroundColor: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: 'var(--radius-sm)' }}>
                  <h3 style={{ fontSize: '0.95rem', fontWeight: 700, margin: '0 0 0.5rem', color: '#166534' }}>
                    🏁 Return Inspection & Settlement Check
                  </h3>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: '0.75rem', fontSize: '0.85rem' }}>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>End Odometer:</span>{' '}
                      <strong>{tripDetail.trip_return.end_odometer} km</strong>
                    </div>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>End Fuel:</span>{' '}
                      <strong>{tripDetail.trip_return.end_fuel_percentage}%</strong>
                    </div>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Condition:</span>{' '}
                      <strong>{tripDetail.trip_return.return_condition}</strong>
                    </div>
                    {tripDetail.trip_return.damage_review_status && tripDetail.trip_return.damage_review_status !== 'NONE' && (
                      <div>
                        <span style={{ color: 'var(--text-muted)' }}>Damage Review:</span>{' '}
                        <strong>{tripDetail.trip_return.damage_review_status}</strong>
                      </div>
                    )}
                    {Number(tripDetail.trip_return.excess_mileage_charge || 0) > 0 && (
                      <div>
                        <span style={{ color: 'var(--text-muted)' }}>Excess Mileage Charge:</span>{' '}
                        <strong>₹{Number(tripDetail.trip_return.excess_mileage_charge).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</strong>
                      </div>
                    )}
                    {Number(tripDetail.trip_return.late_return_charge || 0) > 0 && (
                      <div>
                        <span style={{ color: 'var(--text-muted)' }}>Late Return Charge:</span>{' '}
                        <strong>₹{Number(tripDetail.trip_return.late_return_charge).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</strong>
                      </div>
                    )}
                    {Number(tripDetail.trip_return.new_damage_charge || 0) > 0 && (
                      <div>
                        <span style={{ color: 'var(--text-muted)' }}>Approved Damage Charge:</span>{' '}
                        <strong>₹{Number(tripDetail.trip_return.new_damage_charge).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</strong>
                      </div>
                    )}
                  </div>
                  {tripDetail.trip_return.damage_review_status === 'PENDING_REVIEW' && (
                    <div style={{ marginTop: '0.6rem', fontSize: '0.82rem', color: '#9a3412', fontWeight: 600 }}>
                      Damage report (claimed ₹{Number(tripDetail.trip_return.claimed_damage_charge || 0).toLocaleString('en-IN', { minimumFractionDigits: 2 })}) is awaiting administrator review before final settlement and deposit release.
                    </div>
                  )}
                  {booking.deposit_status && booking.deposit_status !== 'NONE' && (
                    <div style={{ marginTop: '0.6rem', fontSize: '0.82rem', color: '#1e40af' }}>
                      Security Deposit Status: <strong>{booking.deposit_status}</strong>
                      {' · '}Held: ₹{parseFloat(booking.security_deposit_held_amount || '0').toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                      {' · '}Captured: ₹{parseFloat(booking.security_deposit_captured_amount || '0').toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                      {' · '}Released: ₹{parseFloat(booking.security_deposit_released_amount || '0').toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Cancellation Status Banner (if cancelled) */}
          {booking.status === 'CANCELLED' && (() => {
            const feeAmt = parseFloat(booking.cancellation_fee || '0');
            const eligibleRefundAmt = parseFloat(booking.refund_amount || '0');
            const refundedAmt = parseFloat(booking.amount_refunded || '0');
            const paidAmt = parseFloat(booking.amount_paid || '0');
            const remainingRefundable = Math.max(0, eligibleRefundAmt - refundedAmt);

            return (
              <div className="cancelled-status-banner" style={{ marginTop: '1.25rem' }}>
                <div className="banner-icon">🛑</div>
                <div className="banner-text">
                  <h3>This reservation is Cancelled</h3>
                  {booking.cancelled_at && (
                    <p>Cancelled on: {formatDate(booking.cancelled_at)}</p>
                  )}
                  {booking.cancellation_reason && (
                    <p className="reason-text">Reason: "{booking.cancellation_reason}"</p>
                  )}
                  {(paidAmt > 0 || feeAmt > 0 || eligibleRefundAmt > 0) && (
                    <p style={{ marginTop: '0.35rem', fontSize: '0.9rem', color: 'var(--text-secondary)' }}>
                      Cancellation Fee:{' '}
                      <strong>₹{feeAmt.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</strong>
                      {' · '}
                      Eligible Refund:{' '}
                      <strong>₹{eligibleRefundAmt.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</strong>
                    </p>
                  )}
                  <p style={{ marginTop: '0.5rem', fontWeight: 600, color: '#0369a1' }}>
                    Refund Status:{' '}
                    {refundedAmt > 0 && remainingRefundable <= 0.009
                      ? `₹${refundedAmt.toLocaleString('en-IN', { minimumFractionDigits: 2 })} Refunded (Processed via Mock Gateway)`
                      : remainingRefundable > 0.009
                      ? `₹${remainingRefundable.toLocaleString('en-IN', { minimumFractionDigits: 2 })} Eligible for Demo Refund`
                      : paidAmt > 0
                      ? 'No refundable balance under cancellation policy'
                      : 'No payment captured — zero refund required'}
                  </p>
                  {refundError && (
                    <div style={{ marginTop: '0.5rem' }}>
                      <ErrorAlert message={refundError} onClose={() => setRefundError(null)} />
                    </div>
                  )}
                  {refundSuccessMsg && (
                    <div
                      role="status"
                      style={{
                        marginTop: '0.5rem',
                        padding: '0.5rem 0.75rem',
                        background: '#ecfdf5',
                        border: '1px solid #a7f3d0',
                        borderRadius: '6px',
                        color: '#065f46',
                        fontSize: '0.88rem',
                      }}
                    >
                      {refundSuccessMsg}
                    </div>
                  )}
                  {remainingRefundable > 0.009 && (
                    <div style={{ marginTop: '0.75rem' }}>
                      <Button
                        type="button"
                        variant="primary"
                        size="sm"
                        onClick={handleProcessRefund}
                        disabled={refunding}
                      >
                        {refunding ? 'Processing Demo Refund...' : 'Process Demo Refund'}
                      </Button>
                    </div>
                  )}
                </div>
              </div>
            );
          })()}
        </div>

        {/* Right Sidebar: Financial Summary & Actions */}
        <div className="booking-detail-sidebar">
          <BookingSummary
            customerObligation={booking.customer_obligation_amount}
            amountPaid={booking.amount_paid}
            amountDue={booking.amount_due}
            securityDeposit={booking.security_deposit_amount}
            amountRefunded={booking.amount_refunded}
            netPaid={booking.net_paid}
          />

          {/* Trip Operations & Action Card */}
          <div className="booking-actions-card" style={{ marginTop: '1.25rem' }}>
            <h3 className="actions-title">Trip & Booking Actions</h3>

            {/* 11. PAYMENT GUARD: If amount_due > 0, show Payment Required and DO NOT show Start Trip */}
            {numDue > 0 && booking.status !== 'CANCELLED' && (
              <div
                style={{
                  backgroundColor: '#fff1f2',
                  border: '1.5px solid #fecdd3',
                  borderRadius: '10px',
                  padding: '1rem',
                  marginBottom: '1rem',
                }}
              >
                <div style={{ fontWeight: 800, color: '#be123c', fontSize: '0.95rem', marginBottom: '0.25rem' }}>
                  Payment Required
                </div>
                <div style={{ fontSize: '0.85rem', color: '#881337', marginBottom: '0.75rem' }}>
                  ₹{numDue.toLocaleString('en-IN', { minimumFractionDigits: 2 })} remains due.
                </div>
                <Button
                  variant="primary"
                  size="md"
                  onClick={() => setShowPaymentModal(true)}
                  style={{ width: '100%', fontWeight: 700 }}
                >
                  💳 Complete Payment
                </Button>
              </div>
            )}

            {/* 8 & 9. START TRIP ACTION: CONFIRMED + SELF_DRIVE + amount_due == 0 */}
            {booking.status === 'CONFIRMED' && numDue <= 0 && booking.booking_type === 'SELF_DRIVE' && (
              <div
                style={{
                  backgroundColor: '#f0fdf4',
                  border: '1.5px solid #bbf7d0',
                  borderRadius: '10px',
                  padding: '1rem',
                  marginBottom: '1rem',
                }}
              >
                <div style={{ fontWeight: 800, color: '#166534', fontSize: '1rem', marginBottom: '0.25rem' }}>
                  Booking Confirmed
                </div>
                <p style={{ fontSize: '0.85rem', color: '#15803d', margin: '0 0 0.85rem 0' }}>
                  Payment verified. You are ready to start your journey.
                </p>
                <Button
                  variant="primary"
                  size="md"
                  onClick={() => setShowStartModal(true)}
                  style={{
                    width: '100%',
                    backgroundColor: '#16a34a',
                    fontWeight: 800,
                    fontSize: '0.95rem',
                    padding: '0.75rem',
                  }}
                >
                  🚀 Start Trip
                </Button>
              </div>
            )}

            {/* WITH_DRIVER NOTICE when CONFIRMED + fully paid */}
            {booking.status === 'CONFIRMED' && numDue <= 0 && booking.booking_type === 'WITH_DRIVER' && (
              <div
                style={{
                  backgroundColor: '#eff6ff',
                  border: '1.5px solid #bfdbfe',
                  borderRadius: '10px',
                  padding: '1rem',
                  marginBottom: '1rem',
                }}
              >
                <div style={{ fontWeight: 800, color: '#1e40af', fontSize: '0.95rem', marginBottom: '0.25rem' }}>
                  Booking Confirmed (Chauffeur Service)
                </div>
                <p style={{ fontSize: '0.8rem', color: '#1d4ed8', margin: 0 }}>
                  Your assigned chauffeur will arrive at the designated pickup location and initiate your trip.
                </p>
              </div>
            )}

            {/* DRIVER_ONLY NOTICE when CONFIRMED + fully paid */}
            {booking.status === 'CONFIRMED' && numDue <= 0 && booking.booking_type === 'DRIVER_ONLY' && (
              <div
                style={{
                  backgroundColor: '#eff6ff',
                  border: '1.5px solid #bfdbfe',
                  borderRadius: '10px',
                  padding: '1rem',
                  marginBottom: '1rem',
                }}
              >
                <div style={{ fontWeight: 800, color: '#1e40af', fontSize: '0.95rem', marginBottom: '0.25rem' }}>
                  Booking Confirmed (Driver Only Service)
                </div>
                <p style={{ fontSize: '0.8rem', color: '#1d4ed8', margin: 0 }}>
                  Your driver booking is confirmed. Your assigned chauffeur will arrive at your designated location and initiate the trip.
                </p>
              </div>
            )}

            {/* 8 & 10. COMPLETE TRIP ACTION: IN_PROGRESS */}
            {booking.status === 'IN_PROGRESS' && (
              <div
                style={{
                  backgroundColor: '#f0f9ff',
                  border: '1.5px solid #bae6fd',
                  borderRadius: '10px',
                  padding: '1rem',
                  marginBottom: '1rem',
                }}
              >
                <div style={{ fontWeight: 800, color: '#0369a1', fontSize: '1rem', marginBottom: '0.25rem' }}>
                  Trip In Progress
                </div>
                {booking.booking_type === 'SELF_DRIVE' ? (
                  <>
                    <p style={{ fontSize: '0.85rem', color: '#0284c7', margin: '0 0 0.85rem 0' }}>
                      Your self-drive trip is actively running. Once you have reached the drop-off location, submit your return inspection and complete the trip.
                    </p>
                    <Button
                      variant="primary"
                      size="md"
                      onClick={() => setShowCompleteModal(true)}
                      style={{
                        width: '100%',
                        backgroundColor: '#0284c7',
                        fontWeight: 800,
                        fontSize: '0.95rem',
                        padding: '0.75rem',
                      }}
                    >
                      🏁 Complete Trip
                    </Button>
                  </>
                ) : (
                  <>
                    <p style={{ fontSize: '0.85rem', color: '#0284c7', margin: '0 0 0.85rem 0' }}>
                      Your assigned chauffeur is actively operating this trip. Live telemetry updates appear automatically in the inspection panel.
                    </p>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => fetchBooking(false)}
                      style={{ width: '100%' }}
                    >
                      Refresh Live Trip Progress
                    </Button>
                  </>
                )}
              </div>
            )}

            {/* COMPLETED STATUS */}
            {booking.status === 'COMPLETED' && (
              <div
                style={{
                  backgroundColor: '#f8fafc',
                  border: '1.5px solid #cbd5e1',
                  borderRadius: '10px',
                  padding: '1rem',
                  marginBottom: '1rem',
                }}
              >
                <div style={{ fontWeight: 800, color: '#334155', fontSize: '1rem', marginBottom: '0.25rem' }}>
                  Trip Completed
                </div>
                <p style={{ fontSize: '0.85rem', color: '#64748b', margin: 0 }}>
                  This booking has concluded. Thank you for choosing GoCars!
                </p>
              </div>
            )}

            {/* Cancel Action if applicable */}
            {isCancellable && (
              <div className="action-row" style={{ marginTop: '0.5rem' }}>
                <Button
                  variant="outline"
                  size="md"
                  className="btn-danger w-full"
                  onClick={() => setShowCancelModal(true)}
                  style={{ width: '100%' }}
                >
                  Cancel Reservation
                </Button>
                <p className="action-hint" style={{ marginTop: '0.4rem', fontSize: '0.75rem' }}>
                  Pre-trip technical cancellation is available prior to trip start.
                </p>
              </div>
            )}

            {!isCancellable && booking.status !== 'CANCELLED' && (
              <div className="action-locked-note" style={{ fontSize: '0.75rem', color: '#64748b', marginTop: '0.5rem' }}>
                ℹ️ Status is {booking.status}. Mid-trip cancellation is not supported.
              </div>
            )}

            <div className="sidebar-links" style={{ marginTop: '1rem', borderTop: '1px solid #f1f5f9', paddingTop: '0.75rem', display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
              <Link to="/cars" className="sidebar-link">
                Browse More Vehicles →
              </Link>
              <Link to="/customer/support" className="sidebar-link" style={{ color: 'var(--text-muted)' }}>
                Need Help? Open Support Ticket →
              </Link>
            </div>
          </div>
        </div>
      </div>

      {/* Start Trip Confirmation Modal */}
      {showStartModal && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="modal-header">
              <h3>Start your trip?</h3>
              <button
                className="modal-close-btn"
                onClick={() => setShowStartModal(false)}
                disabled={starting}
              >
                ✕
              </button>
            </div>

            {startError && (
              <ErrorAlert message={startError} onClose={() => setStartError(null)} />
            )}

            <p className="modal-confirm-text">
              You are about to begin this booking.
            </p>

            <div
              style={{
                backgroundColor: '#f8fafc',
                border: '1px solid #e2e8f0',
                borderRadius: '10px',
                padding: '1rem',
                marginBottom: '1.25rem',
                fontSize: '0.85rem',
              }}
            >
              <div style={{ marginBottom: '0.75rem' }}>
                <div style={{ fontSize: '0.75rem', color: '#64748b', fontWeight: 700, textTransform: 'uppercase' }}>
                  Service / Vehicle
                </div>
                <div style={{ fontWeight: 800, color: '#0f172a', fontSize: '0.95rem' }}>
                  {booking.car ? `${booking.car.make} ${booking.car.model}` : 'Personal Vehicle (Driver Service)'}
                </div>
              </div>

              <div style={{ marginBottom: '0.75rem' }}>
                <div style={{ fontSize: '0.75rem', color: '#64748b', fontWeight: 700, textTransform: 'uppercase' }}>
                  Trip
                </div>
                <div style={{ fontWeight: 600, color: '#334155' }}>
                  {formatDate(booking.start_time)} → {formatDate(booking.end_time)}
                </div>
              </div>

              <div>
                <div style={{ fontSize: '0.75rem', color: '#64748b', fontWeight: 700, textTransform: 'uppercase' }}>
                  Amount Due
                </div>
                <div style={{ fontWeight: 800, color: '#16a34a', fontSize: '1rem' }}>
                  ₹0
                </div>
              </div>
            </div>

            {booking.car_id && !tripDetail?.handoff && (
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '1.25rem' }}>
                <div className="form-group">
                  <label htmlFor="sd-start-odo" className="form-label">Start Odometer (km)</label>
                  <input
                    id="sd-start-odo"
                    type="number"
                    className="form-input"
                    value={startOdometer}
                    onChange={(e) => setStartOdometer(Number(e.target.value))}
                    min={0}
                  />
                </div>
                <div className="form-group">
                  <label htmlFor="sd-start-fuel" className="form-label">Start Fuel (%)</label>
                  <input
                    id="sd-start-fuel"
                    type="number"
                    className="form-input"
                    value={startFuel}
                    onChange={(e) => setStartFuel(Number(e.target.value))}
                    min={0}
                    max={100}
                  />
                </div>
              </div>
            )}

            <div className="modal-actions">
              <Button
                type="button"
                variant="outline"
                size="md"
                onClick={() => setShowStartModal(false)}
                disabled={starting}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="primary"
                size="md"
                onClick={handleStartTripSubmit}
                disabled={starting}
                style={{ backgroundColor: '#16a34a' }}
              >
                {starting ? <LoadingSpinner size="sm" text="Starting Trip..." /> : 'Start Trip'}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Complete Trip Confirmation Modal */}
      {showCompleteModal && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="modal-header">
              <h3>Complete your trip?</h3>
              <button
                className="modal-close-btn"
                onClick={() => setShowCompleteModal(false)}
                disabled={completing}
              >
                ✕
              </button>
            </div>

            {completeError && (
              <ErrorAlert message={completeError} onClose={() => setCompleteError(null)} />
            )}

            <p className="modal-confirm-text">
              Once completed, this booking cannot be restarted.
            </p>

            {booking.car_id && !tripDetail?.trip_return && (
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '0.75rem', marginBottom: '1.25rem' }}>
                <div className="form-group">
                  <label htmlFor="sd-end-odo" className="form-label">End Odometer (km)</label>
                  <input
                    id="sd-end-odo"
                    type="number"
                    className="form-input"
                    value={endOdometer}
                    onChange={(e) => setEndOdometer(Number(e.target.value))}
                    min={startOdometer}
                  />
                </div>
                <div className="form-group">
                  <label htmlFor="sd-end-fuel" className="form-label">End Fuel (%)</label>
                  <input
                    id="sd-end-fuel"
                    type="number"
                    className="form-input"
                    value={endFuel}
                    onChange={(e) => setEndFuel(Number(e.target.value))}
                    min={0}
                    max={100}
                  />
                </div>
                <div className="form-group">
                  <label htmlFor="sd-ret-cond" className="form-label">Condition</label>
                  <select
                    id="sd-ret-cond"
                    className="form-input"
                    value={returnCondition}
                    onChange={(e) => setReturnCondition(e.target.value)}
                  >
                    <option value="GOOD">Good</option>
                    <option value="DIRTY">Dirty</option>
                    <option value="DAMAGED">Damaged</option>
                  </select>
                </div>
              </div>
            )}

            <div className="modal-actions">
              <Button
                type="button"
                variant="outline"
                size="md"
                onClick={() => setShowCompleteModal(false)}
                disabled={completing}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="primary"
                size="md"
                onClick={handleCompleteTripSubmit}
                disabled={completing}
                style={{ backgroundColor: '#0284c7' }}
              >
                {completing ? <LoadingSpinner size="sm" text="Completing Trip..." /> : 'Complete Trip'}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Cancel Confirmation Modal */}
      {showCancelModal && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="modal-header">
              <h3>Confirm Reservation Cancellation</h3>
              <button
                className="modal-close-btn"
                onClick={() => setShowCancelModal(false)}
                disabled={cancelling}
              >
                ✕
              </button>
            </div>

            {cancelError && (
              <ErrorAlert message={cancelError} onClose={() => setCancelError(null)} />
            )}

            <form onSubmit={handleCancelSubmit} className="cancel-form">
              <p className="modal-confirm-text">
                Are you sure you want to cancel your reservation for{' '}
                <strong>{booking.car ? `${booking.car.make} ${booking.car.model}` : 'Driver Only Service'}</strong>?
              </p>

              <div className="form-group mb-4">
                <label htmlFor="cancel-reason" className="form-label">
                  Reason for Cancellation (Optional)
                </label>
                <textarea
                  id="cancel-reason"
                  className="form-textarea"
                  rows={3}
                  placeholder="e.g., Schedule changed, emergency, etc."
                  value={cancelReason}
                  onChange={(e) => setCancelReason(e.target.value)}
                  maxLength={255}
                />
              </div>

              <div className="modal-actions">
                <Button
                  type="button"
                  variant="outline"
                  size="md"
                  onClick={() => setShowCancelModal(false)}
                  disabled={cancelling}
                >
                  Keep Booking
                </Button>
                <Button
                  type="submit"
                  variant="primary"
                  size="md"
                  className="btn-danger"
                  disabled={cancelling}
                >
                  {cancelling ? 'Cancelling...' : 'Confirm Cancellation'}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Payment Modal */}
      {showPaymentModal && booking && (
        <PaymentModal
          isOpen={showPaymentModal}
          onClose={() => setShowPaymentModal(false)}
          bookingId={booking.id}
          carMake={booking.car ? booking.car.make : 'Driver Only'}
          carModel={booking.car ? booking.car.model : 'Chauffeur Service'}
          customerObligation={booking.customer_obligation_amount}
          amountPaid={booking.amount_paid}
          amountDue={booking.amount_due}
          amountRefunded={booking.amount_refunded}
          onPaymentAttemptUpdated={() => fetchBooking(true)}
          defaultPaymentStage={
            booking.status === 'COMPLETED' && parseFloat(booking.amount_due || '0') > 0
              ? 'POST_TRIP'
              : booking.amount_paid === '0.00' && booking.payment_option === 'ADVANCE_20'
              ? 'ADVANCE_20'
              : parseFloat(booking.amount_paid) > 0
              ? 'REMAINING'
              : 'FULL_100'
          }
          onPaymentSuccess={(confirmed) => {
            setShowPaymentModal(false);
            setPaymentSuccessMsg(
              `Payment of ₹${parseFloat(confirmed.amount).toLocaleString('en-IN', {
                minimumFractionDigits: 2,
              })} captured successfully! Reference: ${
                confirmed.gateway_payment_id || confirmed.id.slice(0, 8)
              }.`
            );
            fetchBooking(true);
          }}
        />
      )}
    </div>
  );
};

export default BookingDetailsPage;
