import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { getCustomerProfile, getCustomerBookings } from '../api/customer';
import type { CustomerProfile } from '../types/customer';
import type { BookingListItem } from '../types/bookings';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import StatusBadge from '../components/common/StatusBadge';
import {
  CarIcon,
  DriverIcon,
  ShieldCheckIcon,
  AlertCircleIcon,
  UserIcon,
  ArrowRightIcon,
  PhoneIcon,
} from '../components/common/Icons';

export const CustomerDashboardPage: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [profile, setProfile] = useState<CustomerProfile | null>(null);
  const [bookings, setBookings] = useState<BookingListItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function loadData() {
      setLoading(true);
      setError(null);
      try {
        const [profData, bookingsData] = await Promise.all([
          getCustomerProfile(),
          getCustomerBookings(undefined, 5, 0),
        ]);
        setProfile(profData);
        setBookings(bookingsData.items || []);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load customer dashboard data.');
      } finally {
        setLoading(false);
      }
    }
    loadData();
  }, []);

  if (loading) {
    return (
      <div className="container" style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner size="lg" text="Loading your dashboard..." />
      </div>
    );
  }

  const isKycVerified = profile?.onboarding_status?.is_verified ?? user?.onboarding_status?.is_verified ?? false;
  const activeBookings = bookings.filter((b) => b.status === 'CONFIRMED' || b.status === 'IN_PROGRESS');

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      {/* Welcome Header */}
      <div className="dashboard-header" style={{ marginBottom: '2rem' }}>
        <div>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 700, margin: 0, color: 'var(--text-main)' }}>
            Welcome back, {profile?.first_name || user?.first_name || 'Traveler'}!
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.35rem' }}>
            Manage your rides, explore verified self-drive cars, or book an executive chauffeur.
          </p>
        </div>
        <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', marginTop: '1rem' }}>
          <Link to="/cars" className="btn btn-primary btn-sm">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
              <CarIcon size={16} />
              <span>Browse Fleet</span>
            </span>
          </Link>
          <Link to="/drivers" className="btn btn-secondary btn-sm">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
              <DriverIcon size={16} />
              <span>Hire Chauffeur</span>
            </span>
          </Link>
          <Link to="/customer/support" className="btn btn-outline btn-sm">
            Support & Help
          </Link>
        </div>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

      {/* KYC Alert if unverified */}
      {!isKycVerified && (
        <div
          className="alert alert-warning"
          style={{
            marginBottom: '2rem',
            padding: '1rem 1.25rem',
            borderRadius: 'var(--radius-md)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '1rem',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
            <AlertCircleIcon size={24} color="#d97706" />
            <div>
              <strong style={{ display: 'block', color: 'var(--text-main)' }}>
                Driving License Verification Required for Self-Drive
              </strong>
              <span style={{ fontSize: '0.875rem', color: 'var(--text-muted)' }}>
                To unlock self-drive car rentals, complete your one-time digital driving license KYC verification.
              </span>
            </div>
          </div>
          <Link to="/customer/verification" className="btn btn-warning btn-sm">
            Verify License Now
          </Link>
        </div>
      )}

      {/* KPI Cards Grid */}
      <div
        className="kpi-grid"
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
          gap: '1.25rem',
          marginBottom: '2.5rem',
        }}
      >
        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Total Bookings
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: 'var(--primary)' }}>
            {bookings.length}
          </div>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Active / Upcoming Trips
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: '#16a34a' }}>
            {activeBookings.length}
          </div>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            License Verification
          </span>
          <div style={{ marginTop: '0.5rem' }}>
            {isKycVerified ? (
              <span className="badge badge-success" style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
                <ShieldCheckIcon size={14} /> Approved
              </span>
            ) : profile?.onboarding_status?.verification_status === 'SUBMITTED' ? (
              <span className="badge badge-warning">Under Review</span>
            ) : (
              <span className="badge badge-secondary">Pending KYC</span>
            )}
          </div>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Emergency Contact
          </span>
          <div style={{ marginTop: '0.5rem', fontSize: '0.9rem', color: 'var(--text-main)' }}>
            {profile?.emergency_contact_phone ? (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', color: '#16a34a' }}>
                <ShieldCheckIcon size={14} /> Registered
              </span>
            ) : (
              <Link to="/customer/profile" style={{ fontSize: '0.85rem', color: 'var(--primary)', fontWeight: 600 }}>
                + Add Emergency Contact
              </Link>
            )}
          </div>
        </div>
      </div>

      {/* Main Sections */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: '2rem' }}>
        {/* Active & Recent Bookings */}
        <div className="card" style={{ padding: '1.5rem' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem' }}>
            <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0, color: 'var(--text-main)' }}>
              Recent Bookings & Trips
            </h2>
            <Link to="/bookings" style={{ fontSize: '0.9rem', color: 'var(--primary)', fontWeight: 600 }}>
              View All ({bookings.length})
            </Link>
          </div>

          {bookings.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '2rem 1rem', color: 'var(--text-muted)' }}>
              <CarIcon size={40} color="var(--border-color)" />
              <p style={{ marginTop: '0.75rem', fontSize: '1rem' }}>No bookings found yet.</p>
              <Link to="/cars" className="btn btn-primary btn-sm" style={{ marginTop: '0.5rem' }}>
                Explore Available Cars
              </Link>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {bookings.map((booking) => (
                <div
                  key={booking.id}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '1rem',
                    border: '1px solid var(--border-color)',
                    borderRadius: 'var(--radius-sm)',
                    flexWrap: 'wrap',
                    gap: '1rem',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
                    <div
                      style={{
                        width: '42px',
                        height: '42px',
                        borderRadius: 'var(--radius-sm)',
                        backgroundColor: 'var(--bg-secondary)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                      }}
                    >
                      {booking.booking_type === 'DRIVER_ONLY' ? (
                        <DriverIcon size={22} color="var(--primary)" />
                      ) : (
                        <CarIcon size={22} color="var(--primary)" />
                      )}
                    </div>
                    <div>
                      <div style={{ fontWeight: 600, color: 'var(--text-main)' }}>
                        {booking.car
                          ? `${booking.car.year} ${booking.car.make} ${booking.car.model}`
                          : booking.booking_type === 'DRIVER_ONLY'
                          ? 'Chauffeur Booking'
                          : 'Vehicle Reservation'}
                      </div>
                      <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                        {new Date(booking.start_time).toLocaleDateString()} — {booking.pickup_location}
                      </div>
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
                    <StatusBadge status={booking.status} />
                    <span style={{ fontWeight: 600, fontSize: '0.95rem' }}>
                      ₹{parseFloat(booking.customer_obligation_amount || '0').toLocaleString('en-IN')}
                    </span>
                    <button
                      type="button"
                      onClick={() => navigate(`/bookings/${booking.id}`)}
                      className="btn btn-outline btn-sm"
                      style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}
                    >
                      <span>Details</span>
                      <ArrowRightIcon size={14} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Profile & Support Summary */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '1.5rem' }}>
          <div className="card" style={{ padding: '1.5rem' }}>
            <h3 style={{ fontSize: '1.1rem', fontWeight: 600, margin: '0 0 1rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <UserIcon size={18} color="var(--primary)" /> Profile & Safety
            </h3>
            <p style={{ fontSize: '0.9rem', color: 'var(--text-muted)', marginBottom: '0.75rem' }}>
              <strong>Name:</strong> {profile?.first_name} {profile?.last_name}
            </p>
            <p style={{ fontSize: '0.9rem', color: 'var(--text-muted)', marginBottom: '0.75rem' }}>
              <strong>Phone:</strong> {profile?.phone || 'Not provided'}
            </p>
            <p style={{ fontSize: '0.9rem', color: 'var(--text-muted)', marginBottom: '1.25rem' }}>
              <strong>Emergency Contact:</strong>{' '}
              {profile?.emergency_contact_name
                ? `${profile.emergency_contact_name} (${profile.emergency_contact_phone})`
                : 'Not configured'}
            </p>
            <Link to="/customer/profile" className="btn btn-outline btn-sm">
              Manage Profile & Contacts
            </Link>
          </div>

          <div className="card" style={{ padding: '1.5rem' }}>
            <h3 style={{ fontSize: '1.1rem', fontWeight: 600, margin: '0 0 1rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <PhoneIcon size={18} color="var(--primary)" /> 24/7 Roadside & Trip Support
            </h3>
            <p style={{ fontSize: '0.9rem', color: 'var(--text-muted)', marginBottom: '1.25rem' }}>
              Need help with a trip, vehicle condition dispute, or payment issue? Our customer care team is available 24/7.
            </p>
            <div style={{ display: 'flex', gap: '0.75rem' }}>
              <Link to="/customer/support" className="btn btn-primary btn-sm">
                Open Support Tickets
              </Link>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default CustomerDashboardPage;
