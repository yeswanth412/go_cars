import React, { useEffect, useState } from 'react';
import { useParams, useSearchParams, Link } from 'react-router-dom';
import { getCarById } from '../api/cars';
import type { CarDetail, CarImage } from '../types/cars';
import { getImageUrl } from '../utils/imageUrl';
import { loadBookingIntent } from '../utils/bookingIntent';
import AvailabilityChecker from '../components/cars/AvailabilityChecker';
import BookingCreateForm from '../components/booking/BookingCreateForm';
import LoadingSpinner from '../components/common/LoadingSpinner';
import { CarIcon } from '../components/common/Icons';

export const CarDetailsPage: React.FC = () => {
  const { carId } = useParams<{ carId: string }>();
  const [searchParams] = useSearchParams();
  const savedIntent = loadBookingIntent();
  const qType = searchParams.get('bookingType');
  const defaultBookingType =
    qType === 'SELF_DRIVE' || qType === 'WITH_DRIVER'
      ? qType
      : savedIntent?.purpose === 'SELF_DRIVE' || savedIntent?.purpose === 'WITH_DRIVER'
      ? savedIntent.purpose
      : 'SELF_DRIVE';
  const intentCity = searchParams.get('city') ?? savedIntent?.pickupCity ?? '';
  const intentStartTime = searchParams.get('startTime') ?? savedIntent?.startTime ?? '';
  const intentEndTime = searchParams.get('endTime') ?? savedIntent?.endTime ?? '';
  const [car, setCar] = useState<CarDetail | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedImageIndex, setSelectedImageIndex] = useState<number>(0);
  const [imageError, setImageError] = useState<boolean>(false);
  const [failedThumbIds, setFailedThumbIds] = useState<Record<string, boolean>>({});
  const [appliedDates, setAppliedDates] = useState<{ start: string; end: string; nonce: number } | null>(null);

  useEffect(() => {
    let isCurrent = true;

    async function fetchCar() {
      if (!carId) {
        if (isCurrent) {
          setError('No vehicle ID provided.');
          setCar(null);
          setLoading(false);
        }
        return;
      }

      setLoading(true);
      setError(null);
      setCar(null);
      setSelectedImageIndex(0);
      setImageError(false);
      setFailedThumbIds({});
      setAppliedDates(null);

      try {
        const data = await getCarById(carId);
        if (!isCurrent) return;
        const scopedImages = (data.images || [])
          .filter((img) => !img.car_id || img.car_id === data.id)
          .sort((a, b) => Number(b.is_primary) - Number(a.is_primary) || a.display_order - b.display_order);
        const primaryIdx = scopedImages.findIndex((img) => img.is_primary);

        setCar({ ...data, images: scopedImages });
        setSelectedImageIndex(primaryIdx >= 0 ? primaryIdx : 0);
        setImageError(false);
      } catch (err) {
        if (!isCurrent) return;
        setError(err instanceof Error ? err.message : 'Failed to retrieve vehicle details.');
        setCar(null);
      } finally {
        if (isCurrent) {
          setLoading(false);
        }
      }
    }

    fetchCar();
    return () => {
      isCurrent = false;
    };
  }, [carId]);

  if (loading) {
    return (
      <div className="car-detail-page-container">
        <div className="car-detail-loading">
          <LoadingSpinner size="lg" text="Retrieving vehicle specifications..." />
        </div>
      </div>
    );
  }

  if (error || !car) {
    return (
      <div className="car-detail-page-container">
        <div className="car-detail-error-state">
          <div className="error-icon">⚠️</div>
          <h2>Vehicle Not Found</h2>
          <p className="error-text">
            {error || 'The requested car could not be located or may have been deactivated.'}
          </p>
          <Link to="/cars" className="btn btn-primary btn-md">
            ← Return to Fleet Catalog
          </Link>
        </div>
      </div>
    );
  }

  const images: CarImage[] = car.images || [];
  const activeImage = images[selectedImageIndex] || null;
  const activeImageUrl = activeImage
    ? getImageUrl(activeImage.image_url)
    : car.primary_image_url
    ? getImageUrl(car.primary_image_url)
    : undefined;

  return (
    <div className="car-detail-page-container">
      {/* Back Navigation Bar */}
      <div className="car-detail-nav">
        <Link to="/cars" className="back-link">
          ← Back to All Cars
        </Link>
        <span className="car-breadcrumb">
          / {car.location_city} / {car.make} {car.model}
        </span>
      </div>

      <div className="car-detail-grid-layout">
        {/* Left Column: Photos, Specs & Vehicle Info */}
        <div className="car-detail-main">
          {/* Vehicle Photo Gallery */}
          <div className="car-detail-gallery-card">
            {activeImageUrl && !imageError ? (
              <div className="car-gallery-hero-wrapper">
                <img
                  key={`${car.id}-${activeImageUrl}`}
                  src={activeImageUrl}
                  alt={`${car.make} ${car.model}`}
                  className="car-gallery-hero-img"
                  onError={() => setImageError(true)}
                />
                {activeImage?.is_primary && (
                  <span className="car-gallery-badge">Cover Photo</span>
                )}
              </div>
            ) : (
              <div className="car-gallery-fallback-wrapper">
                <div className="car-gallery-silhouette" aria-hidden="true">
                  <CarIcon size={80} color="var(--border-strong)" />
                </div>
                <div className="car-gallery-fallback-text">
                  <span className="fallback-title">{car.make} {car.model}</span>
                  <span className="fallback-sub">Verified Fleet Vehicle • Ready for Booking</span>
                </div>
              </div>
            )}

            {/* Gallery Thumbnails */}
            {images.length > 1 && (
              <div className="car-gallery-thumbnails">
                {images.map((img, idx) => {
                  const thumbUrl = getImageUrl(img.image_url);
                  const isSelected = idx === selectedImageIndex;
                  return (
                    <button
                      key={img.id}
                      type="button"
                      className={`car-gallery-thumb-btn ${isSelected ? 'active' : ''}`}
                      onClick={() => {
                        setSelectedImageIndex(idx);
                        setImageError(false);
                      }}
                      aria-label={`View photo ${idx + 1} of ${images.length}`}
                    >
                      {thumbUrl && !failedThumbIds[img.id] ? (
                        <img
                          src={thumbUrl}
                          alt=""
                          className="car-gallery-thumb-img"
                          onError={() =>
                            setFailedThumbIds((prev) =>
                              prev[img.id] ? prev : { ...prev, [img.id]: true }
                            )
                          }
                        />
                      ) : (
                        <div
                          className="car-gallery-thumb-img"
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            backgroundColor: 'var(--bg-muted)',
                          }}
                          aria-hidden="true"
                        >
                          <CarIcon size={24} color="var(--border-strong)" />
                        </div>
                      )}
                      {img.is_primary && <span className="thumb-primary-dot" title="Cover Photo" />}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="car-detail-header-card">
            <div className="header-badges">
              <span className="pill-badge pill-year">{car.year}</span>
              {car.category && (
                <span className="pill-badge pill-category">{car.category.replace('_', ' ')}</span>
              )}
              <span
                className={`pill-badge ${
                  car.is_available ? 'pill-available' : 'pill-unavailable'
                }`}
              >
                {car.is_available ? 'Active & Available' : 'Temporarily Unavailable'}
              </span>
            </div>

            <h1 className="car-headline">
              {car.make} <span className="car-headline-model">{car.model}</span>
            </h1>

            <div className="car-meta-location">
              <span className="icon">📍</span> Stationed in <strong>{car.location_city}</strong>
              {car.color && <span className="meta-color"> • Color: {car.color}</span>}
            </div>
          </div>

          {/* Specifications Card */}
          <div className="car-specs-card">
            <h2 className="section-title">Technical Specifications</h2>
            <div className="specs-table-grid">
              <div className="spec-item">
                <span className="spec-name">Make & Brand</span>
                <span className="spec-val">{car.make}</span>
              </div>
              <div className="spec-item">
                <span className="spec-name">Model</span>
                <span className="spec-val">{car.model}</span>
              </div>
              <div className="spec-item">
                <span className="spec-name">Model Year</span>
                <span className="spec-val">{car.year}</span>
              </div>
              <div className="spec-item">
                <span className="spec-name">Fuel System</span>
                <span className="spec-val">{car.fuel_type}</span>
              </div>
              <div className="spec-item">
                <span className="spec-name">Transmission</span>
                <span className="spec-val">{car.transmission}</span>
              </div>
              <div className="spec-item">
                <span className="spec-name">Seating Capacity</span>
                <span className="spec-val">{car.seating_capacity} Passengers</span>
              </div>
              <div className="spec-item">
                <span className="spec-name">Operating City</span>
                <span className="spec-val">{car.location_city}</span>
              </div>
              <div className="spec-item">
                <span className="spec-name">Vehicle Inspection</span>
                <span className="spec-val text-success">Verified Active</span>
              </div>
            </div>
          </div>

          {/* Dynamic Tariff & Mileage Schedule Card */}
          {car.pricing_preview && (
            <div className="car-specs-card">
              <h2 className="section-title">Dynamic Tariff &amp; Mileage Schedule</h2>
              <div className="specs-table-grid">
                <div className="spec-item">
                  <span className="spec-name">Daily Vehicle Rate</span>
                  <span className="spec-val text-primary">
                    ₹{parseFloat(car.pricing_preview.daily_rate).toLocaleString('en-IN')}/day
                  </span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Hourly / Short-Trip Rate</span>
                  <span className="spec-val">
                    ₹{parseFloat(car.pricing_preview.hourly_rate).toLocaleString('en-IN')}/hr
                  </span>
                </div>
                {car.pricing_preview.weekly_rate && (
                  <div className="spec-item">
                    <span className="spec-name">7-Day Weekly Package</span>
                    <span className="spec-val text-success">
                      ₹{parseFloat(car.pricing_preview.weekly_rate).toLocaleString('en-IN')}/week
                    </span>
                  </div>
                )}
                <div className="spec-item">
                  <span className="spec-name">Included Mileage</span>
                  <span className="spec-val">
                    {car.pricing_preview.included_km_per_day} km/day ({car.pricing_preview.included_km_per_hour} km/hr)
                  </span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Extra Distance Rate</span>
                  <span className="spec-val">
                    ₹{parseFloat(car.pricing_preview.extra_km_rate).toLocaleString('en-IN')}/km
                  </span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Chauffeur Option Add-On</span>
                  <span className="spec-val">
                    +₹{parseFloat(car.pricing_preview.driver_daily_rate).toLocaleString('en-IN')}/day
                  </span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Refundable Deposit</span>
                  <span className="spec-val">
                    ₹{parseFloat(car.pricing_preview.security_deposit).toLocaleString('en-IN')}
                  </span>
                </div>
                <div className="spec-item">
                  <span className="spec-name">Tax &amp; Platform Fee</span>
                  <span className="spec-val">
                    {car.pricing_preview.platform_fee_percentage}% Fee + {car.pricing_preview.tax_percentage}% GST
                  </span>
                </div>
              </div>
            </div>
          )}

          {/* Customer Protection Card */}
          <div className="car-protection-card">
            <h3 className="protection-title">🛡️ GoCars Verified Assurance</h3>
            <ul className="protection-list">
              <li>
                <strong>Double-Entry Accounting Protected:</strong> All transactions are audited
                with full immutable financial ledger guarantees.
              </li>
              <li>
                <strong>Sanitized Privacy:</strong> Owner contact records, settlement data, and
                private documents remain strictly secured.
              </li>
              <li>
                <strong>Transparent Pricing:</strong> Zero hidden surprise fees; exact customer
                obligations are calculated authoritatively by the backend.
              </li>
            </ul>
          </div>
        </div>

        {/* Right Column: Live Booking Creation & Availability Checker */}
        <div className="car-detail-sidebar">
          <BookingCreateForm
            key={`booking-${car.id}-${defaultBookingType}-${appliedDates?.nonce || 0}`}
            carId={car.id}
            isVehicleAvailable={car.is_available}
            locationCity={car.location_city}
            carMake={car.make}
            carModel={car.model}
            defaultBookingType={defaultBookingType}
            externalStartTime={appliedDates?.start || intentStartTime || undefined}
            externalEndTime={appliedDates?.end || intentEndTime || undefined}
            defaultPickupLocation={intentCity || undefined}
          />
          <AvailabilityChecker
            key={`avail-${car.id}`}
            carId={car.id}
            isVehicleAvailable={car.is_available}
            onApplyDates={(start, end) =>
              setAppliedDates((prev) => ({ start, end, nonce: (prev?.nonce || 0) + 1 }))
            }
          />
        </div>
      </div>
    </div>
  );
};

export default CarDetailsPage;
