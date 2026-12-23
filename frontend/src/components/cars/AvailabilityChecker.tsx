import React, { useState } from 'react';
import { checkCarAvailability } from '../../api/cars';
import { getMinDateTimeLocal, isLocalDateTimeInPast } from '../../utils/bookingIntent';
import type { CarAvailabilityResponse } from '../../types/cars';
import Button from '../common/Button';
import ErrorAlert from '../common/ErrorAlert';
import LoadingSpinner from '../common/LoadingSpinner';

interface AvailabilityCheckerProps {
  carId: string;
  isVehicleAvailable: boolean;
  onApplyDates?: (startLocal: string, endLocal: string) => void;
}

export const AvailabilityChecker: React.FC<AvailabilityCheckerProps> = ({
  carId,
  isVehicleAvailable,
  onApplyDates,
}) => {
  // Format local default date string (YYYY-MM-DDTHH:MM)
  const getDefaultDateTime = (daysAhead: number, hours = 10): string => {
    const d = new Date();
    d.setDate(d.getDate() + daysAhead);
    d.setHours(hours, 0, 0, 0);
    const pad = (n: number) => n.toString().padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };

  const [startTime, setStartTime] = useState<string>(() => getDefaultDateTime(1, 10));
  const [endTime, setEndTime] = useState<string>(() => getDefaultDateTime(3, 10));
  const minDateTime = getMinDateTimeLocal();
  const [loading, setLoading] = useState<boolean>(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [result, setResult] = useState<CarAvailabilityResponse | null>(null);

  const handleCheck = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationError(null);
    setApiError(null);
    setResult(null);

    if (!startTime) {
      setValidationError('Please select a trip start date and time.');
      return;
    }
    if (!endTime) {
      setValidationError('Please select a trip return date and time.');
      return;
    }

    const start = new Date(startTime);
    const end = new Date(endTime);

    if (isNaN(start.getTime()) || isNaN(end.getTime())) {
      setValidationError('Please enter valid dates.');
      return;
    }

    if (start >= end) {
      setValidationError('Trip start time must be strictly before return time.');
      return;
    }

    if (isLocalDateTimeInPast(startTime)) {
      setValidationError('Trip start time cannot be in the past.');
      return;
    }

    // Convert local input to ISO string for backend
    const startIso = start.toISOString();
    const endIso = end.toISOString();

    setLoading(true);
    try {
      const res = await checkCarAvailability(carId, startIso, endIso);
      setResult(res);
    } catch (err) {
      setApiError(err instanceof Error ? err.message : 'Failed to verify vehicle availability.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="availability-checker-card">
      <div className="availability-checker-header">
        <h3 className="checker-title">
          <span className="icon">📅</span> Check Trip Availability
        </h3>
        <p className="checker-subtitle">
          Select your desired pickup and drop-off schedule to verify interval availability.
        </p>
      </div>

      {!isVehicleAvailable && (
        <div className="availability-alert alert-warning">
          ⚠️ This vehicle is temporarily flagged as offline by the fleet operator.
        </div>
      )}

      {validationError && (
        <ErrorAlert message={validationError} onClose={() => setValidationError(null)} />
      )}
      {apiError && <ErrorAlert message={apiError} onClose={() => setApiError(null)} />}

      <form onSubmit={handleCheck} className="availability-form">
        <div className="form-row">
          <div className="form-group">
            <label htmlFor="avail-start" className="form-label">
              Pickup Date & Time
            </label>
            <input
              id="avail-start"
              type="datetime-local"
              className="form-input"
              min={minDateTime}
              value={startTime}
              onChange={(e) => {
                setStartTime(e.target.value);
                setResult(null);
              }}
              required
            />
          </div>

          <div className="form-group">
            <label htmlFor="avail-end" className="form-label">
              Drop-off Date & Time
            </label>
            <input
              id="avail-end"
              type="datetime-local"
              className="form-input"
              min={startTime || minDateTime}
              value={endTime}
              onChange={(e) => {
                setEndTime(e.target.value);
                setResult(null);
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
          disabled={loading || !isVehicleAvailable}
        >
          {loading ? 'Checking Live Calendar...' : 'Check Availability'}
        </Button>
      </form>

      {loading && (
        <div className="checker-loading">
          <LoadingSpinner size="sm" text="Querying booking schedule..." />
        </div>
      )}

      {result && (
        <div
          className={`availability-result-card ${
            result.is_available ? 'result-available' : 'result-unavailable'
          }`}
        >
          <div className="result-header">
            <span className="result-icon">{result.is_available ? '✅' : '❌'}</span>
            <div className="result-title-group">
              <h4 className="result-status">
                {result.is_available ? 'Vehicle is Available!' : 'Not Available for Selected Dates'}
              </h4>
              <p className="result-message">{result.message}</p>
            </div>
          </div>

          {result.is_available && (
            <div className="result-next-steps">
              <div className="booking-next-hint">
                <span className="icon">✓</span>
                <span>
                  This time window is open for immediate reservation.
                </span>
              </div>
              {onApplyDates && (
                <Button
                  type="button"
                  variant="secondary"
                  size="md"
                  className="btn-proceed-soon"
                  onClick={() => onApplyDates(startTime, endTime)}
                >
                  Apply Dates to Booking Form ↑
                </Button>
              )}
            </div>
          )}

          <div className="availability-advisory">
            <small>
              ℹ️ Live read check. Vehicle is reserved upon booking confirmation with ACID isolation.
            </small>
          </div>
        </div>
      )}
    </div>
  );
};

export default AvailabilityChecker;
