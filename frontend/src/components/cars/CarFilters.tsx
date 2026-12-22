import React from 'react';
import type { CarFilterParams } from '../../types/cars';

interface CarFiltersProps {
  filters: CarFilterParams;
  onChange: React.Dispatch<React.SetStateAction<CarFilterParams>>;
  onReset: () => void;
}

export const CarFilters: React.FC<CarFiltersProps> = ({ filters, onChange, onReset }) => {
  const handleMakeChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const val = e.target.value || undefined;
    onChange((prev) => ({ ...prev, make: val, offset: 0 }));
  };

  const handleCityChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const val = e.target.value || undefined;
    onChange((prev) => ({ ...prev, location_city: val, offset: 0 }));
  };

  const handleFuelChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const val = e.target.value || undefined;
    onChange((prev) => ({ ...prev, fuel_type: val, offset: 0 }));
  };

  const handleTransmissionChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const val = e.target.value || undefined;
    onChange((prev) => ({ ...prev, transmission: val, offset: 0 }));
  };

  const handleSeatsChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const val = e.target.value ? parseInt(e.target.value, 10) : undefined;
    onChange((prev) => ({ ...prev, seating_capacity: val, offset: 0 }));
  };

  const handleCategoryChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const val = e.target.value || undefined;
    onChange((prev) => ({ ...prev, category: val, offset: 0 }));
  };

  const handleMaxPriceChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const val = e.target.value ? Number(e.target.value) : undefined;
    onChange((prev) => ({ ...prev, max_daily_rate: val, offset: 0 }));
  };

  const hasActiveFilters = Boolean(
    filters.location_city ||
      filters.category ||
      filters.max_daily_rate ||
      filters.fuel_type ||
      filters.transmission ||
      filters.seating_capacity ||
      filters.make
  );

  return (
    <div className="car-filters-bar">
      <div className="filter-group">
        <label htmlFor="filter-make" className="filter-label">
          Make / Brand
        </label>
        <input
          id="filter-make"
          type="text"
          className="filter-input"
          placeholder="e.g. Hyundai, Tata, Toyota..."
          value={filters.make || ''}
          onChange={handleMakeChange}
        />
      </div>

      <div className="filter-group">
        <label htmlFor="filter-city" className="filter-label">
          City
        </label>
        <input
          id="filter-city"
          type="text"
          className="filter-input"
          placeholder="e.g. Hyderabad, Bengaluru..."
          value={filters.location_city || ''}
          onChange={handleCityChange}
        />
      </div>

      <div className="filter-group">
        <label htmlFor="filter-category" className="filter-label">
          Category
        </label>
        <select
          id="filter-category"
          className="filter-select"
          value={filters.category || ''}
          onChange={handleCategoryChange}
        >
          <option value="">All Categories</option>
          <option value="HATCHBACK">Hatchback</option>
          <option value="SEDAN">Sedan</option>
          <option value="SUV">SUV</option>
          <option value="PREMIUM_SUV">Premium SUV</option>
          <option value="LUXURY">Luxury</option>
        </select>
      </div>

      <div className="filter-group">
        <label htmlFor="filter-max-price" className="filter-label">
          Max Price / Day
        </label>
        <select
          id="filter-max-price"
          className="filter-select"
          value={filters.max_daily_rate ? filters.max_daily_rate.toString() : ''}
          onChange={handleMaxPriceChange}
        >
          <option value="">Any Price</option>
          <option value="2500">Up to ₹2,500/day</option>
          <option value="3000">Up to ₹3,000/day</option>
          <option value="3500">Up to ₹3,500/day</option>
          <option value="4500">Up to ₹4,500/day</option>
        </select>
      </div>

      <div className="filter-group">
        <label htmlFor="filter-fuel" className="filter-label">
          Fuel Type
        </label>
        <select
          id="filter-fuel"
          className="filter-select"
          value={filters.fuel_type || ''}
          onChange={handleFuelChange}
        >
          <option value="">All Fuels</option>
          <option value="Petrol">Petrol</option>
          <option value="Diesel">Diesel</option>
          <option value="Electric">Electric</option>
        </select>
      </div>

      <div className="filter-group">
        <label htmlFor="filter-transmission" className="filter-label">
          Transmission
        </label>
        <select
          id="filter-transmission"
          className="filter-select"
          value={filters.transmission || ''}
          onChange={handleTransmissionChange}
        >
          <option value="">All Transmissions</option>
          <option value="Automatic">Automatic</option>
          <option value="Manual">Manual</option>
        </select>
      </div>

      <div className="filter-group">
        <label htmlFor="filter-seats" className="filter-label">
          Capacity
        </label>
        <select
          id="filter-seats"
          className="filter-select"
          value={filters.seating_capacity ? filters.seating_capacity.toString() : ''}
          onChange={handleSeatsChange}
        >
          <option value="">Any Capacity</option>
          <option value="4">4+ Seats</option>
          <option value="5">5+ Seats</option>
          <option value="7">7+ Seats</option>
        </select>
      </div>

      {hasActiveFilters && (
        <div className="filter-actions">
          <button type="button" className="btn btn-outline btn-sm filter-reset-btn" onClick={onReset}>
            Reset Filters
          </button>
        </div>
      )}
    </div>
  );
};

export default CarFilters;
