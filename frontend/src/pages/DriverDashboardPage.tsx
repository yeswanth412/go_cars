import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  getDriverProfileMe,
  updateDriverAvailability,
  getDriverOffers,
  acceptDriverOffer,
  rejectDriverOffer,
  getAssignedBookings,
  getAvailableBookings,
  claimBooking,
  getDriverEarnings,
} from '../api/drivers';
import type { DriverProfile, DriverAvailableBookingItem } from '../types/driver';
import type { DispatchOffer } from '../types/dispatch';
import type { BookingDetail } from '../types/bookings';
import type { DriverEarningsSummaryResponse } from '../types/earnings';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import StatusBadge from '../components/common/StatusBadge';
import {
  DriverIcon,
  AlertCircleIcon,
  ClockIcon,
  ArrowRightIcon,
  CarIcon,
} from '../components/common/Icons';

export const DriverDashboardPage: React.FC = () => {
  const navigate = useNavigate();

  const [profile, setProfile] = useState<DriverProfile | null>(null);
  const [offers, setOffers] = useState<DispatchOffer[]>([]);
  const [availableRides, setAvailableRides] = useState<DriverAvailableBookingItem[]>([]);
  const [assignedTrips, setAssignedTrips] = useState<BookingDetail[]>([]);
  const [earnings, setEarnings] = useState<DriverEarningsSummaryResponse | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [togglingAvailability, setTogglingAvailability] = useState<boolean>(false);
  const [processingOfferId, setProcessingOfferId] = useState<string | null>(null);
  const [claimingId, setClaimingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  useEffect(() => {
    loadDashboard();
  }, []);

  async function loadDashboard() {
    setLoading(true);
    setError(null);
    try {
      const prof = await getDriverProfileMe();
      setProfile(prof);

      const [offersData, availData, tripsData, earningsData] = await Promise.all([
        getDriverOffers().catch(() => []),
        prof.is_verified ? getAvailableBookings(20, 0).catch(() => ({ items: [], total: 0 })) : Promise.resolve({ items: [], total: 0 }),
        getAssignedBookings().catch(() => []),
        getDriverEarnings().catch(() => null),
      ]);
      setOffers(offersData);
      setAvailableRides(availData.items || []);
      setAssignedTrips(tripsData);
      setEarnings(earningsData);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load driver dashboard.');
    } finally {
      setLoading(false);
    }
  }

  const handleClaimRide = async (bookingId: string) => {
    setClaimingId(bookingId);
    setError(null);
    try {
      const booked = await claimBooking(bookingId);
      setAvailableRides(availableRides.filter((r) => r.id !== bookingId));
      setAssignedTrips([booked, ...assignedTrips]);
      setSuccessMsg('Ride claimed successfully! Open Execute Trip to begin.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to claim ride.');
    } finally {
      setClaimingId(null);
    }
  };

  const handleToggleAvailability = async () => {
    if (!profile) return;
    setTogglingAvailability(true);
    setError(null);
    try {
      const updated = await updateDriverAvailability({ is_available: !profile.is_available });
      setProfile(updated);
      setSuccessMsg(`Status updated: You are now ${updated.is_available ? 'ONLINE & Available for dispatch offers' : 'OFFLINE'}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update availability.');
    } finally {
      setTogglingAvailability(false);
    }
  };

  const handleAcceptOffer = async (offerId: string) => {
    setProcessingOfferId(offerId);
    setError(null);
    try {
      const booked = await acceptDriverOffer(offerId);
      setOffers(offers.filter((o) => o.id !== offerId));
      setAssignedTrips([booked, ...assignedTrips]);
      setSuccessMsg('Dispatch offer accepted! Trip assigned to you.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to accept dispatch offer.');
    } finally {
      setProcessingOfferId(null);
    }
  };

  const handleRejectOffer = async (offerId: string) => {
    setProcessingOfferId(offerId);
    setError(null);
    try {
      await rejectDriverOffer(offerId);
      setOffers(offers.filter((o) => o.id !== offerId));
      setSuccessMsg('Dispatch offer declined.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to reject offer.');
    } finally {
      setProcessingOfferId(null);
    }
  };

  if (loading) {
    return (
      <div className="container" style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner size="lg" text="Loading chauffeur portal..." />
      </div>
    );
  }

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      {/* Header */}
      <div className="dashboard-header" style={{ marginBottom: '2rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>
            Chauffeur & Driver Portal
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.35rem' }}>
            Manage your on-duty availability, accept dispatch broadcast offers, and execute trips.
          </p>
        </div>

        {/* Availability Toggle Switch */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
          <div
            style={{
              padding: '0.65rem 1.25rem',
              borderRadius: 'var(--radius-full)',
              backgroundColor: profile?.is_available ? 'rgba(22, 163, 74, 0.1)' : 'rgba(100, 116, 139, 0.1)',
              border: `1.5px solid ${profile?.is_available ? '#16a34a' : 'var(--border-color)'}`,
              display: 'flex',
              alignItems: 'center',
              gap: '0.75rem',
            }}
          >
            <span
              style={{
                width: '10px',
                height: '10px',
                borderRadius: '50%',
                backgroundColor: profile?.is_available ? '#16a34a' : '#64748b',
              }}
            />
            <span style={{ fontWeight: 700, fontSize: '0.9rem', color: profile?.is_available ? '#166534' : 'var(--text-muted)' }}>
              {profile?.is_available ? 'ONLINE (READY FOR TRIPS)' : 'OFFLINE'}
            </span>
            <Button
              variant={profile?.is_available ? 'outline' : 'primary'}
              size="sm"
              onClick={handleToggleAvailability}
              isLoading={togglingAvailability}
            >
              {profile?.is_available ? 'Go Offline' : 'Go Online'}
            </Button>
          </div>
        </div>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
      {successMsg && (
        <div className="alert alert-success" style={{ marginBottom: '1.5rem', padding: '1rem', borderRadius: 'var(--radius-sm)' }}>
          {successMsg}
        </div>
      )}

      {/* Verification Notice */}
      {profile && !profile.is_verified && (
        <div
          className="alert alert-warning"
          style={{
            marginBottom: '2rem',
            padding: '1rem 1.25rem',
            borderRadius: 'var(--radius-sm)',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '1rem',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
            <AlertCircleIcon size={24} color="#d97706" />
            <div>
              <strong>Commercial Driving License Verification In Progress</strong>
              <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                Your commercial badge and license ({profile.license_number}) are currently under administrator review.
              </div>
            </div>
          </div>
          <Link to="/driver/profile" className="btn btn-warning btn-sm">
            View License Details
          </Link>
        </div>
      )}

      {/* Quick KPIs */}
      <div
        className="kpi-grid"
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
          gap: '1.25rem',
          marginBottom: '2.5rem',
        }}
      >
        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Active Dispatch Offers
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: offers.length > 0 ? '#16a34a' : 'var(--text-main)' }}>
            {offers.length}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Awaiting your response
          </span>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Assigned Active Trips
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: '#0284c7' }}>
            {assignedTrips.filter((t) => t.status === 'CONFIRMED' || t.status === 'IN_PROGRESS').length}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Ready for execution
          </span>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Driver Net Earnings
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: 'var(--primary)' }}>
            ₹{parseFloat(earnings?.net_driver_entitlement || '0').toLocaleString('en-IN')}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Total earned to date
          </span>
        </div>

        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>
            Pending Payable Disbursement
          </span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: '#16a34a' }}>
            ₹{parseFloat(earnings?.remaining_payable_amount || '0').toLocaleString('en-IN')}
          </div>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Scheduled for bank transfer
          </span>
        </div>
      </div>

      {/* Dispatch Offers Broadcast Section */}
      <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem', border: offers.length > 0 ? '1.5px solid #16a34a' : '1px solid var(--border-color)' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem' }}>
          <div>
            <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0, color: 'var(--text-main)', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <span>🔔 Incoming Dispatch Offers</span>
              {offers.length > 0 && <span className="badge badge-success">{offers.length} New</span>}
            </h2>
            <p style={{ margin: '0.25rem 0 0', fontSize: '0.85rem', color: 'var(--text-muted)' }}>
              Broadcast offers from customers requesting a driver or chauffeur service.
            </p>
          </div>
        </div>

        {offers.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '2rem 1rem', color: 'var(--text-muted)' }}>
            <ClockIcon size={36} color="var(--border-color)" />
            <p style={{ marginTop: '0.5rem', fontSize: '0.95rem' }}>No pending dispatch offers right now.</p>
            <span style={{ fontSize: '0.8rem' }}>Ensure your status is set to ONLINE to receive incoming trip notifications.</span>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            {offers.map((offer) => (
              <div
                key={offer.id}
                style={{
                  padding: '1.25rem',
                  border: '1.5px solid rgba(22, 163, 74, 0.3)',
                  backgroundColor: 'rgba(22, 163, 74, 0.04)',
                  borderRadius: 'var(--radius-sm)',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: '1rem',
                }}
              >
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.4rem' }}>
                    <span className="badge badge-info">{offer.booking_type || 'DRIVER_SERVICE'}</span>
                    <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                      Offer ID: {offer.id.slice(0, 8)}...
                    </span>
                  </div>
                  <div style={{ fontWeight: 700, fontSize: '1.05rem', color: 'var(--text-main)', marginBottom: '0.25rem' }}>
                    Pickup: {offer.pickup_location || 'Customer Location'} → Dropoff: {offer.dropoff_location || 'Designated Dropoff'}
                  </div>
                  <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                    Schedule: {offer.start_time ? new Date(offer.start_time).toLocaleString() : 'Immediate'}
                    {offer.driver_charge && (
                      <span style={{ marginLeft: '1rem', color: '#16a34a', fontWeight: 700 }}>
                        Earning: ₹{parseFloat(offer.driver_charge).toLocaleString('en-IN')}
                      </span>
                    )}
                  </div>
                </div>

                <div style={{ display: 'flex', gap: '0.75rem' }}>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => handleRejectOffer(offer.id)}
                    disabled={processingOfferId === offer.id}
                  >
                    Decline
                  </Button>
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => handleAcceptOffer(offer.id)}
                    isLoading={processingOfferId === offer.id}
                    style={{ backgroundColor: '#16a34a' }}
                  >
                    Accept Trip
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Available Unassigned Rides to Claim */}
      {profile?.is_verified && (
        <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
            <div>
              <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0, color: 'var(--text-main)' }}>
                Available Open Rides ({availableRides.length})
              </h2>
              <p style={{ margin: '0.2rem 0 0', fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                Confirmed DRIVER_ONLY and WITH_DRIVER bookings ready to claim.
              </p>
            </div>
            <Button variant="outline" size="sm" onClick={loadDashboard}>
              Refresh
            </Button>
          </div>
          {availableRides.length === 0 ? (
            <p style={{ margin: 0, fontSize: '0.9rem', color: 'var(--text-muted)' }}>
              No unassigned rides available right now.
            </p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
              {availableRides.map((ride) => (
                <div
                  key={ride.id}
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    flexWrap: 'wrap',
                    gap: '1rem',
                    padding: '1rem',
                    border: '1px solid var(--border-color)',
                    borderRadius: 'var(--radius-sm)',
                  }}
                >
                  <div>
                    <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', marginBottom: '0.25rem' }}>
                      <span className="badge badge-info">{ride.booking_type}</span>
                      <strong style={{ color: 'var(--text-main)' }}>
                        {ride.car ? `${ride.car.year} ${ride.car.make} ${ride.car.model}` : 'Customer Personal Vehicle'}
                      </strong>
                    </div>
                    <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                      {ride.pickup_location} → {ride.dropoff_location} • {new Date(ride.start_time).toLocaleString()}
                    </div>
                  </div>
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => handleClaimRide(ride.id)}
                    isLoading={claimingId === ride.id}
                    style={{ backgroundColor: '#16a34a' }}
                  >
                    Claim Ride
                  </Button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Assigned Trips Section */}
      <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem' }}>
          <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0, color: 'var(--text-main)' }}>
            Your Assigned Trips
          </h2>
          <Link to="/driver/earnings" style={{ fontSize: '0.9rem', color: 'var(--primary)', fontWeight: 600 }}>
            View Driver Earnings Ledger →
          </Link>
        </div>

        {assignedTrips.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '2rem 1rem', color: 'var(--text-muted)' }}>
            <DriverIcon size={40} color="var(--border-color)" />
            <p style={{ marginTop: '0.75rem' }}>No trips currently assigned.</p>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            {assignedTrips.map((trip) => (
              <div
                key={trip.id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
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
                      width: '44px',
                      height: '44px',
                      borderRadius: 'var(--radius-sm)',
                      backgroundColor: 'var(--bg-secondary)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <CarIcon size={24} color="var(--primary)" />
                  </div>
                  <div>
                    <div style={{ fontWeight: 700, color: 'var(--text-main)' }}>
                      {trip.car ? `${trip.car.year} ${trip.car.make} ${trip.car.model}` : 'Customer Personal Vehicle'}
                    </div>
                    <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                      {trip.pickup_location} → {trip.dropoff_location}
                    </div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
                      Start: {new Date(trip.start_time).toLocaleString()}
                    </div>
                  </div>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
                  <StatusBadge status={trip.status} />
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => navigate(`/driver/trips/${trip.id}`)}
                  >
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                      <span>Execute Trip</span>
                      <ArrowRightIcon size={14} />
                    </span>
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export default DriverDashboardPage;
