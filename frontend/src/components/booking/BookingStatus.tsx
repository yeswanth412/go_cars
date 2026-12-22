import React from 'react';
import type { BookingStatusType, PaymentStageType } from '../../types/bookings';

interface BookingStatusProps {
  status: BookingStatusType;
  paymentStage?: PaymentStageType;
  className?: string;
}

export const BookingStatusBadge: React.FC<BookingStatusProps> = ({
  status,
  paymentStage,
  className = '',
}) => {
  const getStatusClass = (st: BookingStatusType) => {
    switch (st) {
      case 'CONFIRMED':
        return 'badge-confirmed';
      case 'IN_PROGRESS':
        return 'badge-in-progress';
      case 'COMPLETED':
        return 'badge-completed';
      case 'CANCELLED':
        return 'badge-cancelled';
      case 'AWAITING_PAYMENT':
      case 'PENDING':
      default:
        return 'badge-pending';
    }
  };

  const getStatusLabel = (st: BookingStatusType) => {
    switch (st) {
      case 'CONFIRMED':
        return 'Confirmed';
      case 'IN_PROGRESS':
        return 'Trip In Progress';
      case 'COMPLETED':
        return 'Trip Completed';
      case 'CANCELLED':
        return 'Cancelled';
      case 'AWAITING_PAYMENT':
        return 'Awaiting Payment';
      case 'PENDING':
      default:
        return 'Pending Confirmation';
    }
  };

  const getPaymentStageClass = (stage: PaymentStageType) => {
    switch (stage) {
      case 'FULLY_PAID':
        return 'payment-fully-paid';
      case 'PARTIALLY_PAID':
        return 'payment-partially-paid';
      case 'REFUNDED':
        return 'payment-refunded';
      case 'PARTIALLY_REFUNDED':
        return 'payment-partially-refunded';
      case 'UNPAID':
      default:
        return 'payment-unpaid';
    }
  };

  return (
    <div className={`booking-status-badges ${className}`}>
      <span className={`status-badge ${getStatusClass(status)}`}>
        {getStatusLabel(status)}
      </span>
      {paymentStage && (
        <span className={`payment-stage-badge ${getPaymentStageClass(paymentStage)}`}>
          {paymentStage.replace('_', ' ')}
        </span>
      )}
    </div>
  );
};

export default BookingStatusBadge;
