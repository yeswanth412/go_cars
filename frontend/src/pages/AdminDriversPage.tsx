import React, { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import {
  getPendingDrivers,
  verifyDriver,
  rejectDriver,
  getPendingCars,
  approveCar,
  rejectCar,
  getPendingCustomers,
  approveCustomer,
  rejectCustomer,
} from '../api/admin';
import type { AdminDriverReviewItem } from '../types/admin';
import type { AdminCarReviewItem, CustomerVerification } from '../types/verification';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';
import LoadingSpinner from '../components/common/LoadingSpinner';

type VerificationTab = 'DRIVERS' | 'CARS' | 'CUSTOMERS';

export const AdminDriversPage: React.FC = () => {
  const { user } = useAuth();
  const isAdmin = user?.role === 'ADMIN';

  const [activeTab, setActiveTab] = useState<VerificationTab>('DRIVERS');

  // Drivers Tab State
  const [drivers, setDrivers] = useState<AdminDriverReviewItem[]>([]);
  const [driversTotal, setDriversTotal] = useState<number>(0);
  const [offset, setOffset] = useState<number>(0);
  const limit = 10;
  const [selectedDriver, setSelectedDriver] = useState<AdminDriverReviewItem | null>(null);

  // Cars Tab State
  const [cars, setCars] = useState<AdminCarReviewItem[]>([]);
  const [selectedCar, setSelectedCar] = useState<AdminCarReviewItem | null>(null);

  // Customers Tab State
  const [customers, setCustomers] = useState<CustomerVerification[]>([]);
  const [selectedCustomer, setSelectedCustomer] = useState<CustomerVerification | null>(null);

  // General States
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [isDecisionLoading, setIsDecisionLoading] = useState<boolean>(false);
  const [decisionError, setDecisionError] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState<string>('');
  const [isRejecting, setIsRejecting] = useState<boolean>(false);

  const fetchDrivers = async () => {
    try {
      const data = await getPendingDrivers(limit, offset);
      setDrivers(data.items);
      setDriversTotal(data.total);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to load pending driver applications.';
      setErrorMessage(msg);
    }
  };

  const fetchCars = async () => {
    try {
      const data = await getPendingCars();
      setCars(data);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to load pending car applications.';
      setErrorMessage(msg);
    }
  };

  const fetchCustomers = async () => {
    try {
      const data = await getPendingCustomers();
      setCustomers(data);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to load pending customer verifications.';
      setErrorMessage(msg);
    }
  };

  const loadDataForTab = async (tab: VerificationTab) => {
    if (!isAdmin) return;
    setIsLoading(true);
    setErrorMessage(null);
    try {
      if (tab === 'DRIVERS') await fetchDrivers();
      else if (tab === 'CARS') await fetchCars();
      else if (tab === 'CUSTOMERS') await fetchCustomers();
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    loadDataForTab(activeTab);
  }, [activeTab, offset, isAdmin]);

  if (!isAdmin) {
    return (
      <div style={{ maxWidth: '800px', margin: '3rem auto', padding: '2rem', textAlign: 'center' }}>
        <div style={{
          backgroundColor: 'var(--bg-card)',
          border: '1px solid var(--border-color)',
          borderRadius: 'var(--radius-lg)',
          padding: '3rem 2rem',
          boxShadow: 'var(--shadow-sm)',
        }}>
          <span style={{ fontSize: '3rem', display: 'block', marginBottom: '1rem' }}>🛡️</span>
          <h2 style={{ fontSize: '1.5rem', fontWeight: '700', color: 'var(--secondary)', marginBottom: '0.5rem' }}>
            Access Restricted
          </h2>
          <p style={{ color: 'var(--text-secondary)', maxWidth: '480px', margin: '0 auto 1.5rem auto' }}>
            Administrative privileges are required to review verification credentials. Please sign in with an administrator account.
          </p>
        </div>
      </div>
    );
  }

  // --- Driver Actions ---
  const handleApproveDriver = async () => {
    if (!selectedDriver) return;
    setIsDecisionLoading(true);
    setDecisionError(null);
    try {
      const res = await verifyDriver(selectedDriver.profile_id);
      setSuccessMessage(`Driver ${selectedDriver.full_name} (${selectedDriver.license_number}) approved: ${res.message}`);
      setSelectedDriver(null);
      await fetchDrivers();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to approve driver verification.';
      setDecisionError(msg);
    } finally {
      setIsDecisionLoading(false);
    }
  };

  const handleRejectDriver = async () => {
    if (!selectedDriver) return;
    setIsDecisionLoading(true);
    setDecisionError(null);
    try {
      const res = await rejectDriver(selectedDriver.profile_id, {
        reason: rejectReason.trim() ? rejectReason.trim() : undefined,
      });
      setSuccessMessage(`Driver ${selectedDriver.full_name} rejected: ${res.message}`);
      setSelectedDriver(null);
      await fetchDrivers();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to reject driver verification.';
      setDecisionError(msg);
    } finally {
      setIsDecisionLoading(false);
    }
  };

  // --- Car Actions ---
  const handleApproveCar = async () => {
    if (!selectedCar) return;
    setIsDecisionLoading(true);
    setDecisionError(null);
    try {
      await approveCar(selectedCar.car_id);
      setSuccessMessage(`Vehicle ${selectedCar.make} ${selectedCar.model} (${selectedCar.license_plate}) approved & listed for rental.`);
      setSelectedCar(null);
      await fetchCars();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to approve vehicle attachment.';
      setDecisionError(msg);
    } finally {
      setIsDecisionLoading(false);
    }
  };

  const handleRejectCar = async () => {
    if (!selectedCar) return;
    setIsDecisionLoading(true);
    setDecisionError(null);
    try {
      await rejectCar(selectedCar.car_id, rejectReason.trim() || undefined);
      setSuccessMessage(`Vehicle ${selectedCar.make} ${selectedCar.model} (${selectedCar.license_plate}) rejected.`);
      setSelectedCar(null);
      await fetchCars();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to reject vehicle attachment.';
      setDecisionError(msg);
    } finally {
      setIsDecisionLoading(false);
    }
  };

  // --- Customer Actions ---
  const handleApproveCustomer = async () => {
    if (!selectedCustomer) return;
    setIsDecisionLoading(true);
    setDecisionError(null);
    try {
      await approveCustomer(selectedCustomer.user_id);
      setSuccessMessage(`Customer ${selectedCustomer.legal_name} (${selectedCustomer.license_number}) approved for SELF_DRIVE bookings.`);
      setSelectedCustomer(null);
      await fetchCustomers();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to approve customer verification.';
      setDecisionError(msg);
    } finally {
      setIsDecisionLoading(false);
    }
  };

  const handleRejectCustomer = async () => {
    if (!selectedCustomer) return;
    setIsDecisionLoading(true);
    setDecisionError(null);
    try {
      await rejectCustomer(selectedCustomer.user_id, rejectReason.trim() || undefined);
      setSuccessMessage(`Customer ${selectedCustomer.legal_name} driving verification rejected.`);
      setSelectedCustomer(null);
      await fetchCustomers();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to reject customer verification.';
      setDecisionError(msg);
    } finally {
      setIsDecisionLoading(false);
    }
  };

  return (
    <div style={{ maxWidth: '1200px', margin: '0 auto', padding: '2rem 1rem' }}>
      {/* Header */}
      <div style={{ marginBottom: '1.5rem' }}>
        <h1 style={{ fontSize: '2rem', fontWeight: '700', color: 'var(--secondary)' }}>
          Platform Verification Queues
        </h1>
        <p style={{ color: 'var(--text-secondary)', marginTop: '0.25rem' }}>
          Authoritative review workflow for driver partner onboarding, vehicle listings, and customer self-drive eligibility.
        </p>
      </div>

      {/* Global Alerts */}
      {successMessage && (
        <div style={{ padding: '1rem', backgroundColor: '#ecfdf5', border: '1px solid #a7f3d0', borderRadius: '0.375rem', color: '#065f46', marginBottom: '1.5rem' }}>
          ✓ {successMessage}
        </div>
      )}

      {errorMessage && (
        <ErrorAlert
          message={errorMessage}
          onRetry={() => loadDataForTab(activeTab)}
          className="mb-6"
        />
      )}

      {/* Verification Tabs */}
      <div style={{ display: 'flex', gap: '0.5rem', borderBottom: '2px solid #e2e8f0', marginBottom: '1.5rem' }}>
        <button
          onClick={() => { setActiveTab('DRIVERS'); setOffset(0); }}
          style={{
            padding: '0.75rem 1.25rem',
            fontWeight: 600,
            fontSize: '0.95rem',
            border: 'none',
            borderBottom: activeTab === 'DRIVERS' ? '3px solid #2563eb' : '3px solid transparent',
            backgroundColor: 'transparent',
            color: activeTab === 'DRIVERS' ? '#2563eb' : '#64748b',
            cursor: 'pointer',
          }}
        >
          🧑‍✈️ Driver Partners ({driversTotal})
        </button>
        <button
          onClick={() => { setActiveTab('CARS'); setOffset(0); }}
          style={{
            padding: '0.75rem 1.25rem',
            fontWeight: 600,
            fontSize: '0.95rem',
            border: 'none',
            borderBottom: activeTab === 'CARS' ? '3px solid #2563eb' : '3px solid transparent',
            backgroundColor: 'transparent',
            color: activeTab === 'CARS' ? '#2563eb' : '#64748b',
            cursor: 'pointer',
          }}
        >
          🚗 Vehicle Listings ({cars.length})
        </button>
        <button
          onClick={() => { setActiveTab('CUSTOMERS'); setOffset(0); }}
          style={{
            padding: '0.75rem 1.25rem',
            fontWeight: 600,
            fontSize: '0.95rem',
            border: 'none',
            borderBottom: activeTab === 'CUSTOMERS' ? '3px solid #2563eb' : '3px solid transparent',
            backgroundColor: 'transparent',
            color: activeTab === 'CUSTOMERS' ? '#2563eb' : '#64748b',
            cursor: 'pointer',
          }}
        >
          🪪 Customer Self-Drive ({customers.length})
        </button>
      </div>

      {isLoading ? (
        <div style={{ padding: '4rem 0', textAlign: 'center' }}>
          <LoadingSpinner size="lg" text="Loading verification queue..." />
        </div>
      ) : (
        <>
          {/* TAB 1: DRIVERS */}
          {activeTab === 'DRIVERS' && (
            <>
              {drivers.length === 0 ? (
                <div style={{ padding: '3rem', textAlign: 'center', backgroundColor: '#f8fafc', borderRadius: '0.5rem', border: '1px dashed #cbd5e1' }}>
                  <h3>✅ No Pending Driver Applications</h3>
                  <p style={{ color: '#64748b' }}>All driver partner applications have been reviewed.</p>
                </div>
              ) : (
                <div style={{ backgroundColor: '#ffffff', borderRadius: '0.5rem', border: '1px solid #e2e8f0', overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '0.875rem' }}>
                    <thead>
                      <tr style={{ backgroundColor: '#f8fafc', borderBottom: '1px solid #e2e8f0', color: '#64748b', textTransform: 'uppercase', fontSize: '0.75rem' }}>
                        <th style={{ padding: '0.875rem 1rem' }}>Applicant</th>
                        <th style={{ padding: '0.875rem 1rem' }}>License No.</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Expiry</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Experience</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Applied On</th>
                        <th style={{ padding: '0.875rem 1rem', textAlign: 'right' }}>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {drivers.map((d) => (
                        <tr key={d.profile_id} style={{ borderBottom: '1px solid #e2e8f0' }}>
                          <td style={{ padding: '1rem' }}>
                            <div style={{ fontWeight: '600' }}>{d.full_name}</div>
                            <div style={{ fontSize: '0.75rem', color: '#64748b' }}>{d.email} • {d.phone}</div>
                          </td>
                          <td style={{ padding: '1rem', fontFamily: 'monospace', fontWeight: '600' }}>{d.license_number}</td>
                          <td style={{ padding: '1rem', color: d.is_license_expired ? '#dc2626' : 'inherit' }}>
                            {d.license_expiry_date} {d.is_license_expired && '(Expired)'}
                          </td>
                          <td style={{ padding: '1rem' }}>{d.experience_years} yrs</td>
                          <td style={{ padding: '1rem', color: '#64748b' }}>{new Date(d.created_at).toLocaleDateString()}</td>
                          <td style={{ padding: '1rem', textAlign: 'right' }}>
                            <Button variant="primary" size="sm" onClick={() => { setSelectedDriver(d); setIsRejecting(false); setRejectReason(''); setDecisionError(null); }}>
                              Review
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}

          {/* TAB 2: CARS */}
          {activeTab === 'CARS' && (
            <>
              {cars.length === 0 ? (
                <div style={{ padding: '3rem', textAlign: 'center', backgroundColor: '#f8fafc', borderRadius: '0.5rem', border: '1px dashed #cbd5e1' }}>
                  <h3>✅ No Pending Vehicle Listings</h3>
                  <p style={{ color: '#64748b' }}>All owner-attached vehicles have been verified or resolved.</p>
                </div>
              ) : (
                <div style={{ backgroundColor: '#ffffff', borderRadius: '0.5rem', border: '1px solid #e2e8f0', overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '0.875rem' }}>
                    <thead>
                      <tr style={{ backgroundColor: '#f8fafc', borderBottom: '1px solid #e2e8f0', color: '#64748b', textTransform: 'uppercase', fontSize: '0.75rem' }}>
                        <th style={{ padding: '0.875rem 1rem' }}>Vehicle</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Plate No.</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Owner</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Location</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Fuel / Trans</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Submitted On</th>
                        <th style={{ padding: '0.875rem 1rem', textAlign: 'right' }}>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {cars.map((c) => (
                        <tr key={c.car_id} style={{ borderBottom: '1px solid #e2e8f0' }}>
                          <td style={{ padding: '1rem' }}>
                            <div style={{ fontWeight: '600' }}>{c.year} {c.make} {c.model}</div>
                            <div style={{ fontSize: '0.75rem', color: '#64748b' }}>{c.seating_capacity} seats • {c.color || 'Standard'}</div>
                          </td>
                          <td style={{ padding: '1rem', fontFamily: 'monospace', fontWeight: '600' }}>{c.license_plate}</td>
                          <td style={{ padding: '1rem' }}>
                            <div>{c.owner_name}</div>
                            <div style={{ fontSize: '0.75rem', color: '#64748b' }}>{c.owner_email}</div>
                          </td>
                          <td style={{ padding: '1rem' }}>{c.location_city}</td>
                          <td style={{ padding: '1rem' }}>{c.fuel_type} / {c.transmission}</td>
                          <td style={{ padding: '1rem', color: '#64748b' }}>{new Date(c.created_at).toLocaleDateString()}</td>
                          <td style={{ padding: '1rem', textAlign: 'right' }}>
                            <Button variant="primary" size="sm" onClick={() => { setSelectedCar(c); setIsRejecting(false); setRejectReason(''); setDecisionError(null); }}>
                              Review Car
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}

          {/* TAB 3: CUSTOMERS */}
          {activeTab === 'CUSTOMERS' && (
            <>
              {customers.length === 0 ? (
                <div style={{ padding: '3rem', textAlign: 'center', backgroundColor: '#f8fafc', borderRadius: '0.5rem', border: '1px dashed #cbd5e1' }}>
                  <h3>✅ No Pending Customer Driving Verifications</h3>
                  <p style={{ color: '#64748b' }}>All customer SELF_DRIVE applications have been verified or resolved.</p>
                </div>
              ) : (
                <div style={{ backgroundColor: '#ffffff', borderRadius: '0.5rem', border: '1px solid #e2e8f0', overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '0.875rem' }}>
                    <thead>
                      <tr style={{ backgroundColor: '#f8fafc', borderBottom: '1px solid #e2e8f0', color: '#64748b', textTransform: 'uppercase', fontSize: '0.75rem' }}>
                        <th style={{ padding: '0.875rem 1rem' }}>Customer</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Document Type</th>
                        <th style={{ padding: '0.875rem 1rem' }}>License Number</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Expiry Date</th>
                        <th style={{ padding: '0.875rem 1rem' }}>Submitted At</th>
                        <th style={{ padding: '0.875rem 1rem', textAlign: 'right' }}>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {customers.map((cust) => (
                        <tr key={cust.user_id} style={{ borderBottom: '1px solid #e2e8f0' }}>
                          <td style={{ padding: '1rem', fontWeight: '600' }}>{cust.legal_name}</td>
                          <td style={{ padding: '1rem' }}>{cust.identity_doc_type}</td>
                          <td style={{ padding: '1rem', fontFamily: 'monospace', fontWeight: '600' }}>{cust.license_number}</td>
                          <td style={{ padding: '1rem' }}>{cust.license_expiry_date}</td>
                          <td style={{ padding: '1rem', color: '#64748b' }}>{new Date(cust.submitted_at).toLocaleDateString()}</td>
                          <td style={{ padding: '1rem', textAlign: 'right' }}>
                            <Button variant="primary" size="sm" onClick={() => { setSelectedCustomer(cust); setIsRejecting(false); setRejectReason(''); setDecisionError(null); }}>
                              Review License
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </>
      )}

      {/* Driver Review Modal */}
      {selectedDriver && (
        <div style={{ position: 'fixed', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(15, 23, 42, 0.6)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: '1rem' }}>
          <div style={{ backgroundColor: '#ffffff', borderRadius: '0.5rem', maxWidth: '500px', width: '100%', padding: '2rem' }}>
            <h2>Driver Verification Review</h2>
            <p><strong>Name:</strong> {selectedDriver.full_name}</p>
            <p><strong>License:</strong> {selectedDriver.license_number}</p>
            <p><strong>Expiry:</strong> {selectedDriver.license_expiry_date}</p>
            <p><strong>Experience:</strong> {selectedDriver.experience_years} years</p>
            {decisionError && <ErrorAlert message={decisionError} className="my-3" />}
            {isRejecting ? (
              <div style={{ marginTop: '1rem' }}>
                <label className="form-label">Rejection Reason</label>
                <textarea className="form-input" rows={3} value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} placeholder="Reason for rejecting this driver..." />
                <div style={{ display: 'flex', gap: '0.5rem', marginTop: '1rem' }}>
                  <Button variant="danger" size="md" isLoading={isDecisionLoading} onClick={handleRejectDriver}>Confirm Rejection</Button>
                  <Button variant="outline" size="md" onClick={() => setIsRejecting(false)}>Back</Button>
                </div>
              </div>
            ) : (
              <div style={{ display: 'flex', gap: '0.5rem', marginTop: '1.5rem' }}>
                <Button variant="primary" size="md" isLoading={isDecisionLoading} onClick={handleApproveDriver}>Approve Driver</Button>
                <Button variant="danger" size="md" onClick={() => setIsRejecting(true)}>Reject</Button>
                <Button variant="outline" size="md" onClick={() => setSelectedDriver(null)}>Cancel</Button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Car Review Modal */}
      {selectedCar && (
        <div style={{ position: 'fixed', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(15, 23, 42, 0.6)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: '1rem' }}>
          <div style={{ backgroundColor: '#ffffff', borderRadius: '0.5rem', maxWidth: '500px', width: '100%', padding: '2rem' }}>
            <h2>Vehicle Listing Review</h2>
            <p><strong>Vehicle:</strong> {selectedCar.year} {selectedCar.make} {selectedCar.model}</p>
            <p><strong>Plate:</strong> {selectedCar.license_plate}</p>
            <p><strong>Owner:</strong> {selectedCar.owner_name} ({selectedCar.owner_email})</p>
            <p><strong>City:</strong> {selectedCar.location_city}</p>
            {user?.id === selectedCar.owner_id && (
              <div style={{ color: '#dc2626', fontWeight: 600, margin: '0.5rem 0' }}>
                ⚠️ Self-approval prohibited: Administrators cannot approve their own vehicles.
              </div>
            )}
            {decisionError && <ErrorAlert message={decisionError} className="my-3" />}
            {isRejecting ? (
              <div style={{ marginTop: '1rem' }}>
                <label className="form-label">Rejection Reason</label>
                <textarea className="form-input" rows={3} value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} placeholder="Reason for rejecting vehicle listing..." />
                <div style={{ display: 'flex', gap: '0.5rem', marginTop: '1rem' }}>
                  <Button variant="danger" size="md" isLoading={isDecisionLoading} onClick={handleRejectCar}>Confirm Rejection</Button>
                  <Button variant="outline" size="md" onClick={() => setIsRejecting(false)}>Back</Button>
                </div>
              </div>
            ) : (
              <div style={{ display: 'flex', gap: '0.5rem', marginTop: '1.5rem' }}>
                <Button variant="primary" size="md" isLoading={isDecisionLoading} disabled={user?.id === selectedCar.owner_id} onClick={handleApproveCar}>Approve Listing</Button>
                <Button variant="danger" size="md" disabled={user?.id === selectedCar.owner_id} onClick={() => setIsRejecting(true)}>Reject</Button>
                <Button variant="outline" size="md" onClick={() => setSelectedCar(null)}>Cancel</Button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Customer Review Modal */}
      {selectedCustomer && (
        <div style={{ position: 'fixed', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(15, 23, 42, 0.6)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: '1rem' }}>
          <div style={{ backgroundColor: '#ffffff', borderRadius: '0.5rem', maxWidth: '500px', width: '100%', padding: '2rem' }}>
            <h2>Customer Driving Eligibility Review</h2>
            <p><strong>Legal Name:</strong> {selectedCustomer.legal_name}</p>
            <p><strong>Document Type:</strong> {selectedCustomer.identity_doc_type}</p>
            <p><strong>License Number:</strong> {selectedCustomer.license_number}</p>
            <p><strong>Expiry Date:</strong> {selectedCustomer.license_expiry_date}</p>
            {user?.id === selectedCustomer.user_id && (
              <div style={{ color: '#dc2626', fontWeight: 600, margin: '0.5rem 0' }}>
                ⚠️ Self-approval prohibited: Administrators cannot approve their own application.
              </div>
            )}
            {decisionError && <ErrorAlert message={decisionError} className="my-3" />}
            {isRejecting ? (
              <div style={{ marginTop: '1rem' }}>
                <label className="form-label">Rejection Reason</label>
                <textarea className="form-input" rows={3} value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} placeholder="Reason for rejecting driving eligibility..." />
                <div style={{ display: 'flex', gap: '0.5rem', marginTop: '1rem' }}>
                  <Button variant="danger" size="md" isLoading={isDecisionLoading} onClick={handleRejectCustomer}>Confirm Rejection</Button>
                  <Button variant="outline" size="md" onClick={() => setIsRejecting(false)}>Back</Button>
                </div>
              </div>
            ) : (
              <div style={{ display: 'flex', gap: '0.5rem', marginTop: '1.5rem' }}>
                <Button variant="primary" size="md" isLoading={isDecisionLoading} disabled={user?.id === selectedCustomer.user_id} onClick={handleApproveCustomer}>Approve Self-Drive</Button>
                <Button variant="danger" size="md" disabled={user?.id === selectedCustomer.user_id} onClick={() => setIsRejecting(true)}>Reject</Button>
                <Button variant="outline" size="md" onClick={() => setSelectedCustomer(null)}>Cancel</Button>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export default AdminDriversPage;
