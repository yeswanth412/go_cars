import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';
import {
  buildPurposeDestination,
  createDefaultBookingIntent,
  getMinDateTimeLocal,
  getPurposeMeta,
  isLocalDateTimeInPast,
  PURPOSE_OPTIONS,
  saveBookingIntent,
  type BookingIntent,
  type CustomerPurpose,
} from '../utils/bookingIntent';

export const ChoosePurposePage: React.FC = () => {
  const navigate = useNavigate();
  const { user } = useAuth();

  const [intent, setIntent] = useState<BookingIntent>(() => createDefaultBookingIntent('SELF_DRIVE'));
  const [error, setError] = useState<string | null>(null);
  const minDateTime = getMinDateTimeLocal();

  const selectedMeta = getPurposeMeta(intent.purpose);

  const handleSelectPurpose = (purpose: CustomerPurpose) => {
    setError(null);
    setIntent((prev) => ({
      ...prev,
      purpose,
    }));
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (!intent.pickupCity.trim()) {
      setError(`Please enter ${selectedMeta.fieldLabels[0].toLowerCase()}.`);
      return;
    }

    if (intent.purpose === 'DRIVER_ONLY') {
      if (!intent.ownVehicleDetails.trim()) {
        setError(`Please enter ${selectedMeta.fieldLabels[1].toLowerCase()}.`);
        return;
      }
      if (!intent.startTime) {
        setError(`Please select ${selectedMeta.fieldLabels[2].toLowerCase()}.`);
        return;
      }
      if (isLocalDateTimeInPast(intent.startTime)) {
        setError('Chauffeur pickup date & time cannot be in the past.');
        return;
      }
    } else {
      if (!intent.startTime || !intent.endTime) {
        setError('Please select both pickup and return date & time.');
        return;
      }
      if (isLocalDateTimeInPast(intent.startTime)) {
        setError('Pickup date & time cannot be in the past.');
        return;
      }
      if (new Date(intent.endTime).getTime() <= new Date(intent.startTime).getTime()) {
        setError('Return date & time must be after pickup date & time.');
        return;
      }
    }

    const cleanedIntent: BookingIntent = {
      ...intent,
      pickupCity: intent.pickupCity.trim(),
      ownVehicleDetails: intent.ownVehicleDetails.trim(),
    };

    saveBookingIntent(cleanedIntent);
    navigate(buildPurposeDestination(cleanedIntent));
  };

  return (
    <div className="auth-page" style={{ padding: '2.5rem 1rem' }}>
      <div className="auth-card" style={{ maxWidth: '720px', width: '100%' }}>
        <div className="auth-header">
          <div className="auth-brand" style={{ justifyContent: 'center' }}>
            <span className="brand-logo">🚗</span>
            <span className="brand-text">
              Go<span className="brand-highlight">Cars</span>
            </span>
          </div>
          <h1 className="auth-title">How would you like to use GoCars today?</h1>
          <p className="auth-subtitle">
            {user?.email ? `Verified as ${user.email}. ` : ''}
            Select your reason for visiting GoCars and enter the 3 trip details below.
          </p>
        </div>

        {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))',
            gap: '0.85rem',
            marginBottom: '1.5rem',
          }}
        >
          {PURPOSE_OPTIONS.map((option) => {
            const isSelected = intent.purpose === option.id;
            return (
              <button
                key={option.id}
                type="button"
                data-testid={`purpose-card-${option.id}`}
                onClick={() => handleSelectPurpose(option.id)}
                style={{
                  textAlign: 'left',
                  padding: '1rem',
                  borderRadius: '12px',
                  border: isSelected ? '2px solid #e11d48' : '1px solid #cbd5e1',
                  backgroundColor: isSelected ? '#fff1f2' : '#ffffff',
                  cursor: 'pointer',
                  transition: 'all 0.15s ease',
                }}
              >
                <div
                  style={{
                    fontSize: '0.72rem',
                    fontWeight: 700,
                    letterSpacing: '0.06em',
                    color: isSelected ? '#e11d48' : '#64748b',
                    marginBottom: '0.25rem',
                  }}
                >
                  {option.shortTag}
                </div>
                <div style={{ fontSize: '1.02rem', fontWeight: 700, color: '#0f172a', marginBottom: '0.35rem' }}>
                  {option.label}
                </div>
                <div style={{ fontSize: '0.82rem', color: '#475569', lineHeight: 1.4 }}>
                  {option.description}
                </div>
              </button>
            );
          })}
        </div>

        <form onSubmit={handleSubmit} className="auth-form" noValidate>
          <div className="form-group">
            <label htmlFor="purpose-field-1" className="form-label">
              {selectedMeta.fieldLabels[0]}
            </label>
            <input
              id="purpose-field-1"
              type="text"
              className="form-input"
              placeholder="e.g. Bengaluru, Mumbai, Hyderabad"
              value={intent.pickupCity}
              onChange={(e) => setIntent((prev) => ({ ...prev, pickupCity: e.target.value }))}
              required
            />
          </div>

          {intent.purpose === 'DRIVER_ONLY' ? (
            <>
              <div className="form-group">
                <label htmlFor="purpose-field-2" className="form-label">
                  {selectedMeta.fieldLabels[1]}
                </label>
                <input
                  id="purpose-field-2"
                  type="text"
                  className="form-input"
                  placeholder="e.g. Hyundai Creta Automatic"
                  value={intent.ownVehicleDetails}
                  onChange={(e) =>
                    setIntent((prev) => ({ ...prev, ownVehicleDetails: e.target.value }))
                  }
                  required
                />
              </div>

              <div className="form-group">
                <label htmlFor="purpose-field-3" className="form-label">
                  {selectedMeta.fieldLabels[2]}
                </label>
                <input
                  id="purpose-field-3"
                  type="datetime-local"
                  className="form-input"
                  min={minDateTime}
                  value={intent.startTime}
                  onChange={(e) => setIntent((prev) => ({ ...prev, startTime: e.target.value }))}
                  required
                />
              </div>
            </>
          ) : (
            <>
              <div className="form-group">
                <label htmlFor="purpose-field-2" className="form-label">
                  {selectedMeta.fieldLabels[1]}
                </label>
                <input
                  id="purpose-field-2"
                  type="datetime-local"
                  className="form-input"
                  min={minDateTime}
                  value={intent.startTime}
                  onChange={(e) => setIntent((prev) => ({ ...prev, startTime: e.target.value }))}
                  required
                />
              </div>

              <div className="form-group">
                <label htmlFor="purpose-field-3" className="form-label">
                  {selectedMeta.fieldLabels[2]}
                </label>
                <input
                  id="purpose-field-3"
                  type="datetime-local"
                  className="form-input"
                  min={intent.startTime || minDateTime}
                  value={intent.endTime}
                  onChange={(e) => setIntent((prev) => ({ ...prev, endTime: e.target.value }))}
                  required
                />
              </div>
            </>
          )}

          <Button type="submit" className="btn-full" size="lg">
            Continue to {selectedMeta.label} →
          </Button>
        </form>
      </div>
    </div>
  );
};

export default ChoosePurposePage;
