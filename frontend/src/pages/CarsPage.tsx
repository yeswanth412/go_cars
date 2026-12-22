import React, { useEffect, useRef, useState } from 'react';
import { getCars } from '../api/cars';
import type { CarFilterParams, CarListItem } from '../types/cars';
import CarFilters from '../components/cars/CarFilters';
import CarGrid from '../components/cars/CarGrid';
import ErrorAlert from '../components/common/ErrorAlert';
import LoadingSpinner from '../components/common/LoadingSpinner';

const PAGE_SIZE = 12;

export const CarsPage: React.FC = () => {
  const [cars, setCars] = useState<CarListItem[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [filters, setFilters] = useState<CarFilterParams>({
    limit: PAGE_SIZE,
    offset: 0,
  });
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const fetchSeqRef = useRef<number>(0);

  const fetchCars = async (currentFilters: CarFilterParams) => {
    const reqSeq = ++fetchSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      const data = await getCars(currentFilters);
      if (reqSeq !== fetchSeqRef.current) return;
      setCars(data.items);
      setTotal(data.total);
    } catch (err) {
      if (reqSeq !== fetchSeqRef.current) return;
      setError(err instanceof Error ? err.message : 'Failed to load vehicle catalog.');
      setCars([]);
      setTotal(0);
    } finally {
      if (reqSeq === fetchSeqRef.current) {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    fetchCars(filters);
  }, [filters]);

  const handleFilterChange: React.Dispatch<React.SetStateAction<CarFilterParams>> = (newFilters) => {
    setFilters(newFilters);
  };

  const handleResetFilters = () => {
    setFilters({ limit: PAGE_SIZE, offset: 0 });
  };

  const handlePageChange = (newOffset: number) => {
    setFilters((prev) => ({ ...prev, offset: newOffset }));
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const currentOffset = filters.offset || 0;
  const currentLimit = filters.limit || PAGE_SIZE;
  const totalPages = Math.ceil(total / currentLimit);
  const currentPage = Math.floor(currentOffset / currentLimit) + 1;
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
    <div className="cars-page-container">
      {/* Header Banner */}
      <section className="catalog-hero">
        <div className="catalog-hero-content">
          <span className="hero-pill">Verified Fleet</span>
          <h1 className="catalog-title">Browse Available Cars</h1>
          <p className="catalog-subtitle">
            Find the perfect vehicle for your journey. Transparent pricing, sanitized owner privacy,
            and live availability checks.
          </p>
        </div>
      </section>

      {/* Main Catalog Body */}
      <div className="catalog-content-layout">
        <div className="catalog-filters-section">
          <CarFilters
            filters={filters}
            onChange={handleFilterChange}
            onReset={handleResetFilters}
          />
        </div>

        {error && (
          <div className="catalog-error-wrapper">
            <ErrorAlert
              message={error}
              onRetry={() => fetchCars(filters)}
              onClose={() => setError(null)}
            />
          </div>
        )}

        <div className="catalog-results-header">
          <span className="results-count">
            {loading ? 'Searching vehicles...' : `${total} vehicle${total === 1 ? '' : 's'} found`}
          </span>
        </div>

        {loading ? (
          <div className="catalog-loading-state">
            <LoadingSpinner size="lg" text="Loading vehicle fleet..." />
          </div>
        ) : (
          <>
            <CarGrid
              cars={cars}
              hasActiveFilters={hasActiveFilters}
              onResetFilters={handleResetFilters}
            />

            {/* Pagination Controls */}
            {totalPages > 1 && (
              <div className="catalog-pagination">
                <button
                  className="btn btn-outline btn-sm"
                  disabled={currentOffset === 0}
                  onClick={() => handlePageChange(Math.max(0, currentOffset - currentLimit))}
                >
                  ← Previous
                </button>
                <span className="pagination-info">
                  Page {currentPage} of {totalPages}
                </span>
                <button
                  className="btn btn-outline btn-sm"
                  disabled={currentOffset + currentLimit >= total}
                  onClick={() => handlePageChange(currentOffset + currentLimit)}
                >
                  Next →
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
};

export default CarsPage;
