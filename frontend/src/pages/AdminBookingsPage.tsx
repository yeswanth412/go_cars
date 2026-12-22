import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  getAdminBookings,
  dispatchBooking,
  assignDriverToBooking,
  type AdminBookingItem,
} from '../api/admin';
import { getAvailableDrivers } from '../api/customer';
import type { CustomerDriverItem } from '../types/customer';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import StatusBadge from '../components/common/StatusBadge';

export const AdminBookingsPage: React.FC = () => {
  const [bookings, setBookings] = useState<AdminBookingItem[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [typeFilter, setTypeFilter] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(true);
  const [actionBookingId, setActionBookingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Assign driver modal
  const [assigningBooking, setAssigningBooking] = useState<AdminBookingItem | null>(null);
  const [drivers, setDrivers] = useState<CustomerDriverItem[]>([]);
  const [selectedDriverId, setSelectedDriverId] = useState<string>('');

  const loadBookings = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getAdminBookings({
        status_filter: statusFilter || undefined,
        booking_type: typeFilter || undefined,
        limit: 100,
        offset: 0,
      });
      setBookings(data.items || []);
      setTotal(data.total || 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load platform bookings.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadBookings();
  }, [statusFilter, typeFilter]);

  const handleBroadcastDispatch = async (bookingId: string) => {
    setActionBookingId(bookingId);
    setError(null);
    setSuccessMsg(null);
    try {
      const offers = await dispatchBooking(bookingId, { timeout_minutes: 30 });
      setSuccessMsg(`Broadcast ${offers.length} dispatch offer(s) to verified available chauffeurs for booking ${bookingId.slice(0, 8)}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to broadcast dispatch offers.');
    } finally {
      setActionBookingId(null);
    }
  };

  const openAssignModal = async (b: AdminBookingItem) => {
    setError(null);
    setSuccessMsg(null);
    setAssigningBooking(b);
    try {
      const res = await getAvailableDrivers({ limit: 100, offset: 0 });
      const items = res.items || [];
      setDrivers(items);
      if (items.length > 0) {
        setSelectedDriverId((prev) =>
          prev && items.some((d) => String(d.user_id) === prev)
            ? prev
            : String(items[0].user_id)
        );
      }
    } catch {
      setDrivers([]);
    }
  };

  const handleAssignSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!assigningBooking || !selectedDriverId) return;
    setActionBookingId(assigningBooking.id);
    setError(null);
    try {
      await assignDriverToBooking(assigningBooking.id, { driver_id: Number(selectedDriverId) });
      setSuccessMsg(`Driver #${selectedDriverId} assigned to booking ${assigningBooking.id.slice(0, 8)}.`);
      setAssigningBooking(null);
      await loadBookings();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Driver assignment failed.');
    } finally {
      setActionBookingId(null);
    }
  };

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.75rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <Link to="/admin/dashboard" style={{ fontSize: '0.85rem', color: 'var(--primary)', fontWeight: 600 }}>
            ← Back to Admin Command Center
          </Link>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: '0.25rem 0 0', color: 'var(--text-main)' }}>
            Booking Management & Chauffeur Dispatch
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.25rem' }}>
            Inspect bookings across all three products, track payments & refunds, broadcast dispatch offers, or assign chauffeurs ({total} matching).
          </p>
        </div>

        <div style={{ display: 'flex', gap: '0.65rem', flexWrap: 'wrap' }}>
          <select
            aria-label="Filter by booking type"
            className="form-input"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
          >
            <option value="">All Products</option>
            <option value="SELF_DRIVE">SELF_DRIVE</option>
            <option value="DRIVER_ONLY">DRIVER_ONLY</option>
            <option value="WITH_DRIVER">WITH_DRIVER</option>
          </select>
          <select
            aria-label="Filter by status"
            className="form-input"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">All Statuses</option>
            <option value="AWAITING_PAYMENT">AWAITING_PAYMENT</option>
            <option value="CONFIRMED">CONFIRMED</option>
            <option value="IN_PROGRESS">IN_PROGRESS</option>
            <option value="COMPLETED">COMPLETED</option>
            <option value="CANCELLED">CANCELLED</option>
          </select>
          <Button variant="outline" size="sm" onClick={loadBookings} isLoading={loading}>
            Refresh
          </Button>
        </div>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
      {successMsg && (
        <div className="alert alert-success" style={{ marginBottom: '1.25rem', padding: '1rem', borderRadius: 'var(--radius-sm)' }}>
          {successMsg}
        </div>
      )}

      {loading ? (
        <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" text="Loading platform bookings..." />
        </div>
      ) : bookings.length === 0 ? (
        <div className="card" style={{ padding: '3rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          <h3 style={{ color: 'var(--text-main)' }}>No matching bookings</h3>
          <p>Adjust status or booking type filters to inspect other reservations.</p>
        </div>
      ) : (
        <div className="card" style={{ padding: '1rem', overflowX: 'auto' }}>
          <table className="table" style={{ width: '100%', fontSize: '0.85rem' }}>
            <thead>
              <tr>
                <th>Booking</th>
                <th>Product</th>
                <th>Customer</th>
                <th>Vehicle / Driver</th>
                <th>Paid / Due / Refund</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {bookings.map((b) => {
                const needsDriver = (b.booking_type === 'DRIVER_ONLY' || b.booking_type === 'WITH_DRIVER') && !b.driver_id && b.status === 'CONFIRMED';
                return (
                  <tr key={b.id}>
                    <td>
                      <div style={{ fontFamily: 'monospace', fontWeight: 700 }}>{b.id.slice(0, 8)}...</div>
                      <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                        {b.start_time ? new Date(b.start_time).toLocaleDateString('en-IN') : '—'}
                      </div>
                    </td>
                    <td><span className="badge badge-info">{b.booking_type}</span></td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{b.customer_name}</div>
                      <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{b.customer_email}</div>
                    </td>
                    <td>
                      <div>{b.car_label || 'Personal Vehicle'}</div>
                      <div style={{ fontSize: '0.75rem', color: b.driver_id ? '#166534' : 'var(--text-muted)' }}>
                        {b.driver_id
                          ? `Driver #${b.driver_id}`
                          : b.booking_type === 'SELF_DRIVE'
                          ? 'Self-Drive'
                          : 'Driver Unassigned'}
                      </div>
                    </td>
                    <td>
                      <div>Paid: <strong>₹{parseFloat(b.amount_paid).toLocaleString('en-IN')}</strong></div>
                      {parseFloat(b.amount_due) > 0 && (
                        <div style={{ fontSize: '0.75rem', color: '#be123c' }}>
                          Due: ₹{parseFloat(b.amount_due).toLocaleString('en-IN')}
                        </div>
                      )}
                      {parseFloat(b.amount_refunded) > 0 && (
                        <div style={{ fontSize: '0.75rem', color: '#0369a1' }}>
                          Refunded: ₹{parseFloat(b.amount_refunded).toLocaleString('en-IN')}
                        </div>
                      )}
                    </td>
                    <td><StatusBadge status={b.status} /></td>
                    <td>
                      <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
                        {needsDriver && (
                          <>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => handleBroadcastDispatch(b.id)}
                              isLoading={actionBookingId === b.id}
                            >
                              Dispatch
                            </Button>
                            <Button
                              variant="primary"
                              size="sm"
                              onClick={() => openAssignModal(b)}
                              disabled={actionBookingId === b.id}
                            >
                              Assign Driver
                            </Button>
                          </>
                        )}
                        <Link to={`/bookings/${b.id}`} className="btn btn-outline btn-sm">
                          Inspect
                        </Link>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {assigningBooking && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="modal-header">
              <h3>Assign Verified Chauffeur</h3>
              <button className="modal-close-btn" onClick={() => setAssigningBooking(null)}>✕</button>
            </div>
            <form onSubmit={handleAssignSubmit}>
              <p style={{ fontSize: '0.9rem', marginBottom: '1rem' }}>
                Assigning chauffeur to <strong>{assigningBooking.booking_type}</strong> booking <code>{assigningBooking.id.slice(0, 8)}</code>.
              </p>
              <div className="form-group" style={{ marginBottom: '1.25rem' }}>
                <label className="form-label" htmlFor="assign-driver-select">Select Verified Driver *</label>
                {drivers.length > 0 ? (
                  <select
                    id="assign-driver-select"
                    className="form-input"
                    value={selectedDriverId}
                    onChange={(e) => setSelectedDriverId(e.target.value)}
                    required
                  >
                    {drivers.map((d) => (
                      <option key={d.id} value={d.user_id}>
                        {d.first_name} {d.last_name} (User #{d.user_id} • {d.experience_years} yrs • {d.is_available ? 'Online' : 'Busy'})
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    id="assign-driver-select"
                    type="number"
                    className="form-input"
                    placeholder="Enter verified driver user ID"
                    value={selectedDriverId}
                    onChange={(e) => setSelectedDriverId(e.target.value)}
                    required
                  />
                )}
              </div>
              <div className="modal-actions">
                <Button type="button" variant="outline" onClick={() => setAssigningBooking(null)}>Cancel</Button>
                <Button type="submit" variant="primary" isLoading={actionBookingId === assigningBooking.id}>
                  Confirm Assignment
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

export default AdminBookingsPage;
