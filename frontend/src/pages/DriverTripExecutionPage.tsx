import React, { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { getDriverTrip } from '../api/drivers';
import {
  startTrip,
  completeTrip,
  submitTripHandoff,
  getTripHandoff,
  submitTripTelemetry,
  getTripTelemetry,
  submitTripReturn,
  getTripReturn,
} from '../api/trips';
import type { BookingDetail } from '../types/bookings';
import type {
  TripHandoffResponse,
  TripTelemetryResponse,
  TripReturnResponse,
} from '../types/trips';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import StatusBadge from '../components/common/StatusBadge';
import { CheckCircleIcon } from '../components/common/Icons';

export const DriverTripExecutionPage: React.FC = () => {
  const { bookingId } = useParams<{ bookingId: string }>();

  const [booking, setBooking] = useState<BookingDetail | null>(null);
  const [handoff, setHandoff] = useState<TripHandoffResponse | null>(null);
  const [telemetryPings, setTelemetryPings] = useState<TripTelemetryResponse[]>([]);
  const [tripReturn, setTripReturn] = useState<TripReturnResponse | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Handoff form state
  const [startOdometer, setStartOdometer] = useState<number>(45000);
  const [startFuel, setStartFuel] = useState<number>(100);
  const [existingDamage, setExistingDamage] = useState<string>('');
  const [checklist] = useState<Record<string, boolean>>({
    lights: true,
    brakes: true,
    clean_interior: true,
    spare_tire: true,
    documents: true,
  });
  const [submittingHandoff, setSubmittingHandoff] = useState<boolean>(false);

  // Starting trip state
  const [startingTrip, setStartingTrip] = useState<boolean>(false);

  // Telemetry form state
  const [currentOdo, setCurrentOdo] = useState<number>(45050);
  const [latitude, setLatitude] = useState<number>(17.385);
  const [longitude, setLongitude] = useState<number>(78.4867);
  const [eventType, setEventType] = useState<string>('LOCATION_PING');
  const [telemetryNotes, setTelemetryNotes] = useState<string>('');
  const [submittingTelemetry, setSubmittingTelemetry] = useState<boolean>(false);

  // Return inspection form state
  const [endOdometer, setEndOdometer] = useState<number>(45120);
  const [endFuel, setEndFuel] = useState<number>(95);
  const [returnCondition, setReturnCondition] = useState<string>('GOOD');
  const [newDamageObs, setNewDamageObs] = useState<string>('');
  const [newDamageCharge, setNewDamageCharge] = useState<number>(0);
  const [submittingReturn, setSubmittingReturn] = useState<boolean>(false);

  // Completing trip state
  const [completingTrip, setCompletingTrip] = useState<boolean>(false);

  useEffect(() => {
    loadAllTripData();
  }, [bookingId]);

  async function loadAllTripData() {
    if (!bookingId) return;
    setLoading(true);
    setError(null);
    try {
      const b = await getDriverTrip(bookingId);
      setBooking(b);

      try {
        const h = await getTripHandoff(bookingId);
        setHandoff(h);
      } catch {
        // Handoff not yet created
      }

      try {
        const t = await getTripTelemetry(bookingId);
        setTelemetryPings(t);
      } catch {
        // Telemetry not yet created
      }

      try {
        const r = await getTripReturn(bookingId);
        setTripReturn(r);
      } catch {
        // Return not yet created
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load trip operational details.');
    } finally {
      setLoading(false);
    }
  }

  const handleHandoffSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!bookingId) return;

    setSubmittingHandoff(true);
    setError(null);
    try {
      const h = await submitTripHandoff(bookingId, {
        start_odometer: Number(startOdometer),
        start_fuel_percentage: Number(startFuel),
        existing_damage: existingDamage.trim() || undefined,
        inspection_checklist: checklist,
        photos: [],
        customer_acknowledged: true,
      });
      setHandoff(h);
      setSuccessMsg('Pre-trip vehicle handoff inspection submitted successfully!');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit handoff inspection.');
    } finally {
      setSubmittingHandoff(false);
    }
  };

  const handleStartTrip = async () => {
    if (!bookingId) return;
    setStartingTrip(true);
    setError(null);
    try {
      const updated = await startTrip(bookingId);
      setBooking(updated);
      setSuccessMsg('Trip is now IN_PROGRESS. Drive safely!');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start trip.');
    } finally {
      setStartingTrip(false);
    }
  };

  const handleTelemetrySubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!bookingId) return;

    setSubmittingTelemetry(true);
    setError(null);
    try {
      const ping = await submitTripTelemetry(bookingId, {
        current_odometer: Number(currentOdo),
        latitude: Number(latitude),
        longitude: Number(longitude),
        event_type: eventType,
        notes: telemetryNotes.trim() || undefined,
      });
      setTelemetryPings([ping, ...telemetryPings]);
      setTelemetryNotes('');
      setSuccessMsg('Active GPS & odometer telemetry ping transmitted!');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send telemetry.');
    } finally {
      setSubmittingTelemetry(false);
    }
  };

  const handleReturnSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!bookingId) return;

    setSubmittingReturn(true);
    setError(null);
    try {
      const ret = await submitTripReturn(bookingId, {
        end_odometer: Number(endOdometer),
        end_fuel_percentage: Number(endFuel),
        return_condition: returnCondition,
        new_damage_observations: newDamageObs.trim() || undefined,
        new_damage_charge: Number(newDamageCharge),
        photos: [],
        customer_acknowledged: true,
      });
      setTripReturn(ret);
      setSuccessMsg('Vehicle return inspection recorded.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to record return inspection.');
    } finally {
      setSubmittingReturn(false);
    }
  };

  const handleCompleteTrip = async () => {
    if (!bookingId) return;
    setCompletingTrip(true);
    setError(null);
    try {
      const updated = await completeTrip(bookingId);
      setBooking(updated);
      setSuccessMsg('Trip concluded! Booking status is COMPLETED and queued for financial settlement.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to complete trip.');
    } finally {
      setCompletingTrip(false);
    }
  };

  if (loading) {
    return (
      <div className="container" style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner size="lg" text="Loading operational console..." />
      </div>
    );
  }

  if (!booking) {
    return (
      <div className="container" style={{ padding: '3rem 1rem', textAlign: 'center' }}>
        <h2>Trip not found</h2>
        <Link to="/driver/dashboard" className="btn btn-primary btn-sm" style={{ marginTop: '1rem' }}>
          ← Return to Driver Portal
        </Link>
      </div>
    );
  }

  const requiresVehicleInspection = Boolean(booking.car_id) && booking.booking_type !== 'DRIVER_ONLY';

  return (
    <div className="container" style={{ padding: '2rem 1rem', maxWidth: '900px' }}>
      {/* Navigation Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <Link to="/driver/dashboard" style={{ fontSize: '0.85rem', color: 'var(--primary)', fontWeight: 600 }}>
            ← Back to Driver Portal
          </Link>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: '0.25rem 0 0', color: 'var(--text-main)' }}>
            Trip Execution Console
          </h1>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
            Booking #{booking.id.slice(0, 8)} • {booking.booking_type}
          </span>
        </div>
        <StatusBadge status={booking.status} />
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
      {successMsg && (
        <div className="alert alert-success" style={{ marginBottom: '1.5rem', padding: '1rem', borderRadius: 'var(--radius-sm)' }}>
          {successMsg}
        </div>
      )}

      {/* Trip Information Card */}
      <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem' }}>
        <h2 style={{ fontSize: '1.15rem', fontWeight: 700, margin: '0 0 1rem', color: 'var(--text-main)' }}>
          Trip & Route Context
        </h2>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem', fontSize: '0.9rem' }}>
          <div>
            <span style={{ color: 'var(--text-muted)', display: 'block' }}>Vehicle Assigned:</span>
            <strong>{booking.car ? `${booking.car.year} ${booking.car.make} ${booking.car.model}` : 'Customer Personal Vehicle'}</strong>
          </div>
          <div>
            <span style={{ color: 'var(--text-muted)', display: 'block' }}>Pickup Location:</span>
            <strong>{booking.pickup_location}</strong>
          </div>
          <div>
            <span style={{ color: 'var(--text-muted)', display: 'block' }}>Dropoff Destination:</span>
            <strong>{booking.dropoff_location}</strong>
          </div>
          <div>
            <span style={{ color: 'var(--text-muted)', display: 'block' }}>Customer Obligation:</span>
            <strong>₹{parseFloat(booking.customer_obligation_amount).toLocaleString('en-IN')}</strong>
          </div>
        </div>
      </div>

      {/* STEP 1: Pre-Trip Handoff Inspection (Required for WITH_DRIVER; skipped for DRIVER_ONLY personal car) */}
      {requiresVehicleInspection ? (
        <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem', border: handoff ? '1px solid var(--border-color)' : '1.5px solid var(--primary)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
            <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0, color: 'var(--text-main)', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <span>Step 1: Pre-Trip Vehicle Inspection</span>
              {handoff && <span className="badge badge-success">✓ Completed</span>}
            </h2>
          </div>

          {handoff ? (
            <div style={{ padding: '1rem', backgroundColor: 'var(--bg-secondary)', borderRadius: 'var(--radius-sm)', fontSize: '0.9rem' }}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '1rem' }}>
                <div>Start Odometer: <strong>{handoff.start_odometer} km</strong></div>
                <div>Start Fuel: <strong>{handoff.start_fuel_percentage}%</strong></div>
                <div>Recorded On: <strong>{new Date(handoff.created_at).toLocaleTimeString()}</strong></div>
              </div>
              {handoff.existing_damage && (
                <div style={{ marginTop: '0.5rem', color: '#b45309' }}>
                  Pre-existing scratches/dents: {handoff.existing_damage}
                </div>
              )}
            </div>
          ) : (
            <form onSubmit={handleHandoffSubmit}>
              <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginBottom: '1rem' }}>
                Verify odometer reading, fuel level, and condition before beginning the trip.
              </p>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="start-odo">Start Odometer (km) *</label>
                  <input
                    id="start-odo"
                    type="number"
                    className="form-input"
                    value={startOdometer}
                    onChange={(e) => setStartOdometer(Number(e.target.value))}
                    required
                  />
                </div>

                <div className="form-group">
                  <label className="form-label" htmlFor="start-fuel">Fuel / Charge Level (%) *</label>
                  <input
                    id="start-fuel"
                    type="number"
                    min="0"
                    max="100"
                    className="form-input"
                    value={startFuel}
                    onChange={(e) => setStartFuel(Number(e.target.value))}
                    required
                  />
                </div>
              </div>

              <div className="form-group" style={{ marginBottom: '1rem' }}>
                <label className="form-label" htmlFor="damage-notes">Pre-existing Damage Observations (if any)</label>
                <input
                  id="damage-notes"
                  type="text"
                  className="form-input"
                  placeholder="e.g. Minor scratch on rear bumper"
                  value={existingDamage}
                  onChange={(e) => setExistingDamage(e.target.value)}
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                <Button type="submit" variant="primary" isLoading={submittingHandoff}>
                  Record Handoff Inspection
                </Button>
              </div>
            </form>
          )}
        </div>
      ) : (
        <div className="card" style={{ padding: '1.25rem', marginBottom: '1.5rem', backgroundColor: '#eff6ff', border: '1px solid #bfdbfe' }}>
          <strong style={{ color: '#1e40af' }}>Driver-Only Service (Customer Personal Vehicle)</strong>
          <p style={{ margin: '0.35rem 0 0', fontSize: '0.85rem', color: '#1d4ed8' }}>
            No platform vehicle handoff or return inspection is required. You may start and complete this trip directly.
          </p>
        </div>
      )}

      {/* STEP 2: Trip Start */}
      {booking.status === 'CONFIRMED' && (
        <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem', backgroundColor: '#f0fdf4', border: '1.5px solid #bbf7d0' }}>
          <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: '0 0 0.5rem', color: '#166534' }}>
            {requiresVehicleInspection ? 'Step 2: Initiate Trip' : 'Step 1: Initiate Chauffeur Trip'}
          </h2>
          <p style={{ fontSize: '0.85rem', color: '#15803d', marginBottom: '1rem' }}>
            {requiresVehicleInspection
              ? 'Once the customer is onboarded and pre-trip inspection is logged, click below to mark the trip IN_PROGRESS.'
              : 'Once you meet the customer at the pickup location, click below to mark the trip IN_PROGRESS.'}
          </p>
          <Button
            variant="primary"
            onClick={handleStartTrip}
            isLoading={startingTrip}
            disabled={requiresVehicleInspection && !handoff}
            style={{ backgroundColor: '#16a34a' }}
          >
            🚀 Start Trip Now
          </Button>
        </div>
      )}

      {/* STEP 3: In-Trip Telemetry Pings (Only when IN_PROGRESS) */}
      {booking.status === 'IN_PROGRESS' && (
        <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem' }}>
          <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: '0 0 0.5rem', color: 'var(--text-main)' }}>
            Step 3: In-Trip Telemetry & Status Pings
          </h2>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginBottom: '1rem' }}>
            Transmitting live GPS and odometer checkpoints ensures safety and trip fidelity.
          </p>

          <form onSubmit={handleTelemetrySubmit} style={{ marginBottom: '1.5rem' }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: '1rem', marginBottom: '1rem' }}>
              <div className="form-group">
                <label className="form-label" htmlFor="cur-odo">Current Odometer (km)</label>
                <input
                  id="cur-odo"
                  type="number"
                  className="form-input"
                  value={currentOdo}
                  onChange={(e) => setCurrentOdo(Number(e.target.value))}
                />
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="gps-lat">Latitude</label>
                <input
                  id="gps-lat"
                  type="number"
                  step="0.0001"
                  className="form-input"
                  value={latitude}
                  onChange={(e) => setLatitude(Number(e.target.value))}
                />
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="gps-lng">Longitude</label>
                <input
                  id="gps-lng"
                  type="number"
                  step="0.0001"
                  className="form-input"
                  value={longitude}
                  onChange={(e) => setLongitude(Number(e.target.value))}
                />
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="event-type">Event</label>
                <select
                  id="event-type"
                  className="form-input"
                  value={eventType}
                  onChange={(e) => setEventType(e.target.value)}
                >
                  <option value="LOCATION_PING">Standard Ping</option>
                  <option value="EN_ROUTE">En Route</option>
                  <option value="TRAFFIC_DELAY">Traffic Delay</option>
                  <option value="REST_STOP">Rest Stop</option>
                </select>
              </div>
            </div>

            <div style={{ display: 'flex', gap: '0.75rem' }}>
              <input
                type="text"
                className="form-input"
                placeholder="Optional operational note (e.g. Heavy rain on highway)"
                value={telemetryNotes}
                onChange={(e) => setTelemetryNotes(e.target.value)}
                style={{ flex: 1 }}
              />
              <Button type="submit" variant="primary" isLoading={submittingTelemetry}>
                Transmit Ping
              </Button>
            </div>
          </form>

          {/* Telemetry Pings History */}
          <div style={{ maxHeight: '180px', overflowY: 'auto' }}>
            <span style={{ fontSize: '0.8rem', fontWeight: 600, color: 'var(--text-muted)', display: 'block', marginBottom: '0.5rem' }}>
              Recent Telemetry Log ({telemetryPings.length})
            </span>
            {telemetryPings.map((p) => (
              <div
                key={p.id}
                style={{
                  padding: '0.5rem 0.75rem',
                  borderBottom: '1px solid var(--border-color)',
                  fontSize: '0.8rem',
                  display: 'flex',
                  justifyContent: 'space-between',
                }}
              >
                <span>{p.event_type} • Odo: {p.current_odometer || 'N/A'} km {p.notes ? `(${p.notes})` : ''}</span>
                <span style={{ color: 'var(--text-muted)' }}>{new Date(p.recorded_at).toLocaleTimeString()}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* STEP 4: Return Inspection and Trip Completion (Only when IN_PROGRESS) */}
      {booking.status === 'IN_PROGRESS' && (
        <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem', border: '1.5px solid #0284c7' }}>
          <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: '0 0 0.5rem', color: '#0369a1' }}>
            Step 4: Post-Trip Return Inspection & Complete
          </h2>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginBottom: '1rem' }}>
            Record final odometer, fuel percentage, and vehicle return condition.
          </p>

          {!requiresVehicleInspection ? (
            <div>
              <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginBottom: '1rem' }}>
                Once you have completed the chauffeur drop-off, conclude the trip to queue earnings for settlement.
              </p>
              <Button
                variant="primary"
                onClick={handleCompleteTrip}
                isLoading={completingTrip}
                style={{ backgroundColor: '#0284c7', width: '100%' }}
              >
                🏁 Mark Trip Completed
              </Button>
            </div>
          ) : !tripReturn ? (
            <form onSubmit={handleReturnSubmit}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="end-odo">Ending Odometer (km) *</label>
                  <input
                    id="end-odo"
                    type="number"
                    className="form-input"
                    value={endOdometer}
                    onChange={(e) => setEndOdometer(Number(e.target.value))}
                    required
                  />
                </div>

                <div className="form-group">
                  <label className="form-label" htmlFor="end-fuel">Ending Fuel (%) *</label>
                  <input
                    id="end-fuel"
                    type="number"
                    min="0"
                    max="100"
                    className="form-input"
                    value={endFuel}
                    onChange={(e) => setEndFuel(Number(e.target.value))}
                    required
                  />
                </div>

                <div className="form-group">
                  <label className="form-label" htmlFor="ret-cond">Condition</label>
                  <select
                    id="ret-cond"
                    className="form-input"
                    value={returnCondition}
                    onChange={(e) => setReturnCondition(e.target.value)}
                  >
                    <option value="GOOD">Good / Clean</option>
                    <option value="DIRTY">Requires Cleaning</option>
                    <option value="DAMAGED">Damaged / Incident</option>
                  </select>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="new-damage">New Damage Observations</label>
                  <input
                    id="new-damage"
                    type="text"
                    className="form-input"
                    placeholder="e.g. None or new scratch on passenger door"
                    value={newDamageObs}
                    onChange={(e) => setNewDamageObs(e.target.value)}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label" htmlFor="damage-charge">Assessed Charge (₹)</label>
                  <input
                    id="damage-charge"
                    type="number"
                    min="0"
                    className="form-input"
                    value={newDamageCharge}
                    onChange={(e) => setNewDamageCharge(Number(e.target.value))}
                  />
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '1rem' }}>
                <Button type="submit" variant="primary" isLoading={submittingReturn}>
                  Save Return Inspection
                </Button>
              </div>
            </form>
          ) : (
            <div>
              <div style={{ padding: '1rem', backgroundColor: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: 'var(--radius-sm)', marginBottom: '1rem', fontSize: '0.9rem' }}>
                Return Recorded: End Odo <strong>{tripReturn.end_odometer} km</strong>, Fuel <strong>{tripReturn.end_fuel_percentage}%</strong>, Condition <strong>{tripReturn.return_condition}</strong>.
                {tripReturn.damage_review_status && tripReturn.damage_review_status !== 'NONE' && (
                  <div style={{ marginTop: '0.4rem', color: '#9a3412', fontWeight: 600 }}>
                    Damage Review: {tripReturn.damage_review_status}
                    {tripReturn.damage_review_status === 'PENDING_REVIEW'
                      ? ` (Claimed ₹${Number(tripReturn.claimed_damage_charge || 0).toLocaleString('en-IN')} — awaiting Admin review before completion)`
                      : ''}
                  </div>
                )}
              </div>
              <Button
                variant="primary"
                onClick={handleCompleteTrip}
                isLoading={completingTrip}
                disabled={tripReturn.damage_review_status === 'PENDING_REVIEW'}
                style={{ backgroundColor: '#0284c7', width: '100%' }}
              >
                🏁 Mark Trip Completed
              </Button>
            </div>
          )}
        </div>
      )}

      {/* Completed Banner */}
      {booking.status === 'COMPLETED' && (
        <div className="card" style={{ padding: '2rem', textAlign: 'center', backgroundColor: '#f8fafc', border: '1.5px solid #cbd5e1' }}>
          <CheckCircleIcon size={48} color="#16a34a" />
          <h2 style={{ fontSize: '1.4rem', fontWeight: 800, margin: '1rem 0 0.5rem', color: '#166534' }}>
            Trip Completed Successfully
          </h2>
          <p style={{ color: 'var(--text-muted)', fontSize: '0.95rem', margin: '0 0 1.5rem' }}>
            All operations and handoffs are finalized. Earnings have been accrued and posted to your ledger.
          </p>
          <Link to="/driver/earnings" className="btn btn-primary btn-sm">
            View Driver Earnings Ledger
          </Link>
        </div>
      )}
    </div>
  );
};

export default DriverTripExecutionPage;
