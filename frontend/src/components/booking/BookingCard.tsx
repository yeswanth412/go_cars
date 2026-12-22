import React from 'react';
import { Link } from 'react-router-dom';
import type { BookingListItem } from '../../types/bookings';
import BookingStatusBadge from './BookingStatus';
import {
  CarIcon,
  DriverIcon,
  SteeringWheelIcon,
  CalendarIcon,
  MapPinIcon,
} from '../common/Icons';

interface BookingCardProps {
  booking: BookingListItem;
}

export const BookingCard: React.FC<BookingCardProps> = ({ booking }) => {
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

  const formatCurrency = (val: string) => {
    const num = parseFloat(val);
    if (isNaN(num)) return `₹${val}`;
    return `₹${num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  };

  const renderBookingTypeIcon = () => {
    if (booking.booking_type === 'SELF_DRIVE') return <SteeringWheelIcon size={14} />;
    if (booking.booking_type === 'DRIVER_ONLY') return <DriverIcon size={14} />;
    return <CarIcon size={14} />;
  };

  return (
    <div className="booking-card" id={`booking-card-${booking.id}`}>
      <div className="booking-card-header">
        <div className="car-title-group">
          <h3 className="booking-car-name">
            {booking.car ? (
              <>
                {booking.car.make} {booking.car.model}{' '}
                <span className="car-year">({booking.car.year})</span>
              </>
            ) : (
              'Personal Vehicle (Chauffeur Only)'
            )}
          </h3>
          <span className="booking-type-badge">
            {renderBookingTypeIcon()}
            <span>
              {booking.booking_type === 'SELF_DRIVE'
                ? 'Self-Drive'
                : booking.booking_type === 'DRIVER_ONLY'
                ? 'Driver Only'
                : 'With Chauffeur'}
            </span>
          </span>
        </div>
        <BookingStatusBadge status={booking.status} paymentStage={booking.payment_stage} />
      </div>

      <div className="booking-card-details">
        <div className="detail-col">
          <span className="detail-label">
            <CalendarIcon size={13} />
            <span>Schedule</span>
          </span>
          <div className="detail-val">
            <div>
              <strong>Start:</strong> {formatDate(booking.start_time)}
            </div>
            <div>
              <strong>Return:</strong> {formatDate(booking.end_time)}
            </div>
          </div>
        </div>

        <div className="detail-col">
          <span className="detail-label">
            <MapPinIcon size={13} />
            <span>Locations</span>
          </span>
          <div className="detail-val">
            <div className="location-item">
              <span className="loc-bullet green">●</span> {booking.pickup_location}
            </div>
            <div className="location-item">
              <span className="loc-bullet red">●</span> {booking.dropoff_location}
            </div>
          </div>
        </div>

        <div className="detail-col amount-col">
          <span className="detail-label">Financial Status</span>
          <div className="detail-val">
            <div>Total: {formatCurrency(booking.customer_obligation_amount)}</div>
            <div className="due-amount-highlight">
              Due: <strong>{formatCurrency(booking.amount_due)}</strong>
            </div>
          </div>
        </div>
      </div>

      <div className="booking-card-footer">
        <span className="booking-ref-id">Ref: #{booking.id.substring(0, 8)}</span>
        <Link
          to={`/bookings/${booking.id}`}
          className="btn btn-secondary btn-sm"
          id={`view-details-${booking.id}`}
        >
          View Details →
        </Link>
      </div>
    </div>
  );
};

export default BookingCard;
