import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { estimatePricingQuote, getPricingAddons, getPricingQuote } from '../../api/pricing';
import { createBooking } from '../../api/bookings';
import { getAvailableDrivers } from '../../api/customer';
import { useAuth } from '../../context/AuthContext';
import type {
  BookingType,
  PricingAddonCatalogItem,
  PricingQuoteResponse,
} from '../../types/pricing';
import type { BookingDetail } from '../../types/bookings';
import type { CustomerDriverItem } from '../../types/customer';
import Button from '../common/Button';
import ErrorAlert from '../common/ErrorAlert';
import LoadingSpinner from '../common/LoadingSpinner';
import PaymentModal from './PaymentModal';
import {
  CarIcon,
  DriverIcon,
  SteeringWheelIcon,
  ShieldCheckIcon,
  ClockIcon,
  AlertCircleIcon,
  CheckCircleIcon,
} from '../common/Icons';

interface BookingCreateFormProps {
  carId: string;
  isVehicleAvailable: boolean;
  locationCity?: string;
  carMake?: string;
  carModel?: string;
  defaultBookingType?: BookingType;
  preferredDriver?: CustomerDriverItem | null;
  externalStartTime?: string;
  externalEndTime?: string;
}

export const BookingCreateForm: React.FC<BookingCreateFormProps> = ({
  carId,
  isVehicleAvailable,
  locationCity,
  carMake,
  carModel,
  defaultBookingType,
  preferredDriver,
  externalStartTime,
  externalEndTime,
}) => {
  const navigate = useNavigate();
  const { isAuthenticated, user } = useAuth();

  const getDefaultDateTime = (daysAhead: number, hours = 10): string => {
    const d = new Date();
    d.setDate(d.getDate() + daysAhead);
    d.setHours(hours, 0, 0, 0);
    const pad = (n: number) => n.toString().padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };

  const [bookingType, setBookingType] = useState<BookingType>(
    defaultBookingType || (carId ? 'SELF_DRIVE' : 'DRIVER_ONLY')
  );
  const [startTime, setStartTime] = useState<string>(() => getDefaultDateTime(1, 10));
  const [endTime, setEndTime] = useState<string>(() => getDefaultDateTime(3, 10));
  const [pickupLocation, setPickupLocation] = useState<string>('');
  const [dropoffLocation, setDropoffLocation] = useState<string>('');
  const [paymentOption, setPaymentOption] = useState<'FULL_100' | 'ADVANCE_20'>('FULL_100');
  const [addonsCatalog, setAddonsCatalog] = useState<PricingAddonCatalogItem[]>([]);
  const [selectedAddOns, setSelectedAddOns] = useState<string[]>([]);

  const [quoteLoading, setQuoteLoading] = useState<boolean>(false);
  const [bookLoading, setBookLoading] = useState<boolean>(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [conflictError, setConflictError] = useState<string | null>(null);
  const [quote, setQuote] = useState<PricingQuoteResponse | null>(null);
  const [createdBooking, setCreatedBooking] = useState<BookingDetail | null>(null);
  const [showPaymentModal, setShowPaymentModal] = useState<boolean>(false);
  const [availableDrivers, setAvailableDrivers] = useState<CustomerDriverItem[]>([]);
  const [selectedDriverId, setSelectedDriverId] = useState<string>(
    preferredDriver ? String(preferredDriver.user_id) : ''
  );

  useEffect(() => {
    if (externalStartTime) {
      setStartTime(externalStartTime);
      setQuote(null);
    }
    if (externalEndTime) {
      setEndTime(externalEndTime);
      setQuote(null);
    }
  }, [externalStartTime, externalEndTime]);

  useEffect(() => {
    getPricingAddons()
      .then((items) => setAddonsCatalog(items || []))
      .catch(() => setAddonsCatalog([]));
  }, []);

  useEffect(() => {
    if (bookingType === 'WITH_DRIVER') {
      const start = startTime ? new Date(startTime) : null;
      const end = endTime ? new Date(endTime) : null;
      const validWindow = start && end && !isNaN(start.getTime()) && !isNaN(end.getTime()) && start < end;
      getAvailableDrivers({
        limit: 20,
        offset: 0,
        ...(validWindow ? { start_time: start.toISOString(), end_time: end.toISOString() } : {}),
      })
        .then((res) => {
          const items = res.items || [];
          setAvailableDrivers(items);
          if (selectedDriverId && !items.some((d) => String(d.user_id) === selectedDriverId)) {
            setSelectedDriverId('');
          }
        })
        .catch(() => setAvailableDrivers([]));
    }
  }, [bookingType, startTime, endTime]);

  const validateDates = (): { start: Date; end: Date } | null => {
    setValidationError(null);
    setApiError(null);
    setConflictError(null);

    if (!startTime || !endTime) {
      setValidationError('Please select both start and end trip times.');
      return null;
    }

    const start = new Date(startTime);
    const end = new Date(endTime);

    if (isNaN(start.getTime()) || isNaN(end.getTime())) {
      setValidationError('Please enter valid dates.');
      return null;
    }

    if (start >= end) {
      setValidationError('Rental start time must be strictly before return time.');
      return null;
    }

    if (start.getTime() < Date.now() - 30_000) {
      setValidationError('Rental start time cannot be in the past.');
      return null;
    }

    return { start, end };
  };

  const toggleAddOn = (code: string) => {
    setSelectedAddOns((prev) =>
      prev.includes(code) ? prev.filter((item) => item !== code) : [...prev, code]
    );
    setQuote(null);
  };

  const handleFetchQuote = async (e: React.FormEvent) => {
    e.preventDefault();
    const dates = validateDates();
    if (!dates) return;

    setQuoteLoading(true);
    try {
      const payload = {
        car_id: bookingType === 'DRIVER_ONLY' ? undefined : carId,
        booking_type: bookingType,
        start_time: dates.start.toISOString(),
        end_time: dates.end.toISOString(),
        add_ons: bookingType === 'DRIVER_ONLY' ? [] : selectedAddOns,
        payment_option: paymentOption,
      };
      const res = isAuthenticated
        ? await getPricingQuote(payload)
        : await estimatePricingQuote(payload);
      setQuote(res);
    } catch (err) {
      setApiError(err instanceof Error ? err.message : 'Failed to retrieve pricing quote.');
      setQuote(null);
    } finally {
      setQuoteLoading(false);
    }
  };

  const handleCreateBooking = async () => {
    if (!isAuthenticated) {
      navigate('/login');
      return;
    }

    const dates = validateDates();
    if (!dates) return;

    setBookLoading(true);
    setApiError(null);
    setConflictError(null);

    try {
      const defaultHub = locationCity ? `${locationCity} Hub` : 'Main Hub';
      const preferredDriverId =
        bookingType === 'DRIVER_ONLY'
          ? preferredDriver?.user_id
          : bookingType === 'WITH_DRIVER' && selectedDriverId
          ? Number(selectedDriverId)
          : undefined;
      const booking = await createBooking({
        car_id: bookingType === 'DRIVER_ONLY' ? undefined : carId,
        booking_type: bookingType,
        start_time: dates.start.toISOString(),
        end_time: dates.end.toISOString(),
        pickup_location: pickupLocation.trim() || defaultHub,
        dropoff_location: dropoffLocation.trim() || defaultHub,
        payment_option: paymentOption,
        add_ons: bookingType === 'DRIVER_ONLY' ? [] : selectedAddOns,
        ...(preferredDriverId ? { preferred_driver_id: preferredDriverId } : {}),
      });

      setCreatedBooking(booking);
      setShowPaymentModal(true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to create booking.';
      if (
        msg.toLowerCase().includes('conflict') ||
        msg.toLowerCase().includes('not available') ||
        msg.toLowerCase().includes('maintenance')
      ) {
        setConflictError(msg);
      } else {
        setApiError(msg);
      }
    } finally {
      setBookLoading(false);
    }
  };

  // Active step calculation
  const currentStep = showPaymentModal ? 3 : quote ? 2 : 1;

  return (
    <div className="pricing-quote-card">
      {/* Visual Stepper Progress Indicator */}
      <div className="booking-stepper" aria-label="Booking progress">
        <div className={`stepper-step ${currentStep >= 1 ? 'active' : ''} ${currentStep > 1 ? 'completed' : ''}`}>
          <div className="stepper-circle">{currentStep > 1 ? <CheckCircleIcon size={14} /> : '1'}</div>
          <span className="stepper-label">Schedule & Mode</span>
        </div>
        <div className="stepper-line" />
        <div className={`stepper-step ${currentStep >= 2 ? 'active' : ''} ${currentStep > 2 ? 'completed' : ''}`}>
          <div className="stepper-circle">{currentStep > 2 ? <CheckCircleIcon size={14} /> : '2'}</div>
          <span className="stepper-label">Quote & Review</span>
        </div>
        <div className="stepper-line" />
        <div className={`stepper-step ${currentStep >= 3 ? 'active' : ''}`}>
          <div className="stepper-circle">3</div>
          <span className="stepper-label">Confirm & Pay</span>
        </div>
      </div>

      <div className="availability-checker-header">
        <h3 className="checker-title">
          <ClockIcon size={20} color="var(--primary)" />
          <span>Reserve Mobility Service</span>
        </h3>
        <p className="checker-subtitle">
          Instant server-side pricing quote with authoritative double-entry booking guarantees.
        </p>
      </div>

      {!isVehicleAvailable && bookingType !== 'DRIVER_ONLY' && (
        <div className="alert alert-warning" style={{ margin: '1rem 0' }}>
          <div className="alert-content">
            <AlertCircleIcon size={18} />
            <span>This vehicle is temporarily flagged as offline for direct bookings.</span>
          </div>
        </div>
      )}

      {/* Customer Verification Notice for Self-Drive */}
      {bookingType === 'SELF_DRIVE' &&
        isAuthenticated &&
        user &&
        user.role !== 'ADMIN' &&
        user.onboarding_status?.is_verified !== true && (
          <div className="alert alert-warning" style={{ margin: '1rem 0', display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: '0.5rem' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontWeight: 600 }}>
              <ShieldCheckIcon size={18} color="var(--warning)" />
              <span>Identity & Driving License Verification Required</span>
            </div>
            <p style={{ fontSize: '0.875rem', lineHeight: 1.4, margin: 0 }}>
              Self-drive rentals require an approved driving license on file before booking confirmation.
              You can calculate instant quotes now, or submit your license to unlock instant reservations.
            </p>
            <button
              type="button"
              onClick={() => navigate('/customer/verification')}
              className="btn btn-outline btn-sm"
              style={{ marginTop: '0.25rem' }}
            >
              Submit License for Verification →
            </button>
          </div>
        )}

      {validationError && (
        <ErrorAlert message={validationError} onClose={() => setValidationError(null)} />
      )}
      {conflictError && (
        <ErrorAlert message={conflictError} onClose={() => setConflictError(null)} />
      )}
      {apiError && (
        <div style={{ marginBottom: '1rem' }}>
          <ErrorAlert message={apiError} onClose={() => setApiError(null)} />
          {apiError.toLowerCase().includes('verification') && (
            <div style={{ marginTop: '0.5rem', textAlign: 'right' }}>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/customer/verification')}
              >
                Go to Document Verification Page →
              </Button>
            </div>
          )}
        </div>
      )}

      <form onSubmit={handleFetchQuote} className="availability-form">
        {/* Booking Mode Selector */}
        <div className="form-group">
          <label className="form-label" style={{ fontWeight: 600, marginBottom: '0.5rem' }}>
            Select Mobility Product
          </label>
          <div className="booking-mode-selector-grid">
            <button
              type="button"
              className={`btn btn-sm ${bookingType === 'SELF_DRIVE' ? 'btn-primary' : 'btn-outline'}`}
              onClick={() => {
                setBookingType('SELF_DRIVE');
                setQuote(null);
              }}
              disabled={bookLoading || quoteLoading}
              style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', justifyContent: 'center' }}
            >
              <SteeringWheelIcon size={15} />
              <span>Self-Drive</span>
            </button>
            <button
              type="button"
              className={`btn btn-sm ${bookingType === 'WITH_DRIVER' ? 'btn-primary' : 'btn-outline'}`}
              onClick={() => {
                setBookingType('WITH_DRIVER');
                setQuote(null);
              }}
              disabled={bookLoading || quoteLoading}
              style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', justifyContent: 'center' }}
            >
              <CarIcon size={15} />
              <span>With Driver</span>
            </button>
            <button
              type="button"
              className={`btn btn-sm ${bookingType === 'DRIVER_ONLY' ? 'btn-primary' : 'btn-outline'}`}
              onClick={() => {
                setBookingType('DRIVER_ONLY');
                setSelectedAddOns([]);
                setQuote(null);
              }}
              disabled={bookLoading || quoteLoading}
              style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', justifyContent: 'center' }}
            >
              <DriverIcon size={15} />
              <span>Driver Only</span>
            </button>
          </div>

          <div className="product-description-banner" style={{ marginTop: '0.65rem', padding: '0.65rem 0.85rem', background: 'var(--bg-muted)', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-color)', fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
            {bookingType === 'SELF_DRIVE' && (
              <span><strong>Car Only:</strong> You drive the vehicle. Zero chauffeur fees. KYC license verification required.</span>
            )}
            {bookingType === 'WITH_DRIVER' && (
              <span><strong>Car + Chauffeur:</strong> Travel in comfort. Vehicle rental + verified professional GoCars chauffeur assigned.</span>
            )}
            {bookingType === 'DRIVER_ONLY' && (
              <span><strong>Chauffeur Only:</strong> Book a verified driver for your personal vehicle. Zero car rental fee, zero security deposit.</span>
            )}
          </div>

          {preferredDriver && bookingType === 'DRIVER_ONLY' && (
            <div style={{ marginTop: '0.65rem', padding: '0.65rem 0.85rem', backgroundColor: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: 'var(--radius-sm)', fontSize: '0.82rem', color: '#166534' }}>
              Selected Chauffeur: <strong>{preferredDriver.first_name} {preferredDriver.last_name}</strong> ({preferredDriver.experience_years} yrs exp • ★ {Number(preferredDriver.rating).toFixed(1)}) — Verified & Online.
            </div>
          )}

          {bookingType === 'WITH_DRIVER' && availableDrivers.length > 0 && (
            <div style={{ marginTop: '0.75rem' }}>
              <label htmlFor="preferred-chauffeur" className="form-label" style={{ fontSize: '0.82rem' }}>
                Preferred Verified Chauffeur (Optional — Dispatch Pool: {availableDrivers.length} available)
              </label>
              <select
                id="preferred-chauffeur"
                className="form-input"
                value={selectedDriverId}
                onChange={(e) => setSelectedDriverId(e.target.value)}
              >
                <option value="">Auto-Dispatch First Available Verified Chauffeur</option>
                {availableDrivers.map((d) => (
                  <option key={d.id} value={String(d.user_id)}>
                    {d.first_name} {d.last_name} ({d.experience_years} yrs • ★ {Number(d.rating).toFixed(1)})
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        {/* Date Time Inputs */}
        <div className="form-row">
          <div className="form-group">
            <label htmlFor="booking-start" className="form-label">
              Trip Start
            </label>
            <input
              id="booking-start"
              type="datetime-local"
              className="form-input"
              value={startTime}
              onChange={(e) => {
                setStartTime(e.target.value);
                setQuote(null);
              }}
              required
              disabled={bookLoading || quoteLoading}
            />
          </div>

          <div className="form-group">
            <label htmlFor="booking-end" className="form-label">
              Trip Return
            </label>
            <input
              id="booking-end"
              type="datetime-local"
              className="form-input"
              value={endTime}
              onChange={(e) => {
                setEndTime(e.target.value);
                setQuote(null);
              }}
              required
              disabled={bookLoading || quoteLoading}
            />
          </div>
        </div>

        {/* Pickup & Dropoff Hubs */}
        <div className="form-row">
          <div className="form-group">
            <label htmlFor="pickup-loc" className="form-label">
              Pickup Location
            </label>
            <input
              id="pickup-loc"
              type="text"
              className="form-input"
              placeholder={locationCity ? `${locationCity} Central Hub` : 'Airport / Central Hub'}
              value={pickupLocation}
              onChange={(e) => setPickupLocation(e.target.value)}
              disabled={bookLoading || quoteLoading}
            />
          </div>

          <div className="form-group">
            <label htmlFor="dropoff-loc" className="form-label">
              Dropoff Location
            </label>
            <input
              id="dropoff-loc"
              type="text"
              className="form-input"
              placeholder={locationCity ? `${locationCity} Central Hub` : 'Airport / Central Hub'}
              value={dropoffLocation}
              onChange={(e) => setDropoffLocation(e.target.value)}
              disabled={bookLoading || quoteLoading}
            />
          </div>
        </div>

        {/* Optional Trip Add-Ons (Server-Authoritative Pricing) */}
        {bookingType !== 'DRIVER_ONLY' && addonsCatalog.length > 0 && (
          <div className="form-group">
            <label className="form-label" style={{ fontWeight: 600 }}>
              Optional Equipment &amp; Protection Add-Ons
            </label>
            <div className="addons-selector-list">
              {addonsCatalog.map((addon) => {
                const isSelected = selectedAddOns.includes(addon.code);
                return (
                  <label
                    key={addon.code}
                    className={`addon-option-chip ${isSelected ? 'selected' : ''}`}
                  >
                    <input
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => toggleAddOn(addon.code)}
                      disabled={bookLoading || quoteLoading}
                    />
                    <span className="addon-chip-main">
                      <strong>{addon.label}</strong>
                      <small>{addon.description}</small>
                    </span>
                    <span className="addon-chip-rate">
                      +₹{parseFloat(addon.daily_rate).toLocaleString('en-IN')}/day
                    </span>
                  </label>
                );
              })}
            </div>
          </div>
        )}

        {!quote && (
          <Button
            type="submit"
            variant="primary"
            size="md"
            className="checker-submit-btn"
            disabled={quoteLoading || bookLoading || (!isVehicleAvailable && bookingType !== 'DRIVER_ONLY')}
          >
            {quoteLoading ? 'Calculating Server Quote...' : 'Get Instant Pricing Quote →'}
          </Button>
        )}
      </form>

      {quoteLoading && (
        <div className="checker-loading" style={{ margin: '1.5rem 0', textAlign: 'center' }}>
          <LoadingSpinner size="sm" text="Evaluating authoritative rate rules..." />
        </div>
      )}

      {/* Authoritative Quote Breakdown */}
      {quote && !quoteLoading && (
        <div className="quote-results-card">
          <div className="quote-header-row">
            <span className="quote-product-badge">
              {quote.booking_type === 'SELF_DRIVE'
                ? 'Car Only (Self Drive)'
                : quote.booking_type === 'WITH_DRIVER'
                ? 'Car + Driver'
                : 'Driver Only (Chauffeur)'}
            </span>
            <span className="quote-duration-text">
              {quote.full_days > 0 ? `${quote.full_days}d ` : ''}
              {quote.remainder_hours > 0 ? `${quote.remainder_hours}h` : ''}
              {quote.full_days === 0 && quote.remainder_hours === 0 ? '0h' : ''} ({quote.billable_hours} hrs total)
            </span>
          </div>

          {/* Monetary Components */}
          <div className="quote-breakdown-list">
            <div className="quote-breakdown-row">
              <span className="quote-label">
                {quote.booking_type === 'DRIVER_ONLY'
                  ? 'Base Vehicle Rental'
                  : parseFloat(quote.multi_day_discount_amount || '0') > 0
                  ? 'Base Vehicle Tariff (Before Weekly Savings)'
                  : 'Base Vehicle Rental'}
              </span>
              <span className="quote-value">
                {quote.booking_type === 'DRIVER_ONLY'
                  ? '₹0.00 (No Car)'
                  : `₹${parseFloat(
                      parseFloat(quote.multi_day_discount_amount || '0') > 0
                        ? quote.vehicle_rate_subtotal || quote.base_rental_amount
                        : String(
                            parseFloat(quote.base_rental_amount) -
                              parseFloat(quote.add_ons_amount || '0')
                          )
                    ).toLocaleString('en-IN', { minimumFractionDigits: 2 })}`}
              </span>
            </div>

            {parseFloat(quote.multi_day_discount_amount || '0') > 0 && (
              <div className="quote-breakdown-row quote-discount-row">
                <span>Weekly / Multi-Day Savings</span>
                <span className="quote-value">
                  -₹{parseFloat(quote.multi_day_discount_amount || '0').toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </span>
              </div>
            )}

            {(quote.selected_add_ons || []).map((addon) => (
              <div key={addon.code} className="quote-breakdown-row">
                <span className="quote-label">
                  {addon.label} ({addon.billable_days}d)
                </span>
                <span className="quote-value">
                  ₹{parseFloat(addon.total_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </span>
              </div>
            ))}

            {quote.booking_type !== 'SELF_DRIVE' && (
              <div className="quote-breakdown-row">
                <span className="quote-label">Professional Chauffeur</span>
                <span className="quote-value">
                  ₹{parseFloat(quote.driver_charge).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </span>
              </div>
            )}

            <div className="quote-breakdown-row">
              <span className="quote-label">Platform Service Fee</span>
              <span className="quote-value">
                ₹{parseFloat(quote.platform_service_fee || quote.platform_fee).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
              </span>
            </div>

            {parseFloat(quote.tax_amount || '0') > 0 && (
              <div className="quote-breakdown-row">
                <span className="quote-label">GST / Taxes ({quote.tax_percentage || '0'}%)</span>
                <span className="quote-value">
                  ₹{parseFloat(quote.tax_amount || '0').toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </span>
              </div>
            )}

            <div className="quote-breakdown-row">
              <span className="quote-label">Security Deposit (Refundable)</span>
              <span className="quote-value">
                {quote.booking_type === 'DRIVER_ONLY'
                  ? '₹0.00 (None Required)'
                  : `₹${parseFloat(quote.security_deposit_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}`}
              </span>
            </div>

            {quote.booking_type !== 'DRIVER_ONLY' && (quote.included_km || 0) > 0 && (
              <div className="quote-breakdown-row" style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                <span>Mileage Allowance</span>
                <span>
                  {quote.included_km} km incl. • Extra ₹{parseFloat(quote.extra_km_rate || '0').toLocaleString('en-IN')}/km
                </span>
              </div>
            )}

            {parseFloat(quote.promotional_discount) > 0 && (
              <div className="quote-breakdown-row quote-discount-row">
                <span>Promotional Discount</span>
                <span className="quote-value">
                  -₹{parseFloat(quote.promotional_discount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </span>
              </div>
            )}

            <div className="quote-total-row">
              <span className="quote-total-label">Total Obligation</span>
              <span className="quote-total-value">
                ₹{parseFloat(quote.customer_obligation_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
              </span>
            </div>

            {paymentOption === 'ADVANCE_20' && (
              <div className="quote-breakdown-row" style={{ fontWeight: 700, color: '#0f766e', paddingTop: '0.25rem' }}>
                <span>Due Now (20% Advance)</span>
                <span>
                  ₹{(
                    (parseFloat(quote.base_rental_amount) +
                      parseFloat(quote.driver_charge) -
                      parseFloat(quote.promotional_discount) +
                      parseFloat(quote.platform_fee)) *
                    0.2
                  ).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </span>
              </div>
            )}
          </div>

          {/* Payment Plan Selector */}
          <div className="payment-plan-section">
            <label className="payment-plan-label">Select Payment Schedule</label>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem' }}>
              <button
                type="button"
                className={`btn btn-sm ${paymentOption === 'FULL_100' ? 'btn-primary' : 'btn-outline'}`}
                onClick={() => setPaymentOption('FULL_100')}
                disabled={bookLoading}
              >
                Full 100% (Instant)
              </button>
              <button
                type="button"
                className={`btn btn-sm ${paymentOption === 'ADVANCE_20' ? 'btn-primary' : 'btn-outline'}`}
                onClick={() => setPaymentOption('ADVANCE_20')}
                disabled={bookLoading}
              >
                20% Advance Deposit
              </button>
            </div>
          </div>

          {/* Action buttons */}
          <div className="quote-actions">
            <Button
              type="button"
              variant="primary"
              size="lg"
              className="checker-submit-btn"
              disabled={bookLoading || (!isVehicleAvailable && bookingType !== 'DRIVER_ONLY')}
              onClick={handleCreateBooking}
            >
              {bookLoading
                ? 'Reserving...'
                : isAuthenticated
                ? quote.booking_type === 'DRIVER_ONLY'
                  ? 'Confirm Driver Booking & Proceed →'
                  : 'Confirm Booking & Proceed →'
                : 'Sign In to Reserve'}
            </Button>

            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => setQuote(null)}
              disabled={bookLoading}
            >
              ← Edit Dates or Mode
            </button>
          </div>

          {/* Legal / Policy Disclaimer */}
          <div className="quote-disclaimer">
            <ShieldCheckIcon size={14} color="var(--text-muted)" />
            <span>{quote.quote_disclaimer}</span>
          </div>
        </div>
      )}

      {/* Payment Modal for Immediate Checkout */}
      {showPaymentModal && createdBooking && (
        <PaymentModal
          isOpen={showPaymentModal}
          onClose={() => {
            setShowPaymentModal(false);
            navigate(`/bookings/${createdBooking.id}`);
          }}
          bookingId={createdBooking.id}
          carMake={createdBooking.booking_type === 'DRIVER_ONLY' ? 'GoCars Chauffeur' : carMake || createdBooking.car?.make || 'Vehicle'}
          carModel={createdBooking.booking_type === 'DRIVER_ONLY' ? 'Driver Only Service' : carModel || createdBooking.car?.model || 'Reservation'}
          customerObligation={createdBooking.customer_obligation_amount}
          amountPaid={createdBooking.amount_paid}
          amountDue={createdBooking.amount_due}
          defaultPaymentStage={paymentOption === 'ADVANCE_20' ? 'ADVANCE_20' : 'FULL_100'}
          onPaymentSuccess={() => {
            setShowPaymentModal(false);
            navigate(`/bookings/${createdBooking.id}`);
          }}
        />
      )}
    </div>
  );
};

export default BookingCreateForm;
