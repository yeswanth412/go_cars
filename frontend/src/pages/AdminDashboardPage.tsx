import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  getPendingDrivers,
  getPendingCars,
  getPendingCustomers,
  getPendingOwners,
  getAdminBookings,
  getUnsettledBookings,
  getPayoutRuns,
  getAdminSupportTickets,
} from '../api/admin';
import { getAdminNotifications } from '../api/notifications';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import {
  ShieldCheckIcon,
  CarIcon,
  DriverIcon,
  UserIcon,
  MessageSquareIcon,
  ArrowRightIcon,
} from '../components/common/Icons';

export const AdminDashboardPage: React.FC = () => {
  const [pendingDriversCount, setPendingDriversCount] = useState<number>(0);
  const [pendingOwnersCount, setPendingOwnersCount] = useState<number>(0);
  const [pendingCarsCount, setPendingCarsCount] = useState<number>(0);
  const [pendingCustomersCount, setPendingCustomersCount] = useState<number>(0);
  const [totalBookingsCount, setTotalBookingsCount] = useState<number>(0);
  const [unsettledCount, setUnsettledCount] = useState<number>(0);
  const [payoutRunsCount, setPayoutRunsCount] = useState<number>(0);
  const [openTicketsCount, setOpenTicketsCount] = useState<number>(0);
  const [failedNotificationsCount, setFailedNotificationsCount] = useState<number>(0);

  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function loadStats() {
      setLoading(true);
      setError(null);
      try {
        const [drivers, owners, cars, customers, bookings, unsettled, payouts, tickets, failedNotifs] = await Promise.all([
          getPendingDrivers(1, 0).catch(() => ({ total: 0 })),
          getPendingOwners().catch(() => []),
          getPendingCars().catch(() => []),
          getPendingCustomers().catch(() => []),
          getAdminBookings({ limit: 1, offset: 0 }).catch(() => ({ total: 0, items: [] })),
          getUnsettledBookings(1, 0).catch(() => []),
          getPayoutRuns().catch(() => []),
          getAdminSupportTickets('OPEN', undefined, 1, 0).catch(() => ({ total: 0 })),
          getAdminNotifications({ status_filter: 'FAILED', limit: 1 }).catch(() => ({ total: 0, items: [] })),
        ]);

        setPendingDriversCount(drivers.total);
        setPendingOwnersCount(owners.length);
        setPendingCarsCount(cars.length);
        setPendingCustomersCount(customers.length);
        setTotalBookingsCount(bookings.total || 0);
        setUnsettledCount(Array.isArray(unsettled) ? unsettled.length : 0);
        setPayoutRunsCount(payouts.length);
        setOpenTicketsCount(tickets.total || 0);
        setFailedNotificationsCount(failedNotifs.total || 0);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load administrator metrics.');
      } finally {
        setLoading(false);
      }
    }
    loadStats();
  }, []);

  if (loading) {
    return (
      <div className="container" style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner size="lg" text="Loading administrator command center..." />
      </div>
    );
  }

  const sections = [
    {
      title: 'Vehicle Owner Verification',
      count: pendingOwnersCount,
      countLabel: 'Pending Owners',
      desc: 'Review owner business profiles, PAN/GST credentials, and approve fleet onboarding.',
      link: '/admin/owners',
      color: '#0f766e',
      icon: <UserIcon size={24} color="#0f766e" />,
    },
    {
      title: 'Commercial Chauffeur Verification',
      count: pendingDriversCount,
      countLabel: 'Pending Reviews',
      desc: 'Verify driver licenses, badges, and background checks before enabling dispatch.',
      link: '/admin/drivers',
      color: '#0284c7',
      icon: <DriverIcon size={24} color="#0284c7" />,
    },
    {
      title: 'Owner Vehicle Listings',
      count: pendingCarsCount,
      countLabel: 'Awaiting Approval',
      desc: 'Inspect registered owner vehicles, VIN records, and documentation.',
      link: '/admin/cars',
      color: '#16a34a',
      icon: <CarIcon size={24} color="#16a34a" />,
    },
    {
      title: 'Customers & Self-Drive KYC',
      count: pendingCustomersCount,
      countLabel: 'Awaiting KYC Check',
      desc: 'Manage registered customers and verify driving licenses for self-drive rentals.',
      link: '/admin/customers',
      color: '#d97706',
      icon: <UserIcon size={24} color="#d97706" />,
    },
    {
      title: 'Bookings & Driver Dispatch',
      count: totalBookingsCount,
      countLabel: 'Total Bookings',
      desc: 'Inspect SELF_DRIVE, DRIVER_ONLY & WITH_DRIVER bookings, dispatch offers, and assign chauffeurs.',
      link: '/admin/bookings',
      color: '#2563eb',
      icon: <CarIcon size={24} color="#2563eb" />,
    },
    {
      title: 'Settlements & General Ledger',
      count: unsettledCount,
      countLabel: 'Unsettled Bookings',
      desc: 'Preview and post double-entry financial settlements to the ledger.',
      link: '/admin/settlements',
      color: 'var(--primary)',
      icon: <ShieldCheckIcon size={24} color="var(--primary)" />,
    },
    {
      title: 'Banking Payout Runs',
      count: payoutRunsCount,
      countLabel: 'Total Batches',
      desc: 'Aggregate partner earnings, approve batches, and simulate banking disbursements.',
      link: '/admin/payouts',
      color: '#7c3aed',
      icon: <ShieldCheckIcon size={24} color="#7c3aed" />,
    },
    {
      title: 'Operations, Payments & Alerts',
      count: failedNotificationsCount,
      countLabel: 'Failed Notifications',
      desc: 'Monitor /ready health, payments & refunds, reconciliation audits, sweeps, and notification retries.',
      link: '/admin/operations',
      color: '#b45309',
      icon: <ShieldCheckIcon size={24} color="#b45309" />,
    },
    {
      title: 'Support Tickets & Triage',
      count: openTicketsCount,
      countLabel: 'Open Inquiries',
      desc: 'Resolve customer and partner inquiries, billing questions, and incident reports.',
      link: '/admin/support',
      color: '#e11d48',
      icon: <MessageSquareIcon size={24} color="#e11d48" />,
    },
  ];

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      <div style={{ marginBottom: '2rem' }}>
        <h1 style={{ fontSize: '2rem', fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>
          Platform Operations & Administration
        </h1>
        <p style={{ color: 'var(--text-muted)', marginTop: '0.35rem', fontSize: '1.05rem' }}>
          Real-time oversight for verification queues, financial ledger posting, disbursements, and customer safety.
        </p>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))',
          gap: '1.5rem',
        }}
      >
        {sections.map((sec) => (
          <div
            key={sec.title}
            className="card"
            style={{
              padding: '1.75rem',
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'space-between',
              borderTop: `4px solid ${sec.color}`,
            }}
          >
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1rem' }}>
                <div
                  style={{
                    width: '48px',
                    height: '48px',
                    borderRadius: 'var(--radius-sm)',
                    backgroundColor: 'var(--bg-secondary)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                  }}
                >
                  {sec.icon}
                </div>
                <div style={{ textAlign: 'right' }}>
                  <div style={{ fontSize: '1.75rem', fontWeight: 800, color: sec.color, lineHeight: 1 }}>
                    {sec.count}
                  </div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                    {sec.countLabel}
                  </span>
                </div>
              </div>

              <h2 style={{ fontSize: '1.2rem', fontWeight: 700, margin: '0 0 0.5rem', color: 'var(--text-main)' }}>
                {sec.title}
              </h2>
              <p style={{ fontSize: '0.875rem', color: 'var(--text-muted)', lineHeight: 1.5, margin: '0 0 1.5rem' }}>
                {sec.desc}
              </p>
            </div>

            <Link
              to={sec.link}
              className="btn btn-outline btn-sm"
              style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}
            >
              <span>Manage & Review</span>
              <ArrowRightIcon size={14} />
            </Link>
          </div>
        ))}
      </div>
    </div>
  );
};

export default AdminDashboardPage;
