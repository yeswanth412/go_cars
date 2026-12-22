import React, { useEffect, useState } from 'react';
import {
  getDriverProfileMe,
  createDriverProfile,
  updateDriverAvailability,
  getAvailableBookings,
  claimBooking,
  getAssignedBookings,
  getDriverEarnings,
} from '../api/drivers';
import { startTrip, completeTrip } from '../api/trips';
import { uploadDocument } from '../api/documents';
import type { DriverProfile, DriverProfileCreateData, DriverAvailableBookingItem } from '../types/driver';
import type { BookingDetail } from '../types/bookings';
import type { DriverEarningsSummaryResponse } from '../types/earnings';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';
import LoadingSpinner from '../components/common/LoadingSpinner';

export const DriverProfilePage: React.FC = () => {
  const [profile, setProfile] = useState<DriverProfile | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isToggling, setIsToggling] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  // Tab navigation
  const [activeTab, setActiveTab] = useState<'available' | 'assigned' | 'credentials' | 'earnings'>('available');

  // Earnings state
  const [earningsData, setEarningsData] = useState<DriverEarningsSummaryResponse | null>(null);
  const [isLoadingEarnings, setIsLoadingEarnings] = useState<boolean>(false);
  const [earningsError, setEarningsError] = useState<string | null>(null);

  // Available & Assigned Bookings state
  const [availableBookings, setAvailableBookings] = useState<DriverAvailableBookingItem[]>([]);
  const [assignedBookings, setAssignedBookings] = useState<BookingDetail[]>([]);
  const [isLoadingBookings, setIsLoadingBookings] = useState<boolean>(false);
  const [claimingId, setClaimingId] = useState<string | null>(null);
  const [operatingTripId, setOperatingTripId] = useState<string | null>(null);
  const [claimError, setClaimError] = useState<string | null>(null);

  // Onboarding form state
  const [licenseNumber, setLicenseNumber] = useState<string>('');
  const [licenseExpiryDate, setLicenseExpiryDate] = useState<string>('');
  const [experienceYears, setExperienceYears] = useState<number>(3);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [onboardingError, setOnboardingError] = useState<string | null>(null);
  const [docType, setDocType] = useState<string>('DRIVER_LICENSE');
  const [docFile, setDocFile] = useState<File | null>(null);
  const [uploadingDoc, setUploadingDoc] = useState<boolean>(false);
  const [uploadedDocRef, setUploadedDocRef] = useState<string | null>(null);

  const handleDriverDocUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!docFile) {
      setErrorMessage('Please select a PDF, PNG, or JPEG file (max 5 MB).');
      return;
    }
    setUploadingDoc(true);
    setErrorMessage(null);
    try {
      const uploaded = await uploadDocument(docFile, docType);
      setUploadedDocRef(`${uploaded.original_filename} (ID: ${uploaded.id.slice(0, 8)}...)`);
      setDocFile(null);
      setSuccessMessage('Driver compliance document uploaded securely for administrative review.');
    } catch (err: unknown) {
      setErrorMessage(err instanceof Error ? err.message : 'Document upload failed.');
    } finally {
      setUploadingDoc(false);
    }
  };

  const fetchProfile = async () => {
    setIsLoading(true);
    setErrorMessage(null);
    try {
      const data = await getDriverProfileMe();
      setProfile(data);
      if (data.is_verified && data.is_available) {
        await loadBookingsData();
      } else if (data.is_verified) {
        // Can still fetch assigned bookings even if currently offline
        await loadAssignedOnly();
      }
    } catch (err: any) {
      if (err.message?.toLowerCase().includes('not found') || err.message?.includes('404')) {
        setProfile(null);
      } else {
        setErrorMessage(err.message || 'Failed to retrieve chauffeur profile.');
      }
    } finally {
      setIsLoading(false);
    }
  };

  const loadBookingsData = async () => {
    setIsLoadingBookings(true);
    try {
      const [availableRes, assignedRes] = await Promise.all([
        getAvailableBookings().catch(() => ({ items: [], total: 0, limit: 20, offset: 0 })),
        getAssignedBookings().catch(() => []),
      ]);
      setAvailableBookings(availableRes.items || []);
      setAssignedBookings(assignedRes || []);
    } catch {
      // Handled individually
    } finally {
      setIsLoadingBookings(false);
    }
  };

  const loadAssignedOnly = async () => {
    setIsLoadingBookings(true);
    try {
      const assignedRes = await getAssignedBookings();
      setAssignedBookings(assignedRes || []);
    } catch {
      // Ignored
    } finally {
      setIsLoadingBookings(false);
    }
  };

  useEffect(() => {
    fetchProfile();
  }, []);

  const fetchEarnings = async () => {
    setIsLoadingEarnings(true);
    setEarningsError(null);
    try {
      const data = await getDriverEarnings();
      setEarningsData(data);
    } catch (err: any) {
      setEarningsError(err.message || 'Failed to load chauffeur earnings and settlement history.');
    } finally {
      setIsLoadingEarnings(false);
    }
  };

  useEffect(() => {
    if (activeTab === 'earnings') {
      fetchEarnings();
    }
  }, [activeTab]);

  const handleCreateProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setOnboardingError(null);

    if (!licenseNumber.trim() || !licenseExpiryDate) {
      setOnboardingError('Please provide both license number and expiry date.');
      return;
    }

    if (experienceYears < 0) {
      setOnboardingError('Experience years cannot be negative.');
      return;
    }

    const payload: DriverProfileCreateData = {
      license_number: licenseNumber.trim().toUpperCase(),
      license_expiry_date: licenseExpiryDate,
      experience_years: Number(experienceYears),
    };

    setIsSubmitting(true);
    try {
      const created = await createDriverProfile(payload);
      setProfile(created);
      setSuccessMessage('Chauffeur onboarding profile submitted successfully!');
    } catch (err: any) {
      setOnboardingError(err.message || 'Failed to submit driver profile. Please verify your details.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleToggleAvailability = async () => {
    if (!profile) return;
    setIsToggling(true);
    setErrorMessage(null);
    setSuccessMessage(null);

    try {
      const updated = await updateDriverAvailability({ is_available: !profile.is_available });
      setProfile(updated);
      setSuccessMessage(
        updated.is_available
          ? 'You are now marked AVAILABLE for trip assignments.'
          : 'You are now marked UNAVAILABLE (offline).'
      );
      if (updated.is_available && updated.is_verified) {
        await loadBookingsData();
      }
    } catch (err: any) {
      setErrorMessage(err.message || 'Failed to update availability status.');
    } finally {
      setIsToggling(false);
    }
  };

  const handleClaimBooking = async (bookingId: string) => {
    setClaimingId(bookingId);
    setClaimError(null);
    setSuccessMessage(null);

    try {
      await claimBooking(bookingId);
      setSuccessMessage('Booking claimed successfully! It has been added to your assigned schedule.');
      await loadBookingsData();
      setActiveTab('assigned');
    } catch (err: any) {
      const msg = err.response?.data?.detail || err.message || '';
      if (err.response?.status === 409 || msg.toLowerCase().includes('already been claimed') || msg.toLowerCase().includes('conflicting')) {
        setClaimError(msg || 'This booking was already claimed by another driver or has a schedule conflict.');
      } else {
        setClaimError(msg || 'Failed to claim booking. Please try again.');
      }
      await loadBookingsData();
    } finally {
      setClaimingId(null);
    }
  };

  const handleStartTrip = async (bookingId: string) => {
    setOperatingTripId(bookingId);
    setErrorMessage(null);
    setSuccessMessage(null);

    try {
      await startTrip(bookingId);
      setSuccessMessage('Trip started successfully! Booking status is now IN_PROGRESS.');
      await loadBookingsData();
    } catch (err: any) {
      setErrorMessage(err.response?.data?.detail || err.message || 'Failed to start trip.');
    } finally {
      setOperatingTripId(null);
    }
  };

  const handleCompleteTrip = async (bookingId: string) => {
    setOperatingTripId(bookingId);
    setErrorMessage(null);
    setSuccessMessage(null);

    try {
      await completeTrip(bookingId);
      setSuccessMessage('Trip completed successfully! Status updated to COMPLETED.');
      await loadBookingsData();
    } catch (err: any) {
      setErrorMessage(err.response?.data?.detail || err.message || 'Failed to complete trip.');
    } finally {
      setOperatingTripId(null);
    }
  };

  const formatDate = (isoStr: string) => {
    try {
      return new Date(isoStr).toLocaleString('en-IN', {
        dateStyle: 'medium',
        timeStyle: 'short',
      });
    } catch {
      return isoStr;
    }
  };

  return (
    <div className="driver-portal-container" style={{ maxWidth: '960px', margin: '0 auto', padding: '2rem 1rem' }}>
      {/* Header */}
      <div style={{ marginBottom: '1.5rem' }}>
        <h1 style={{ fontSize: '2rem', fontWeight: '700', color: 'var(--secondary)' }}>Driver & Chauffeur Portal</h1>
        <p style={{ color: 'var(--text-secondary)', marginTop: '0.25rem' }}>
          Manage your operational availability, discover eligible trips, and execute assigned bookings.
        </p>
      </div>

      {/* Global Alerts */}
      {successMessage && (
        <div style={{ padding: '1rem', backgroundColor: 'var(--success-light)', border: '1px solid var(--success-border)', borderRadius: 'var(--radius-md)', color: '#065f46', marginBottom: '1.5rem' }}>
          ✓ {successMessage}
        </div>
      )}

      {errorMessage && (
        <ErrorAlert
          message={errorMessage}
          onRetry={fetchProfile}
          className="mb-6"
        />
      )}

      {claimError && (
        <div style={{ padding: '1rem', backgroundColor: 'var(--error-light)', border: '1px solid var(--error-border)', borderRadius: 'var(--radius-md)', color: '#991b1b', marginBottom: '1.5rem' }}>
          ⚠️ {claimError}
        </div>
      )}

      {/* Loading Screen */}
      {isLoading ? (
        <div style={{ padding: '4rem 0', textAlign: 'center' }}>
          <LoadingSpinner size="lg" text="Loading chauffeur credentials..." />
        </div>
      ) : profile ? (
        /* Driver Dashboard */
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          {/* Top Status & Availability Bar */}
          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))',
            gap: '1rem',
          }}>
            {/* Verification Status Banner */}
            <div style={{
              padding: '1.25rem',
              borderRadius: 'var(--radius-md)',
              backgroundColor: profile.is_verified ? 'var(--success-light)' : 'var(--warning-light)',
              border: `1px solid ${profile.is_verified ? 'var(--success-border)' : 'var(--warning-border)'}`,
              display: 'flex',
              alignItems: 'center',
              gap: '1rem',
            }}>
              <span style={{ fontSize: '1.75rem' }}>{profile.is_verified ? '🛡️' : '⏳'}</span>
              <div>
                <h3 style={{
                  fontSize: '1rem',
                  fontWeight: '700',
                  color: profile.is_verified ? '#065f46' : '#92400e',
                  marginBottom: '0.15rem',
                }}>
                  {profile.is_verified ? 'Platform Verified Driver' : 'Pending Verification'}
                </h3>
                <p style={{ fontSize: '0.8rem', color: profile.is_verified ? '#047857' : '#b45309' }}>
                  {profile.is_verified
                    ? 'Eligible to receive and claim chauffeur bookings.'
                    : 'Safety audit in progress. Claiming unlocked after approval.'}
                </p>
              </div>
            </div>

            {/* Operational Availability Card */}
            <div style={{
              backgroundColor: 'var(--bg-card)',
              border: '1px solid var(--border-color)',
              borderRadius: 'var(--radius-md)',
              padding: '1.25rem',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: '1rem',
            }}>
              <div>
                <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Availability Status</span>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '0.2rem' }}>
                  <span style={{
                    display: 'inline-block',
                    width: '10px',
                    height: '10px',
                    borderRadius: '50%',
                    backgroundColor: profile.is_available ? 'var(--success)' : 'var(--error)',
                  }} />
                  <strong style={{ fontSize: '1.1rem', color: 'var(--secondary)' }}>
                    {profile.is_available ? 'AVAILABLE (Online)' : 'OFFLINE'}
                  </strong>
                </div>
              </div>

              <Button
                variant={profile.is_available ? 'outline' : 'primary'}
                onClick={handleToggleAvailability}
                isLoading={isToggling}
                style={{ fontSize: '0.875rem' }}
              >
                {profile.is_available ? 'Go Offline' : 'Go Online'}
              </Button>
            </div>
          </div>

          {/* Navigation Tabs */}
          <div style={{
            display: 'flex',
            gap: '0.5rem',
            borderBottom: '2px solid var(--border-color)',
            paddingBottom: '0.5rem',
          }}>
            <button
              onClick={() => setActiveTab('available')}
              style={{
                padding: '0.5rem 1rem',
                border: 'none',
                background: 'none',
                fontWeight: activeTab === 'available' ? '700' : '500',
                color: activeTab === 'available' ? 'var(--primary)' : 'var(--text-secondary)',
                borderBottom: activeTab === 'available' ? '3px solid var(--primary)' : '3px solid transparent',
                cursor: 'pointer',
                fontSize: '0.95rem',
                marginBottom: '-0.6rem',
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem',
              }}
            >
              Available Trips
              <span style={{
                backgroundColor: activeTab === 'available' ? 'var(--primary)' : 'var(--border-color)',
                color: activeTab === 'available' ? '#fff' : 'var(--text-secondary)',
                borderRadius: '12px',
                padding: '0.1rem 0.5rem',
                fontSize: '0.75rem',
              }}>
                {availableBookings.length}
              </span>
            </button>

            <button
              onClick={() => setActiveTab('assigned')}
              style={{
                padding: '0.5rem 1rem',
                border: 'none',
                background: 'none',
                fontWeight: activeTab === 'assigned' ? '700' : '500',
                color: activeTab === 'assigned' ? 'var(--primary)' : 'var(--text-secondary)',
                borderBottom: activeTab === 'assigned' ? '3px solid var(--primary)' : '3px solid transparent',
                cursor: 'pointer',
                fontSize: '0.95rem',
                marginBottom: '-0.6rem',
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem',
              }}
            >
              My Assigned Trips
              <span style={{
                backgroundColor: activeTab === 'assigned' ? 'var(--primary)' : 'var(--border-color)',
                color: activeTab === 'assigned' ? '#fff' : 'var(--text-secondary)',
                borderRadius: '12px',
                padding: '0.1rem 0.5rem',
                fontSize: '0.75rem',
              }}>
                {assignedBookings.length}
              </span>
            </button>

            <button
              onClick={() => setActiveTab('credentials')}
              style={{
                padding: '0.5rem 1rem',
                border: 'none',
                background: 'none',
                fontWeight: activeTab === 'credentials' ? '700' : '500',
                color: activeTab === 'credentials' ? 'var(--primary)' : 'var(--text-secondary)',
                borderBottom: activeTab === 'credentials' ? '3px solid var(--primary)' : '3px solid transparent',
                cursor: 'pointer',
                fontSize: '0.95rem',
                marginBottom: '-0.6rem',
              }}
            >
              License & Rating
            </button>

            <button
              onClick={() => setActiveTab('earnings')}
              style={{
                padding: '0.5rem 1rem',
                border: 'none',
                background: 'none',
                fontWeight: activeTab === 'earnings' ? '700' : '500',
                color: activeTab === 'earnings' ? 'var(--primary)' : 'var(--text-secondary)',
                borderBottom: activeTab === 'earnings' ? '3px solid var(--primary)' : '3px solid transparent',
                cursor: 'pointer',
                fontSize: '0.95rem',
                marginBottom: '-0.6rem',
              }}
            >
              💰 Earnings & Settlements
            </button>
          </div>


          {/* TAB 1: AVAILABLE BOOKINGS */}
          {activeTab === 'available' && (
            <div>
              {!profile.is_verified ? (
                <div style={{
                  padding: '2rem',
                  backgroundColor: 'var(--bg-card)',
                  borderRadius: 'var(--radius-md)',
                  textAlign: 'center',
                  border: '1px dashed var(--border-color)',
                }}>
                  <p style={{ color: 'var(--text-secondary)' }}>
                    Your driver profile is awaiting platform verification. Once approved by administration, available customer bookings will appear here.
                  </p>
                </div>
              ) : !profile.is_available ? (
                <div style={{
                  padding: '2rem',
                  backgroundColor: 'var(--bg-card)',
                  borderRadius: 'var(--radius-md)',
                  textAlign: 'center',
                  border: '1px dashed var(--border-color)',
                }}>
                  <p style={{ color: 'var(--text-secondary)', marginBottom: '1rem' }}>
                    You are currently offline. Toggle your availability to <strong>AVAILABLE</strong> to discover and claim bookings.
                  </p>
                  <Button variant="primary" onClick={handleToggleAvailability} isLoading={isToggling}>
                    Go Online
                  </Button>
                </div>
              ) : isLoadingBookings ? (
                <div style={{ padding: '3rem 0', textAlign: 'center' }}>
                  <LoadingSpinner size="md" text="Scanning dispatch pool for available bookings..." />
                </div>
              ) : availableBookings.length === 0 ? (
                <div style={{
                  padding: '3rem 2rem',
                  backgroundColor: 'var(--bg-card)',
                  borderRadius: 'var(--radius-md)',
                  textAlign: 'center',
                  border: '1px dashed var(--border-color)',
                }}>
                  <span style={{ fontSize: '2.5rem', display: 'block', marginBottom: '0.5rem' }}>📭</span>
                  <h3 style={{ fontSize: '1.1rem', fontWeight: '600', color: 'var(--secondary)' }}>
                    No Available Bookings Right Now
                  </h3>
                  <p style={{ color: 'var(--text-secondary)', fontSize: '0.875rem', marginTop: '0.25rem' }}>
                    There are no unassigned DRIVER_ONLY or WITH_DRIVER bookings awaiting claim. Check back soon!
                  </p>
                  <Button
                    variant="outline"
                    style={{ marginTop: '1rem', fontSize: '0.875rem' }}
                    onClick={loadBookingsData}
                  >
                    Refresh Pool
                  </Button>
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
                  {availableBookings.map((b) => (
                    <div
                      key={b.id}
                      style={{
                        backgroundColor: 'var(--bg-card)',
                        border: '1px solid var(--border-color)',
                        borderRadius: 'var(--radius-md)',
                        padding: '1.25rem',
                        boxShadow: 'var(--shadow-sm)',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '0.75rem',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                          <span style={{
                            padding: '0.2rem 0.6rem',
                            borderRadius: '4px',
                            fontSize: '0.75rem',
                            fontWeight: '700',
                            backgroundColor: b.booking_type === 'WITH_DRIVER' ? '#e0e7ff' : '#fef3c7',
                            color: b.booking_type === 'WITH_DRIVER' ? '#3730a3' : '#92400e',
                          }}>
                            {b.booking_type === 'WITH_DRIVER' ? 'CAR + CHAUFFEUR (WITH_DRIVER)' : 'CHAUFFEUR ONLY (DRIVER_ONLY)'}
                          </span>
                          <span style={{
                            padding: '0.2rem 0.6rem',
                            borderRadius: '4px',
                            fontSize: '0.75rem',
                            fontWeight: '600',
                            backgroundColor: 'var(--success-light)',
                            color: '#065f46',
                          }}>
                            CONFIRMED & READY
                          </span>
                        </div>

                        <div style={{ textAlign: 'right' }}>
                          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Chauffeur Charge</span>
                          <strong style={{ fontSize: '1.1rem', color: 'var(--primary)' }}>
                            ₹{Number(b.driver_charge).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                          </strong>
                        </div>
                      </div>

                      {/* Location & Times Grid */}
                      <div style={{
                        display: 'grid',
                        gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
                        gap: '0.75rem',
                        fontSize: '0.875rem',
                        padding: '0.75rem',
                        backgroundColor: 'var(--bg-main, #f8fafc)',
                        borderRadius: 'var(--radius-sm)',
                      }}>
                        <div>
                          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Pickup Location</span>
                          <strong>{b.pickup_location}</strong>
                        </div>
                        <div>
                          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Drop-off Location</span>
                          <strong>{b.dropoff_location}</strong>
                        </div>
                        <div>
                          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Start Time</span>
                          <span>{formatDate(b.start_time)}</span>
                        </div>
                        <div>
                          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>End Time</span>
                          <span>{formatDate(b.end_time)}</span>
                        </div>
                      </div>

                      {/* Car Details for WITH_DRIVER */}
                      {b.booking_type === 'WITH_DRIVER' && b.car && (
                        <div style={{
                          padding: '0.6rem 0.75rem',
                          backgroundColor: '#f1f5f9',
                          borderRadius: 'var(--radius-sm)',
                          fontSize: '0.85rem',
                          display: 'flex',
                          alignItems: 'center',
                          gap: '1rem',
                          flexWrap: 'wrap',
                        }}>
                          <span>🚗 <strong>{b.car.year} {b.car.make} {b.car.model}</strong></span>
                          {b.car.license_plate && <span>Plate: <code style={{ fontWeight: '600' }}>{b.car.license_plate}</code></span>}
                          {b.car.color && <span>Color: {b.car.color}</span>}
                          <span>Transmission: {b.car.transmission}</span>
                          <span>Fuel: {b.car.fuel_type}</span>
                        </div>
                      )}

                      {/* Claim Action */}
                      <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '0.25rem' }}>
                        <Button
                          variant="primary"
                          onClick={() => handleClaimBooking(b.id)}
                          isLoading={claimingId === b.id}
                        >
                          Claim Booking
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* TAB 2: MY ASSIGNED TRIPS */}
          {activeTab === 'assigned' && (
            <div>
              {isLoadingBookings ? (
                <div style={{ padding: '3rem 0', textAlign: 'center' }}>
                  <LoadingSpinner size="md" text="Loading assigned trips..." />
                </div>
              ) : assignedBookings.length === 0 ? (
                <div style={{
                  padding: '3rem 2rem',
                  backgroundColor: 'var(--bg-card)',
                  borderRadius: 'var(--radius-md)',
                  textAlign: 'center',
                  border: '1px dashed var(--border-color)',
                }}>
                  <span style={{ fontSize: '2.5rem', display: 'block', marginBottom: '0.5rem' }}>📋</span>
                  <h3 style={{ fontSize: '1.1rem', fontWeight: '600', color: 'var(--secondary)' }}>
                    No Assigned Trips Yet
                  </h3>
                  <p style={{ color: 'var(--text-secondary)', fontSize: '0.875rem', marginTop: '0.25rem' }}>
                    You have not claimed any customer bookings. Visit the <strong>Available Trips</strong> tab to claim dispatch jobs.
                  </p>
                  <Button
                    variant="primary"
                    style={{ marginTop: '1rem', fontSize: '0.875rem' }}
                    onClick={() => setActiveTab('available')}
                  >
                    View Available Trips
                  </Button>
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
                  {assignedBookings.map((b) => {
                    const isDue = Number(b.amount_due) > 0;
                    return (
                      <div
                        key={b.id}
                        style={{
                          backgroundColor: 'var(--bg-card)',
                          border: '1px solid var(--border-color)',
                          borderRadius: 'var(--radius-md)',
                          padding: '1.25rem',
                          boxShadow: 'var(--shadow-sm)',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: '0.75rem',
                        }}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                            <span style={{
                              padding: '0.2rem 0.6rem',
                              borderRadius: '4px',
                              fontSize: '0.75rem',
                              fontWeight: '700',
                              backgroundColor: b.booking_type === 'WITH_DRIVER' ? '#e0e7ff' : '#fef3c7',
                              color: b.booking_type === 'WITH_DRIVER' ? '#3730a3' : '#92400e',
                            }}>
                              {b.booking_type}
                            </span>
                            <span style={{
                              padding: '0.2rem 0.6rem',
                              borderRadius: '4px',
                              fontSize: '0.75rem',
                              fontWeight: '700',
                              backgroundColor:
                                b.status === 'COMPLETED' ? 'var(--success-light)' :
                                b.status === 'IN_PROGRESS' ? '#dbeafe' :
                                b.status === 'CONFIRMED' ? '#e0e7ff' : 'var(--bg-main)',
                              color:
                                b.status === 'COMPLETED' ? '#065f46' :
                                b.status === 'IN_PROGRESS' ? '#1e40af' :
                                b.status === 'CONFIRMED' ? '#3730a3' : 'var(--text-secondary)',
                            }}>
                              {b.status}
                            </span>
                          </div>

                          <div style={{ textAlign: 'right' }}>
                            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Chauffeur Charge</span>
                            <strong style={{ fontSize: '1.1rem', color: 'var(--primary)' }}>
                              ₹{Number(b.driver_charge || 0).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                            </strong>
                          </div>
                        </div>

                        {/* Schedule & Route */}
                        <div style={{
                          display: 'grid',
                          gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
                          gap: '0.75rem',
                          fontSize: '0.875rem',
                          padding: '0.75rem',
                          backgroundColor: 'var(--bg-main, #f8fafc)',
                          borderRadius: 'var(--radius-sm)',
                        }}>
                          <div>
                            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Route</span>
                            <strong>{b.pickup_location} → {b.dropoff_location}</strong>
                          </div>
                          <div>
                            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Schedule</span>
                            <span>{formatDate(b.start_time)} to {formatDate(b.end_time)}</span>
                          </div>
                        </div>

                        {/* Vehicle details */}
                        {b.car && (
                          <div style={{
                            padding: '0.6rem 0.75rem',
                            backgroundColor: '#f1f5f9',
                            borderRadius: 'var(--radius-sm)',
                            fontSize: '0.85rem',
                            display: 'flex',
                            alignItems: 'center',
                            gap: '1rem',
                            flexWrap: 'wrap',
                          }}>
                            <span>🚗 <strong>{b.car.year} {b.car.make} {b.car.model}</strong></span>
                            <span>Transmission: {b.car.transmission}</span>
                            <span>Fuel: {b.car.fuel_type}</span>
                          </div>
                        )}

                        {/* Trip Lifecycle Controls */}
                        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem', alignItems: 'center', marginTop: '0.25rem' }}>
                          {b.status === 'CONFIRMED' && (
                            <>
                              {isDue ? (
                                <span style={{ fontSize: '0.8rem', color: '#b45309', fontWeight: '500' }}>
                                  ⚠️ Awaiting customer balance settlement (₹{Number(b.amount_due).toFixed(2)} due)
                                </span>
                              ) : (
                                <Button
                                  variant="primary"
                                  onClick={() => handleStartTrip(b.id)}
                                  isLoading={operatingTripId === b.id}
                                >
                                  Start Trip
                                </Button>
                              )}
                            </>
                          )}

                          {b.status === 'IN_PROGRESS' && (
                            <Button
                              variant="primary"
                              onClick={() => handleCompleteTrip(b.id)}
                              isLoading={operatingTripId === b.id}
                              style={{ backgroundColor: '#059669', borderColor: '#059669' }}
                            >
                              Complete Trip
                            </Button>
                          )}

                          {b.status === 'COMPLETED' && (
                            <span style={{ fontSize: '0.85rem', color: '#047857', fontWeight: '600' }}>
                              ✓ Trip Completed Successfully
                            </span>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* TAB 3: CREDENTIALS */}
          {activeTab === 'credentials' && (
            <div style={{
              backgroundColor: 'var(--bg-card)',
              border: '1px solid var(--border-color)',
              borderRadius: 'var(--radius-md)',
              padding: '1.5rem',
              boxShadow: 'var(--shadow-sm)',
            }}>
              <h2 style={{ fontSize: '1.25rem', fontWeight: '700', color: 'var(--secondary)', marginBottom: '1.25rem' }}>
                Chauffeur Information
              </h2>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1.5rem' }}>
                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Driving License Number</span>
                  <span style={{ fontFamily: 'monospace', fontWeight: '700', fontSize: '1.1rem', color: 'var(--secondary)' }}>
                    {profile.license_number}
                  </span>
                </div>

                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>License Expiry Date</span>
                  <strong style={{ fontSize: '1rem', color: 'var(--secondary)' }}>
                    {profile.license_expiry_date}
                  </strong>
                </div>

                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Commercial Experience</span>
                  <strong style={{ fontSize: '1rem', color: 'var(--secondary)' }}>
                    {profile.experience_years} Years
                  </strong>
                </div>

                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block' }}>Driver Rating</span>
                  <strong style={{ fontSize: '1rem', color: 'var(--secondary)' }}>
                    ★ {Number(profile.rating).toFixed(2)} / 5.00
                  </strong>
                </div>
              </div>

              <div style={{ marginTop: '1.75rem', paddingTop: '1.25rem', borderTop: '1px solid var(--border-color)' }}>
                <h3 style={{ fontSize: '1.05rem', fontWeight: 700, margin: '0 0 0.5rem', color: 'var(--secondary)' }}>
                  Upload Verification Documents (License / Commercial Badge / ID)
                </h3>
                <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginBottom: '1rem' }}>
                  Accepted formats: PDF, PNG, JPEG (max 5 MB). Files are stored privately outside the web root.
                </p>
                <form onSubmit={handleDriverDocUpload} style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'center' }}>
                  <select
                    aria-label="Driver document type"
                    className="form-input"
                    value={docType}
                    onChange={(e) => setDocType(e.target.value)}
                  >
                    <option value="DRIVER_LICENSE">Commercial Driving License</option>
                    <option value="IDENTITY_PROOF">Government ID Proof</option>
                    <option value="POLICE_CLEARANCE">Background / Police Verification</option>
                  </select>
                  <input
                    type="file"
                    accept=".pdf,.png,.jpg,.jpeg"
                    onChange={(e) => setDocFile(e.target.files?.[0] || null)}
                    className="form-input"
                  />
                  <Button type="submit" variant="primary" size="sm" isLoading={uploadingDoc} disabled={!docFile}>
                    Upload Document
                  </Button>
                </form>
                {uploadedDocRef && (
                  <div style={{ marginTop: '0.75rem', fontSize: '0.85rem', color: '#047857', fontWeight: 600 }}>
                    ✓ Uploaded: {uploadedDocRef}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* TAB 4: EARNINGS & SETTLEMENTS */}
          {activeTab === 'earnings' && (
            <div>
              {earningsError && (
                <ErrorAlert
                  message={earningsError}
                  onRetry={fetchEarnings}
                  className="mb-6"
                />
              )}

              {isLoadingEarnings ? (
                <div style={{ padding: '4rem 0', textAlign: 'center' }}>
                  <LoadingSpinner size="lg" text="Loading chauffeur earnings from General Ledger..." />
                </div>
              ) : earningsData ? (
                <>
                  {/* Stat Cards */}
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', marginBottom: '2rem' }}>
                    <div style={{ backgroundColor: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-md)', padding: '1.25rem', boxShadow: 'var(--shadow-sm)' }}>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: '600' }}>Total Driver Charges</span>
                      <div style={{ fontSize: '1.5rem', fontWeight: '700', color: 'var(--secondary)', marginTop: '0.25rem' }}>
                        ₹{Number(earningsData.total_driver_charges).toFixed(2)}
                      </div>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Agreed chauffeur fees</span>
                    </div>

                    <div style={{ backgroundColor: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-md)', padding: '1.25rem', boxShadow: 'var(--shadow-sm)' }}>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: '600' }}>Direct Cash Collected</span>
                      <div style={{ fontSize: '1.5rem', fontWeight: '700', color: 'var(--text-secondary)', marginTop: '0.25rem' }}>
                        ₹{Number(earningsData.total_cash_collected).toFixed(2)}
                      </div>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Collected directly from customer</span>
                    </div>

                    <div style={{ backgroundColor: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-md)', padding: '1.25rem', boxShadow: 'var(--shadow-sm)' }}>
                      <span style={{ fontSize: '0.75rem', color: 'var(--primary)', textTransform: 'uppercase', fontWeight: '600' }}>Net Entitlement</span>
                      <div style={{ fontSize: '1.5rem', fontWeight: '700', color: 'var(--primary)', marginTop: '0.25rem' }}>
                        ₹{Number(earningsData.net_driver_entitlement).toFixed(2)}
                      </div>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Total contractual entitlement</span>
                    </div>

                    <div style={{ border: '1px solid var(--success-border)', borderRadius: 'var(--radius-md)', padding: '1.25rem', boxShadow: 'var(--shadow-sm)', backgroundColor: 'var(--success-light)' }}>
                      <span style={{ fontSize: '0.75rem', color: '#065f46', textTransform: 'uppercase', fontWeight: '600' }}>Settled Amount</span>
                      <div style={{ fontSize: '1.5rem', fontWeight: '700', color: '#065f46', marginTop: '0.25rem' }}>
                        ₹{Number(earningsData.settled_amount).toFixed(2)}
                      </div>
                      <span style={{ fontSize: '0.75rem', color: '#065f46' }}>Recorded in General Ledger</span>
                    </div>

                    <div style={{ border: '1px solid #fed7aa', borderRadius: 'var(--radius-md)', padding: '1.25rem', boxShadow: 'var(--shadow-sm)', backgroundColor: '#fff7ed' }}>
                      <span style={{ fontSize: '0.75rem', color: '#9a3412', textTransform: 'uppercase', fontWeight: '600' }}>Remaining Payable</span>
                      <div style={{ fontSize: '1.5rem', fontWeight: '700', color: '#c2410c', marginTop: '0.25rem' }}>
                        ₹{Number(earningsData.remaining_payable_amount).toFixed(2)}
                      </div>
                      <span style={{ fontSize: '0.75rem', color: '#9a3412' }}>Pending settlement run</span>
                    </div>
                  </div>

                  {/* Bookings Table */}
                  <div style={{ backgroundColor: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', overflow: 'hidden' }}>
                    <div style={{ padding: '1.25rem 1.5rem', borderBottom: '1px solid var(--border-color)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <h3 style={{ fontSize: '1.125rem', fontWeight: '600', color: 'var(--secondary)' }}>Driver Trip Earnings Breakdown</h3>
                      <span style={{ fontSize: '0.875rem', color: 'var(--text-muted)' }}>{earningsData.total_bookings} total trips</span>
                    </div>

                    {earningsData.items.length === 0 ? (
                      <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                        No completed trip earnings recorded yet.
                      </div>
                    ) : (
                      <div style={{ overflowX: 'auto' }}>
                        <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '0.875rem' }}>
                          <thead>
                            <tr style={{ backgroundColor: 'var(--bg-alt)', borderBottom: '1px solid var(--border-color)', color: 'var(--text-muted)', fontSize: '0.75rem', textTransform: 'uppercase' }}>
                              <th style={{ padding: '0.75rem 1rem' }}>Booking ID</th>
                              <th style={{ padding: '0.75rem 1rem' }}>Product</th>
                              <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Driver Charge</th>
                              <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Cash Collected</th>
                              <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Net Entitlement</th>
                              <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Settled</th>
                              <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Remaining</th>
                              <th style={{ padding: '0.75rem 1rem', textAlign: 'center' }}>Status</th>
                              <th style={{ padding: '0.75rem 1rem' }}>Date</th>
                            </tr>
                          </thead>
                          <tbody>
                            {earningsData.items.map((item) => (
                              <tr key={item.booking_id} style={{ borderBottom: '1px solid var(--border-color)' }}>
                                <td style={{ padding: '0.75rem 1rem', fontFamily: 'monospace', fontWeight: '600' }}>
                                  {item.booking_id.slice(0, 8)}...
                                </td>
                                <td style={{ padding: '0.75rem 1rem' }}>
                                  <span style={{ fontSize: '0.75rem', padding: '0.2rem 0.5rem', backgroundColor: 'var(--bg-alt)', borderRadius: 'var(--radius-sm)' }}>
                                    {item.booking_type}
                                  </span>
                                </td>
                                <td style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>
                                  ₹{Number(item.driver_charge_gross).toFixed(2)}
                                </td>
                                <td style={{ padding: '0.75rem 1rem', textAlign: 'right', color: 'var(--text-secondary)' }}>
                                  ₹{Number(item.cash_collected_by_driver).toFixed(2)}
                                </td>
                                <td style={{ padding: '0.75rem 1rem', textAlign: 'right', fontWeight: '600', color: 'var(--primary)' }}>
                                  ₹{Number(item.net_driver_entitlement).toFixed(2)}
                                </td>
                                <td style={{ padding: '0.75rem 1rem', textAlign: 'right', color: '#065f46' }}>
                                  ₹{Number(item.settled_amount).toFixed(2)}
                                </td>
                                <td style={{ padding: '0.75rem 1rem', textAlign: 'right', color: '#c2410c' }}>
                                  ₹{Number(item.remaining_payable).toFixed(2)}
                                </td>
                                <td style={{ padding: '0.75rem 1rem', textAlign: 'center' }}>
                                  <span style={{
                                    padding: '0.2rem 0.6rem',
                                    borderRadius: 'var(--radius-sm)',
                                    fontSize: '0.75rem',
                                    fontWeight: '600',
                                    backgroundColor:
                                      item.settlement_status === 'SETTLED' ? 'var(--success-light)' :
                                      item.settlement_status === 'PENDING_SETTLEMENT' ? '#fff7ed' : 'var(--bg-alt)',
                                    color:
                                      item.settlement_status === 'SETTLED' ? '#065f46' :
                                      item.settlement_status === 'PENDING_SETTLEMENT' ? '#c2410c' : 'var(--text-muted)',
                                    border:
                                      item.settlement_status === 'SETTLED' ? '1px solid var(--success-border)' :
                                      item.settlement_status === 'PENDING_SETTLEMENT' ? '1px solid #fed7aa' : '1px solid var(--border-color)',
                                  }}>
                                    {item.settlement_status.replace('_', ' ')}
                                  </span>
                                </td>
                                <td style={{ padding: '0.75rem 1rem', color: 'var(--text-muted)', fontSize: '0.8125rem' }}>
                                  {new Date(item.created_at).toLocaleDateString()}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </>
              ) : null}
            </div>
          )}
        </div>

      ) : (
        /* Driver Onboarding Form */
        <div style={{
          backgroundColor: 'var(--bg-card)',
          border: '1px solid var(--border-color)',
          borderRadius: 'var(--radius-lg)',
          padding: '2rem',
          boxShadow: 'var(--shadow-md)',
        }}>
          <div style={{ marginBottom: '1.5rem' }}>
            <h2 style={{ fontSize: '1.5rem', fontWeight: '700', color: 'var(--secondary)' }}>Complete Driver Onboarding</h2>
            <p style={{ color: 'var(--text-secondary)', marginTop: '0.25rem' }}>
              Please enter your driving license details to activate your chauffeur profile on GoCars.
            </p>
          </div>

          {onboardingError && (
            <ErrorAlert
              message={onboardingError}
              className="mb-4"
            />
          )}

          <form onSubmit={handleCreateProfile} noValidate>
            <div className="form-group" style={{ marginBottom: '1.25rem' }}>
              <label className="form-label">Driving License Number *</label>
              <input
                type="text"
                className="form-input"
                placeholder="e.g. DL-0420110012345"
                value={licenseNumber}
                onChange={(e) => setLicenseNumber(e.target.value.toUpperCase())}
                required
                disabled={isSubmitting}
              />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1.5rem' }}>
              <div className="form-group">
                <label className="form-label">License Expiry Date *</label>
                <input
                  type="date"
                  className="form-input"
                  value={licenseExpiryDate}
                  onChange={(e) => setLicenseExpiryDate(e.target.value)}
                  required
                  disabled={isSubmitting}
                />
              </div>

              <div className="form-group">
                <label className="form-label">Years of Experience *</label>
                <input
                  type="number"
                  className="form-input"
                  min="0"
                  max="60"
                  value={experienceYears}
                  onChange={(e) => setExperienceYears(Number(e.target.value))}
                  required
                  disabled={isSubmitting}
                />
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
              <Button variant="primary" type="submit" isLoading={isSubmitting}>
                Submit Chauffeur Profile
              </Button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

export default DriverProfilePage;
