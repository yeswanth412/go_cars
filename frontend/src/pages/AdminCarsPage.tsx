import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getPendingCars, approveCar, rejectCar } from '../api/admin';
import type { AdminCarReviewItem } from '../types/verification';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import { CarIcon, CheckCircleIcon, XCircleIcon } from '../components/common/Icons';

export const AdminCarsPage: React.FC = () => {
  const [cars, setCars] = useState<AdminCarReviewItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [actionLoadingId, setActionLoadingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Reject modal state
  const [rejectingCar, setRejectingCar] = useState<AdminCarReviewItem | null>(null);
  const [rejectReason, setRejectReason] = useState<string>('');

  useEffect(() => {
    loadPending();
  }, []);

  async function loadPending() {
    setLoading(true);
    setError(null);
    try {
      const data = await getPendingCars();
      setCars(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to retrieve pending car applications.');
    } finally {
      setLoading(false);
    }
  }

  const handleApprove = async (carId: string) => {
    setActionLoadingId(carId);
    setError(null);
    try {
      await approveCar(carId);
      setCars(cars.filter((c) => c.car_id !== carId));
      setSuccessMsg('Vehicle approved and activated for customer reservations.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Approval failed.');
    } finally {
      setActionLoadingId(null);
    }
  };

  const handleRejectSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!rejectingCar) return;

    setActionLoadingId(rejectingCar.car_id);
    setError(null);
    try {
      await rejectCar(rejectingCar.car_id, rejectReason.trim() || undefined);
      setCars(cars.filter((c) => c.car_id !== rejectingCar.car_id));
      setRejectingCar(null);
      setRejectReason('');
      setSuccessMsg('Vehicle application rejected.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Rejection failed.');
    } finally {
      setActionLoadingId(null);
    }
  };

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '2rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <Link to="/admin/dashboard" style={{ fontSize: '0.85rem', color: 'var(--primary)', fontWeight: 600 }}>
            ← Back to Admin Command Center
          </Link>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: '0.25rem 0 0', color: 'var(--text-main)' }}>
            Vehicle Listing Approvals
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.25rem' }}>
            Review registered owner fleet vehicles before publishing them to the public catalog.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={loadPending}>
          Refresh Queue
        </Button>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
      {successMsg && (
        <div className="alert alert-success" style={{ marginBottom: '1.5rem', padding: '1rem', borderRadius: 'var(--radius-sm)' }}>
          {successMsg}
        </div>
      )}

      {loading ? (
        <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" text="Loading vehicle review queue..." />
        </div>
      ) : cars.length === 0 ? (
        <div className="card" style={{ padding: '3rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          <CarIcon size={48} color="var(--border-color)" />
          <h3 style={{ marginTop: '1rem', color: 'var(--text-main)' }}>Verification Queue Clear</h3>
          <p>No owner vehicles are currently pending administrator approval.</p>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          {cars.map((car) => (
            <div
              key={car.car_id}
              className="card"
              style={{
                padding: '1.5rem',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'flex-start',
                flexWrap: 'wrap',
                gap: '1.5rem',
              }}
            >
              <div style={{ flex: 1, minWidth: '280px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.5rem' }}>
                  <span className="badge badge-warning">Awaiting Review</span>
                  <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    Car ID: {car.car_id.slice(0, 8)}...
                  </span>
                </div>

                <h2 style={{ fontSize: '1.35rem', fontWeight: 700, margin: '0 0 0.5rem', color: 'var(--text-main)' }}>
                  {car.year} {car.make} {car.model}
                </h2>

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.75rem', fontSize: '0.875rem', marginBottom: '1rem' }}>
                  <div>
                    <span style={{ color: 'var(--text-muted)' }}>License Plate:</span>{' '}
                    <strong>{car.license_plate}</strong>
                  </div>
                  <div>
                    <span style={{ color: 'var(--text-muted)' }}>City:</span>{' '}
                    <strong>{car.location_city}</strong>
                  </div>
                  <div>
                    <span style={{ color: 'var(--text-muted)' }}>Transmission:</span>{' '}
                    <strong>{car.transmission}</strong>
                  </div>
                  <div>
                    <span style={{ color: 'var(--text-muted)' }}>Fuel:</span>{' '}
                    <strong>{car.fuel_type}</strong>
                  </div>
                  <div>
                    <span style={{ color: 'var(--text-muted)' }}>Seating:</span>{' '}
                    <strong>{car.seating_capacity} Seats</strong>
                  </div>
                  {car.vin && (
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>VIN:</span>{' '}
                      <span style={{ fontFamily: 'monospace' }}>{car.vin}</span>
                    </div>
                  )}
                </div>

                <div style={{ padding: '0.75rem', backgroundColor: 'var(--bg-secondary)', borderRadius: 'var(--radius-sm)', fontSize: '0.85rem' }}>
                  <span style={{ color: 'var(--text-muted)' }}>Owner:</span>{' '}
                  <strong>{car.owner_name}</strong> • {car.owner_email} • {car.owner_phone}
                </div>
              </div>

              <div style={{ display: 'flex', gap: '0.75rem', alignSelf: 'center' }}>
                <Button
                  variant="outline"
                  onClick={() => setRejectingCar(car)}
                  disabled={actionLoadingId === car.car_id}
                >
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                    <XCircleIcon size={16} />
                    <span>Reject</span>
                  </span>
                </Button>
                <Button
                  variant="primary"
                  onClick={() => handleApprove(car.car_id)}
                  isLoading={actionLoadingId === car.car_id}
                  style={{ backgroundColor: '#16a34a' }}
                >
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                    <CheckCircleIcon size={16} />
                    <span>Approve Vehicle</span>
                  </span>
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Reject Modal */}
      {rejectingCar && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="modal-header">
              <h3>Reject Vehicle Application</h3>
              <button
                className="modal-close-btn"
                onClick={() => setRejectingCar(null)}
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleRejectSubmit}>
              <p style={{ fontSize: '0.9rem', color: 'var(--text-main)', marginBottom: '1rem' }}>
                Rejecting application for{' '}
                <strong>{rejectingCar.year} {rejectingCar.make} {rejectingCar.model} ({rejectingCar.license_plate})</strong>.
              </p>

              <div className="form-group" style={{ marginBottom: '1.25rem' }}>
                <label className="form-label" htmlFor="reject-reason">Rejection Reason</label>
                <textarea
                  id="reject-reason"
                  className="form-input"
                  rows={3}
                  placeholder="e.g. Invalid registration documents, RC image blurry, or commercial fitness expired..."
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  required
                />
              </div>

              <div className="modal-actions">
                <Button type="button" variant="outline" onClick={() => setRejectingCar(null)}>
                  Cancel
                </Button>
                <Button type="submit" variant="primary" style={{ backgroundColor: '#be123c' }}>
                  Confirm Rejection
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

export default AdminCarsPage;
