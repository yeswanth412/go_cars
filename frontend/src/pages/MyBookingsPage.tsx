import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { getMyBookings } from '../api/bookings';
import type { BookingListItem } from '../types/bookings';
import BookingCard from '../components/booking/BookingCard';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import PageHeader from '../components/common/PageHeader';
import EmptyState from '../components/common/EmptyState';
import { CarIcon, PlusIcon } from '../components/common/Icons';

export const MyBookingsPage: React.FC = () => {
  const navigate = useNavigate();
  const [bookings, setBookings] = useState<BookingListItem[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState<number>(1);
  const pageSize = 10;

  const fetchBookings = async () => {
    setLoading(true);
    setError(null);
    try {
      const offset = (page - 1) * pageSize;
      const data = await getMyBookings(pageSize, offset);
      setBookings(data.items);
      setTotal(data.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to retrieve your bookings.');
      setBookings([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchBookings();
  }, [page]);

  const totalPages = Math.ceil(total / pageSize);

  return (
    <div className="bookings-page-container">
      <PageHeader
        title="My Bookings"
        subtitle="Manage your past and upcoming car reservations, track active journeys, and view payment balances."
        actions={
          <Link to="/cars">
            <Button variant="primary" size="md">
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                <PlusIcon size={16} />
                <span>Book New Vehicle</span>
              </span>
            </Button>
          </Link>
        }
      />

      {error && (
        <div className="bookings-error-wrapper">
          <ErrorAlert
            message={error}
            onRetry={fetchBookings}
            onClose={() => setError(null)}
          />
        </div>
      )}

      {loading ? (
        <div className="bookings-loading-state" style={{ padding: '4rem 1rem', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" text="Retrieving your reservation history..." />
        </div>
      ) : bookings.length === 0 ? (
        <EmptyState
          icon={<CarIcon size={32} />}
          title="No Reservations Yet"
          description="You haven't scheduled any mobility trips yet. Explore our verified fleet of sedans, SUVs, and chauffeur services today!"
          actionLabel="Browse Available Vehicles →"
          onAction={() => navigate('/cars')}
        />
      ) : (
        <div className="bookings-list-content">
          <div className="bookings-count-bar">
            <span>
              Showing {bookings.length} of {total} total reservation{total === 1 ? '' : 's'}
            </span>
          </div>

          <div className="bookings-cards-grid">
            {bookings.map((booking) => (
              <BookingCard key={booking.id} booking={booking} />
            ))}
          </div>

          {totalPages > 1 && (
            <div className="bookings-pagination">
              <Button
                variant="outline"
                size="sm"
                disabled={page <= 1}
                onClick={() => setPage((prev) => Math.max(1, prev - 1))}
              >
                ← Previous
              </Button>
              <span className="pagination-info">
                Page {page} of {totalPages}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= totalPages}
                onClick={() => setPage((prev) => Math.min(totalPages, prev + 1))}
              >
                Next →
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default MyBookingsPage;
