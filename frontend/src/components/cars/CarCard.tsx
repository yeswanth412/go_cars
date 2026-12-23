import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import type { CarListItem } from '../../types/cars';
import { getImageUrl } from '../../utils/imageUrl';
import StatusBadge from '../common/StatusBadge';
import {
  FuelIcon,
  GearIcon,
  UsersIcon,
  MapPinIcon,
  ShieldCheckIcon,
  CarIcon,
} from '../common/Icons';

interface CarCardProps {
  car: CarListItem;
  detailSearch?: string;
}

export const CarCard: React.FC<CarCardProps> = ({ car, detailSearch = '' }) => {
  const [imageError, setImageError] = useState<boolean>(false);
  const imageUrl = car.primary_image_url ? getImageUrl(car.primary_image_url) : undefined;
  const showImage = Boolean(imageUrl && !imageError);

  return (
    <div className="car-card">
      {/* Vehicle Media Image Frame with Fallback */}
      <div className="car-card-image-wrapper">
        {showImage ? (
          <img
            src={imageUrl}
            alt={`${car.make} ${car.model}`}
            className="car-card-img"
            onError={() => setImageError(true)}
          />
        ) : (
          <div className="car-image-silhouette" aria-hidden="true">
            <CarIcon size={56} color="var(--border-strong)" />
          </div>
        )}
        <div className="car-card-badge-overlay">
          <StatusBadge
            status={car.is_available ? 'AVAILABLE' : 'UNAVAILABLE'}
            label={car.is_available ? 'Ready to Book' : 'Unavailable'}
            size="sm"
          />
        </div>
      </div>

      <div className="car-card-body">
        <div className="car-card-header">
          <div className="car-card-title-group">
            <h3 className="car-card-title">
              {car.make} <span className="car-card-model">{car.model}</span>
            </h3>
            <span className="car-card-year">{car.year}</span>
          </div>
          {car.category && (
            <span className="car-category-pill">{car.category.replace('_', ' ')}</span>
          )}
        </div>

        <div className="car-card-location">
          <span className="location-icon" aria-hidden="true">
            <MapPinIcon size={14} color="var(--primary)" />
          </span>
          <span>{car.location_city}</span>
          {car.color && <span className="car-color-tag">• {car.color}</span>}
        </div>

        {car.pricing_preview && (
          <div className="car-card-tariff-strip">
            <div className="tariff-main-price">
              <strong>
                ₹{parseFloat(car.pricing_preview.daily_rate).toLocaleString('en-IN')}
              </strong>
              <span>/day</span>
            </div>
            <div className="tariff-sub-meta">
              ₹{parseFloat(car.pricing_preview.hourly_rate).toLocaleString('en-IN')}/hr •{' '}
              {car.pricing_preview.included_km_per_day} km/day
            </div>
          </div>
        )}

        <div className="car-specs-grid">
          <div className="spec-badge" title="Fuel Type">
            <span className="spec-icon" aria-hidden="true">
              <FuelIcon size={14} />
            </span>
            <span className="spec-label">{car.fuel_type}</span>
          </div>
          <div className="spec-badge" title="Transmission">
            <span className="spec-icon" aria-hidden="true">
              <GearIcon size={14} />
            </span>
            <span className="spec-label">{car.transmission}</span>
          </div>
          <div className="spec-badge" title="Seating Capacity">
            <span className="spec-icon" aria-hidden="true">
              <UsersIcon size={14} />
            </span>
            <span className="spec-label">{car.seating_capacity} Seats</span>
          </div>
        </div>

        <div className="car-card-footer">
          <div className="car-policy-tag">
            <ShieldCheckIcon size={14} color="var(--success)" />
            <span>Verified Fleet</span>
          </div>
          <Link
            to={`/cars/${car.id}${detailSearch}`}
            className="btn btn-primary btn-sm car-view-btn"
            aria-label={`View details for ${car.make} ${car.model}`}
          >
            <span>View Details</span>
            <span aria-hidden="true">→</span>
          </Link>
        </div>
      </div>
    </div>
  );
};

export default CarCard;
