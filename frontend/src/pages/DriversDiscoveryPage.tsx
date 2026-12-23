import React, { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { getAvailableDrivers } from '../api/customer';
import type { CustomerDriverItem } from '../types/customer';
import { loadBookingIntent } from '../utils/bookingIntent';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import { DriverIcon, ShieldCheckIcon, StarIcon, SearchIcon } from '../components/common/Icons';
import Modal from '../components/common/Modal';
import BookingCreateForm from '../components/booking/BookingCreateForm';

export const DriversDiscoveryPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const savedIntent = loadBookingIntent();
  const intentCity = searchParams.get('city') ?? (savedIntent?.purpose === 'DRIVER_ONLY' ? savedIntent.pickupCity : '');
  const intentVehicle =
    searchParams.get('vehicle') ?? (savedIntent?.purpose === 'DRIVER_ONLY' ? savedIntent.ownVehicleDetails : '');
  const intentStartTime =
    searchParams.get('startTime') ?? (savedIntent?.purpose === 'DRIVER_ONLY' ? savedIntent.startTime : '');

  const [drivers, setDrivers] = useState<CustomerDriverItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState<string>('');
  const [minExperience, setMinExperience] = useState<number>(0);
  const [selectedDriver, setSelectedDriver] = useState<CustomerDriverItem | null>(null);
  const [bookingModalOpen, setBookingModalOpen] = useState<boolean>(false);

  useEffect(() => {
    async function fetchDrivers() {
      setLoading(true);
      setError(null);
      try {
        const data = await getAvailableDrivers({ limit: 50, offset: 0 });
        setDrivers(data.items || []);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to fetch available drivers.');
      } finally {
        setLoading(false);
      }
    }
    fetchDrivers();
  }, []);

  const filteredDrivers = drivers.filter((driver) => {
    const fullName = `${driver.first_name} ${driver.last_name}`.toLowerCase();
    const matchesSearch = fullName.includes(searchQuery.toLowerCase());
    const matchesExp = driver.experience_years >= minExperience;
    return matchesSearch && matchesExp;
  });

  const handleHireClick = (driver: CustomerDriverItem) => {
    setSelectedDriver(driver);
    setBookingModalOpen(true);
  };

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      {/* Page Header */}
      <div style={{ textAlign: 'center', maxWidth: '750px', margin: '0 auto 2.5rem' }}>
        <div
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '0.4rem',
            padding: '0.35rem 0.85rem',
            backgroundColor: 'rgba(225, 29, 72, 0.08)',
            color: 'var(--primary)',
            borderRadius: 'var(--radius-full)',
            fontSize: '0.85rem',
            fontWeight: 600,
            marginBottom: '0.75rem',
          }}
        >
          <ShieldCheckIcon size={16} /> Verified Executive Chauffeurs
        </div>
        <h1 style={{ fontSize: '2.25rem', fontWeight: 800, color: 'var(--text-main)', margin: '0 0 0.75rem' }}>
          Hire a Professional Driver
        </h1>
        <p style={{ color: 'var(--text-muted)', fontSize: '1.05rem', lineHeight: 1.6 }}>
          Whether you need a driver for your personal car or a chauffeur-driven experience, all GoCars drivers are
          background-verified, experienced, and rated by customers.
        </p>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

      {(intentCity || intentVehicle || intentStartTime) && (
        <div
          className="card"
          data-testid="driver-only-intent-banner"
          style={{
            padding: '1rem 1.25rem',
            marginBottom: '1.25rem',
            backgroundColor: '#fef2f2',
            border: '1px solid #fecdd3',
            display: 'flex',
            flexWrap: 'wrap',
            gap: '0.75rem 1.5rem',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div>
            <div style={{ fontSize: '0.78rem', fontWeight: 700, color: 'var(--primary)', textTransform: 'uppercase' }}>
              Selected Purpose: Only Driver (Chauffeur for Your Vehicle)
            </div>
            <div style={{ fontSize: '0.9rem', color: 'var(--text-main)', marginTop: '0.2rem' }}>
              {intentCity ? `Pickup Area: ${intentCity}` : 'City: Flexible'}
              {intentVehicle ? ` • Personal Car: ${intentVehicle}` : ''}
              {intentStartTime ? ` • Scheduled: ${intentStartTime.replace('T', ' ')}` : ''}
            </div>
          </div>
          <span className="status-badge status-badge-info status-badge-sm">Pre-filled for Booking</span>
        </div>
      )}

      {/* Filter and Search Bar */}
      <div
        className="card"
        style={{
          padding: '1.25rem',
          marginBottom: '2rem',
          display: 'flex',
          gap: '1rem',
          alignItems: 'center',
          flexWrap: 'wrap',
        }}
      >
        <div style={{ flex: 1, minWidth: '220px', position: 'relative' }}>
          <input
            type="text"
            className="form-input"
            placeholder="Search chauffeurs by name..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            style={{ width: '100%', paddingLeft: '2.25rem' }}
          />
          <span style={{ position: 'absolute', left: '0.75rem', top: '50%', transform: 'translateY(-50%)', color: 'var(--text-muted)' }}>
            <SearchIcon size={16} />
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <label htmlFor="min-exp-select" style={{ fontSize: '0.875rem', color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>
            Experience:
          </label>
          <select
            id="min-exp-select"
            className="form-input"
            value={minExperience}
            onChange={(e) => setMinExperience(Number(e.target.value))}
            style={{ minWidth: '140px' }}
          >
            <option value={0}>Any Experience</option>
            <option value={2}>2+ Years</option>
            <option value={5}>5+ Years</option>
            <option value={8}>8+ Years</option>
          </select>
        </div>
      </div>

      {/* Drivers List */}
      {loading ? (
        <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" text="Loading verified chauffeurs..." />
        </div>
      ) : filteredDrivers.length === 0 ? (
        <div className="card" style={{ padding: '3rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          <DriverIcon size={48} color="var(--border-color)" />
          <h3 style={{ marginTop: '1rem', color: 'var(--text-main)' }}>No chauffeurs found</h3>
          <p>Try adjusting your search criteria or experience filter.</p>
        </div>
      ) : (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
            gap: '1.5rem',
          }}
        >
          {filteredDrivers.map((driver) => (
            <div
              key={driver.id}
              className="card"
              style={{
                padding: '1.5rem',
                display: 'flex',
                flexDirection: 'column',
                justifyContent: 'space-between',
                transition: 'transform 0.2s, box-shadow 0.2s',
              }}
            >
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1rem' }}>
                  <div
                    style={{
                      width: '48px',
                      height: '48px',
                      borderRadius: '50%',
                      backgroundColor: 'rgba(225, 29, 72, 0.1)',
                      color: 'var(--primary)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <DriverIcon size={24} />
                  </div>
                  <span
                    className={`badge ${driver.is_available ? 'badge-success' : 'badge-secondary'}`}
                    style={{ fontSize: '0.75rem' }}
                  >
                    {driver.is_available ? 'Available' : 'On Trip'}
                  </span>
                </div>

                <h3 style={{ fontSize: '1.15rem', fontWeight: 700, margin: '0 0 0.35rem', color: 'var(--text-main)' }}>
                  {driver.first_name} {driver.last_name}
                </h3>

                <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '1rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.25rem', color: '#f59e0b', fontSize: '0.9rem', fontWeight: 600 }}>
                    <StarIcon size={16} />
                    <span>{typeof driver.rating === 'number' ? driver.rating.toFixed(1) : driver.rating}</span>
                  </div>
                  <span style={{ color: 'var(--border-color)' }}>•</span>
                  <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                    {driver.experience_years} years experience
                  </span>
                </div>

                <div
                  style={{
                    backgroundColor: 'var(--bg-secondary)',
                    padding: '0.75rem',
                    borderRadius: 'var(--radius-sm)',
                    fontSize: '0.85rem',
                    color: 'var(--text-muted)',
                    marginBottom: '1.25rem',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', color: 'var(--text-main)', fontWeight: 500 }}>
                    <ShieldCheckIcon size={14} color="#16a34a" /> Identity & License Verified
                  </div>
                  <div style={{ marginTop: '0.25rem' }}>
                    Available for city commutes, airport transfers & highway trips.
                  </div>
                </div>
              </div>

              <Button
                variant="primary"
                onClick={() => handleHireClick(driver)}
                disabled={!driver.is_available}
                style={{ width: '100%' }}
              >
                Hire Chauffeur
              </Button>
            </div>
          ))}
        </div>
      )}

      {/* Driver-Only Booking Modal */}
      {bookingModalOpen && (
        <Modal
          isOpen={bookingModalOpen}
          onClose={() => setBookingModalOpen(false)}
          title={`Book Chauffeur Service ${selectedDriver ? `(${selectedDriver.first_name})` : ''}`}
        >
          <div style={{ padding: '0.5rem 0' }}>
            <BookingCreateForm
              carId=""
              isVehicleAvailable={true}
              locationCity={intentCity || 'Local City'}
              defaultBookingType="DRIVER_ONLY"
              preferredDriver={selectedDriver}
              externalStartTime={intentStartTime || undefined}
              defaultPickupLocation={
                [intentCity, intentVehicle ? `Car: ${intentVehicle}` : ''].filter(Boolean).join(' — ') || undefined
              }
            />
          </div>
        </Modal>
      )}
    </div>
  );
};

export default DriversDiscoveryPage;
