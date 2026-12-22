import React from 'react';
import type { BookingDetail } from '../../types/bookings';

interface BookingTimelineProps {
  booking: BookingDetail;
}

interface StepItem {
  key: string;
  label: string;
  status: 'completed' | 'in_progress' | 'pending' | 'cancelled';
  timestamp?: string | null;
  detail?: string;
}

export const BookingTimeline: React.FC<BookingTimelineProps> = ({ booking }) => {
  const formatTimestamp = (dateStr?: string | null) => {
    if (!dateStr) return null;
    try {
      const d = new Date(dateStr);
      return d.toLocaleDateString('en-IN', {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      });
    } catch {
      return dateStr;
    }
  };

  const isCancelled = booking.status === 'CANCELLED';
  const amountDue = parseFloat(booking.amount_due || '0');
  const amountPaid = parseFloat(booking.amount_paid || '0');
  const isPaid = amountDue <= 0 && amountPaid > 0;
  const isPartiallyPaid = amountPaid > 0 && amountDue > 0;

  // Step 1: Created
  const stepCreated: StepItem = {
    key: 'created',
    label: 'Booking Created',
    status: 'completed',
    timestamp: formatTimestamp(booking.created_at),
    detail: `Ref #${booking.id.slice(0, 8)}`,
  };

  // Step 2: Payment
  let stepPaymentStatus: StepItem['status'] = 'pending';
  let paymentDetail = 'Pending Payment';
  if (isCancelled && !isPaid && !isPartiallyPaid) {
    stepPaymentStatus = 'cancelled';
    paymentDetail = 'Not completed';
  } else if (isPaid) {
    stepPaymentStatus = 'completed';
    paymentDetail = 'Fully Satisfied (₹0 due)';
  } else if (isPartiallyPaid) {
    stepPaymentStatus = 'in_progress';
    paymentDetail = `Advance Paid • ₹${amountDue.toLocaleString('en-IN', { minimumFractionDigits: 2 })} remaining`;
  }

  const stepPayment: StepItem = {
    key: 'payment',
    label: 'Payment Completed',
    status: stepPaymentStatus,
    timestamp: isPaid || isPartiallyPaid ? formatTimestamp(booking.updated_at) : null,
    detail: paymentDetail,
  };

  // Step 3: Confirmed
  let stepConfirmedStatus: StepItem['status'] = 'pending';
  let confirmedDetail = 'Awaiting payment/confirmation';
  if (['CONFIRMED', 'IN_PROGRESS', 'COMPLETED'].includes(booking.status)) {
    stepConfirmedStatus = 'completed';
    confirmedDetail = 'Reservation Confirmed';
  } else if (isCancelled) {
    stepConfirmedStatus = 'cancelled';
    confirmedDetail = 'Booking Cancelled';
  }

  const stepConfirmed: StepItem = {
    key: 'confirmed',
    label: 'Booking Confirmed',
    status: stepConfirmedStatus,
    timestamp: ['CONFIRMED', 'IN_PROGRESS', 'COMPLETED'].includes(booking.status)
      ? formatTimestamp(booking.updated_at)
      : null,
    detail: confirmedDetail,
  };

  // Step 4: Trip Started
  let stepStartedStatus: StepItem['status'] = 'pending';
  let startedDetail = 'Awaiting start';
  if (booking.status === 'IN_PROGRESS') {
    stepStartedStatus = 'in_progress';
    startedDetail = 'Trip in progress';
  } else if (booking.status === 'COMPLETED') {
    stepStartedStatus = 'completed';
    startedDetail = 'Trip started successfully';
  } else if (isCancelled) {
    stepStartedStatus = 'cancelled';
    startedDetail = 'Cancelled before start';
  }

  const stepStarted: StepItem = {
    key: 'started',
    label: 'Trip Started',
    status: stepStartedStatus,
    timestamp: ['IN_PROGRESS', 'COMPLETED'].includes(booking.status)
      ? formatTimestamp(booking.updated_at)
      : null,
    detail: startedDetail,
  };

  // Step 5: Trip Completed
  let stepCompletedStatus: StepItem['status'] = 'pending';
  let completedDetail = 'Awaiting completion';
  if (booking.status === 'COMPLETED') {
    stepCompletedStatus = 'completed';
    completedDetail = 'Trip finished';
  } else if (isCancelled) {
    stepCompletedStatus = 'cancelled';
    completedDetail = 'Cancelled';
  }

  const stepCompleted: StepItem = {
    key: 'completed',
    label: 'Trip Completed',
    status: stepCompletedStatus,
    timestamp: booking.status === 'COMPLETED' ? formatTimestamp(booking.updated_at) : null,
    detail: completedDetail,
  };

  const steps = [stepCreated, stepPayment, stepConfirmed, stepStarted, stepCompleted];

  return (
    <div className="booking-timeline-container" style={{
      backgroundColor: '#ffffff',
      borderRadius: '12px',
      border: '1px solid #e2e8f0',
      padding: '1.25rem',
      marginTop: '1.25rem'
    }}>
      <h3 style={{
        fontSize: '1rem',
        fontWeight: 700,
        color: '#0f172a',
        marginBottom: '1rem',
        display: 'flex',
        alignItems: 'center',
        gap: '0.5rem'
      }}>
        <span>⏱️</span> Operational Trip Lifecycle
      </h3>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '0' }}>
        {steps.map((step, idx) => {
          const isLast = idx === steps.length - 1;

          // Icon and color configuration
          let icon = '○';
          let iconBg = '#f1f5f9';
          let iconColor = '#94a3b8';
          let borderColor = '#e2e8f0';

          if (step.status === 'completed') {
            icon = '✓';
            iconBg = '#dcfce7';
            iconColor = '#16a34a';
            borderColor = '#22c55e';
          } else if (step.status === 'in_progress') {
            icon = '●';
            iconBg = '#eff6ff';
            iconColor = '#2563eb';
            borderColor = '#3b82f6';
          } else if (step.status === 'cancelled') {
            icon = '✕';
            iconBg = '#fee2e2';
            iconColor = '#dc2626';
            borderColor = '#ef4444';
          }

          return (
            <div key={step.key} style={{ display: 'flex', gap: '1rem', position: 'relative' }}>
              {/* Timeline marker column */}
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', width: '28px' }}>
                <div
                  style={{
                    width: '24px',
                    height: '24px',
                    borderRadius: '50%',
                    backgroundColor: iconBg,
                    color: iconColor,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontSize: '0.8rem',
                    fontWeight: 800,
                    zIndex: 1,
                  }}
                >
                  {icon}
                </div>
                {!isLast && (
                  <div
                    style={{
                      width: '2px',
                      flexGrow: 1,
                      minHeight: '26px',
                      backgroundColor: borderColor,
                      margin: '2px 0',
                    }}
                  />
                )}
              </div>

              {/* Step label & details */}
              <div style={{ paddingBottom: isLast ? '0' : '1.1rem', flexGrow: 1 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                  <span
                    style={{
                      fontSize: '0.9rem',
                      fontWeight: step.status === 'in_progress' ? 800 : 700,
                      color: step.status === 'completed'
                        ? '#0f172a'
                        : step.status === 'in_progress'
                        ? '#2563eb'
                        : step.status === 'cancelled'
                        ? '#991b1b'
                        : '#64748b',
                    }}
                  >
                    {step.label}
                  </span>
                  {step.timestamp && (
                    <span style={{ fontSize: '0.75rem', color: '#64748b', fontFamily: 'monospace' }}>
                      {step.timestamp}
                    </span>
                  )}
                </div>
                {step.detail && (
                  <div style={{ fontSize: '0.75rem', color: '#64748b', marginTop: '0.15rem' }}>
                    {step.detail}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};

export default BookingTimeline;
