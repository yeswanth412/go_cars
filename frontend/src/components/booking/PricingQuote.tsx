import React, { useState } from 'react';
import { getPricingQuote } from '../../api/pricing';
import type { BookingType, PricingQuoteResponse } from '../../types/pricing';
import Button from '../common/Button';
import ErrorAlert from '../common/ErrorAlert';
import LoadingSpinner from '../common/LoadingSpinner';

interface PricingQuoteProps {
  carId: string;
  isVehicleAvailable: boolean;
}

export const PricingQuote: React.FC<PricingQuoteProps> = ({
  carId,
  isVehicleAvailable,
}) => {
  const getDefaultDateTime = (daysAhead: number, hours = 10): string => {
    const d = new Date();
    d.setDate(d.getDate() + daysAhead);
    d.setHours(hours, 0, 0, 0);
    const pad = (n: number) => n.toString().padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };

  const [bookingType, setBookingType] = useState<BookingType>('SELF_DRIVE');
  const [startTime, setStartTime] = useState<string>(() => getDefaultDateTime(1, 10));
  const [endTime, setEndTime] = useState<string>(() => getDefaultDateTime(3, 10));
  const [loading, setLoading] = useState<boolean>(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [quote, setQuote] = useState<PricingQuoteResponse | null>(null);

  const handleFetchQuote = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationError(null);
    setApiError(null);

    if (!startTime || !endTime) {
      setValidationError('Please select both start and end rental times.');
      return;
    }

    const start = new Date(startTime);
    const end = new Date(endTime);

    if (isNaN(start.getTime()) || isNaN(end.getTime())) {
      setValidationError('Please enter valid dates.');
      return;
    }

    if (start >= end) {
      setValidationError('Rental start time must be strictly before return time.');
      return;
    }

    setLoading(true);
    try {
      const res = await getPricingQuote({
        car_id: bookingType === 'DRIVER_ONLY' ? undefined : carId,
        booking_type: bookingType,
        start_time: start.toISOString(),
        end_time: end.toISOString(),
      });
      setQuote(res);
    } catch (err) {
      setApiError(err instanceof Error ? err.message : 'Failed to retrieve pricing quote.');
      setQuote(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="pricing-quote-card availability-checker-card">
      <div className="availability-checker-header">
        <h3 className="checker-title">
          <span className="icon">🏷️</span> Authoritative Rental Quote
        </h3>
        <p className="checker-subtitle">
          Transparent, deterministic server-side rate calculation with zero hidden fees.
        </p>
      </div>

      {!isVehicleAvailable && bookingType !== 'DRIVER_ONLY' && (
        <div className="availability-alert alert-warning">
          ⚠️ This vehicle is temporarily flagged as offline.
        </div>
      )}

      {validationError && (
        <ErrorAlert message={validationError} onClose={() => setValidationError(null)} />
      )}
      {apiError && <ErrorAlert message={apiError} onClose={() => setApiError(null)} />}

      <form onSubmit={handleFetchQuote} className="availability-form">
        {/* Booking Mode Selector */}
        <div className="form-group">
          <label className="form-label">Rental Mode</label>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '0.4rem' }}>
            <button
              type="button"
              className={`btn btn-sm ${bookingType === 'SELF_DRIVE' ? 'btn-primary' : 'btn-outline'}`}
              onClick={() => {
                setBookingType('SELF_DRIVE');
                setQuote(null);
              }}
            >
              🚗 Self-Drive
            </button>
            <button
              type="button"
              className={`btn btn-sm ${bookingType === 'WITH_DRIVER' ? 'btn-primary' : 'btn-outline'}`}
              onClick={() => {
                setBookingType('WITH_DRIVER');
                setQuote(null);
              }}
            >
              👨‍✈️ With Driver
            </button>
            <button
              type="button"
              className={`btn btn-sm ${bookingType === 'DRIVER_ONLY' ? 'btn-primary' : 'btn-outline'}`}
              onClick={() => {
                setBookingType('DRIVER_ONLY');
                setQuote(null);
              }}
            >
              👔 Driver Only
            </button>
          </div>
        </div>

        {/* Date Time Inputs */}
        <div className="form-row">
          <div className="form-group">
            <label htmlFor="quote-start" className="form-label">
              Trip Start
            </label>
            <input
              id="quote-start"
              type="datetime-local"
              className="form-input"
              value={startTime}
              onChange={(e) => {
                setStartTime(e.target.value);
                setQuote(null);
              }}
              required
            />
          </div>

          <div className="form-group">
            <label htmlFor="quote-end" className="form-label">
              Trip Return
            </label>
            <input
              id="quote-end"
              type="datetime-local"
              className="form-input"
              value={endTime}
              onChange={(e) => {
                setEndTime(e.target.value);
                setQuote(null);
              }}
              required
            />
          </div>
        </div>

        <Button
          type="submit"
          variant="primary"
          size="md"
          className="checker-submit-btn"
          disabled={loading || (!isVehicleAvailable && bookingType !== 'DRIVER_ONLY')}
        >
          {loading ? 'Calculating Server Quote...' : 'Get Instant Pricing Quote'}
        </Button>
      </form>

      {loading && (
        <div className="checker-loading">
          <LoadingSpinner size="sm" text="Evaluating authoritative rate rules..." />
        </div>
      )}

      {/* Quote Breakdown Display */}
      {quote && !loading && (
        <div
          className="quote-results-card"
          style={{
            marginTop: '1.25rem',
            padding: '1.25rem',
            backgroundColor: '#f8fafc',
            border: '1px solid var(--border-color)',
            borderRadius: 'var(--radius-md)',
          }}
        >
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              marginBottom: '1rem',
              borderBottom: '1px solid var(--border-color)',
              paddingBottom: '0.5rem',
            }}
          >
            <span className="pill-badge pill-year">
              {quote.booking_type === 'SELF_DRIVE'
                ? 'Car Only (Self Drive)'
                : quote.booking_type === 'WITH_DRIVER'
                ? 'Car + Driver'
                : 'Driver Only (Chauffeur)'}
            </span>
            <span style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', fontWeight: 600 }}>
              {quote.full_days > 0 ? `${quote.full_days}d ` : ''}
              {quote.remainder_hours > 0 ? `${quote.remainder_hours}h` : ''}
              {quote.full_days === 0 && quote.remainder_hours === 0 ? '0h' : ''} ({quote.billable_hours} hrs total)
            </span>
          </div>

          {/* Monetary Components */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem', fontSize: '0.9rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span style={{ color: 'var(--text-secondary)' }}>Base Vehicle Rental</span>
              <span style={{ fontWeight: 600 }}>
                {quote.booking_type === 'DRIVER_ONLY' ? '₹0.00 (No Car)' : `₹${parseFloat(quote.base_rental_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}`}
              </span>
            </div>

            {quote.booking_type !== 'SELF_DRIVE' && (
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: 'var(--text-secondary)' }}>Professional Chauffeur</span>
                <span style={{ fontWeight: 600 }}>₹{parseFloat(quote.driver_charge).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
              </div>
            )}

            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span style={{ color: 'var(--text-secondary)' }}>Platform Service Fee</span>
              <span style={{ fontWeight: 600 }}>₹{parseFloat(quote.platform_fee).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span style={{ color: 'var(--text-secondary)' }}>Security Deposit (Refundable)</span>
              <span style={{ fontWeight: 600 }}>₹{parseFloat(quote.security_deposit_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
            </div>

            {parseFloat(quote.promotional_discount) > 0 && (
              <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--success)' }}>
                <span>Promotional Discount</span>
                <span style={{ fontWeight: 600 }}>-₹{parseFloat(quote.promotional_discount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
              </div>
            )}

            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                borderTop: '2px solid var(--border-color)',
                paddingTop: '0.75rem',
                marginTop: '0.25rem',
                fontSize: '1.1rem',
                fontWeight: 800,
                color: 'var(--text-main)',
              }}
            >
              <span>Total Obligation</span>
              <span style={{ color: 'var(--primary)' }}>
                ₹{parseFloat(quote.customer_obligation_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
              </span>
            </div>
          </div>

          {/* Rates breakdown */}
          {quote.breakdown && (
            <div
              style={{
                marginTop: '1rem',
                paddingTop: '0.75rem',
                borderTop: '1px dashed var(--border-color)',
                fontSize: '0.78rem',
                color: 'var(--text-muted)',
              }}
            >
              <div>Tariff: ₹{quote.breakdown.hourly_rate}/hr • ₹{quote.breakdown.daily_rate}/day</div>
              {quote.booking_type === 'WITH_DRIVER' && (
                <div>Driver: ₹{quote.breakdown.driver_hourly_rate}/hr • ₹{quote.breakdown.driver_daily_rate}/day</div>
              )}
            </div>
          )}

          {/* Legal / Informational Disclaimer */}
          <div
            style={{
              marginTop: '0.75rem',
              padding: '0.5rem 0.75rem',
              backgroundColor: '#fff',
              border: '1px solid var(--border-color)',
              borderRadius: 'var(--radius-sm)',
              fontSize: '0.75rem',
              color: 'var(--text-muted)',
              lineHeight: 1.4,
            }}
          >
            ℹ️ {quote.quote_disclaimer}
          </div>

          <div
            style={{
              marginTop: '0.75rem',
              padding: '0.5rem',
              textAlign: 'center',
              backgroundColor: '#eff6ff',
              borderRadius: 'var(--radius-sm)',
              fontSize: '0.8rem',
              color: 'var(--primary)',
              fontWeight: 600,
            }}
          >
            🔒 Booking checkout unlocks in Milestone 4C
          </div>
        </div>
      )}
    </div>
  );
};

export default PricingQuote;
