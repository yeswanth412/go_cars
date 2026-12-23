import React from 'react';
import type { CarListItem } from '../../types/cars';
import CarCard from './CarCard';
import EmptyState from '../common/EmptyState';
import { CarIcon } from '../common/Icons';

interface CarGridProps {
  cars: CarListItem[];
  hasActiveFilters?: boolean;
  onResetFilters?: () => void;
  detailSearch?: string;
}

export const CarGrid: React.FC<CarGridProps> = ({
  cars,
  hasActiveFilters = false,
  onResetFilters,
  detailSearch = '',
}) => {
  if (cars.length === 0) {
    if (hasActiveFilters) {
      return (
        <EmptyState
          icon={<CarIcon size={28} />}
          title="No Cars Match Your Filter Criteria"
          description="We couldn't find any available vehicles matching your selected city, make, fuel, or transmission filters."
          actionLabel={onResetFilters ? 'Clear Filters & View All' : undefined}
          onAction={onResetFilters}
        />
      );
    }

    return (
      <EmptyState
        icon={<CarIcon size={28} />}
        title="No Vehicles Available in Fleet"
        description="There are currently no active vehicles listed in our fleet. Please check back later."
      />
    );
  }

  return (
    <div className="car-grid">
      {cars.map((car) => (
        <CarCard key={car.id} car={car} detailSearch={detailSearch} />
      ))}
    </div>
  );
};

export default CarGrid;
