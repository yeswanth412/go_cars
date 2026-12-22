import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  getOwnerCars,
  getOwnerProfile,
  createOwnerProfile,
  updateOwnerProfile,
  submitOwnerProfile,
  submitOwnerCar,
  setOwnerCarAvailability,
  getCarMaintenanceBlocks,
  createCarMaintenanceBlock,
  deleteCarMaintenanceBlock,
  getOwnerCarDocuments,
  uploadOwnerCarDocument,
  deleteOwnerCarDocument,
  getOwnerCarBookings,
  getOwnerActiveTrips,
  getOwnerCompletedTrips,
  getOwnerEarnings,
} from '../api/owner';
import { uploadDocument } from '../api/documents';
import type {
  OwnerCar,
  OwnerProfile,
  OwnerTripSummary,
  CarMaintenanceBlock,
  OwnerCarDocument,
} from '../types/owner';
import type { BookingDetail } from '../types/bookings';
import type { OwnerEarningsSummaryResponse } from '../types/earnings';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import StatusBadge from '../components/common/StatusBadge';
import { CarIcon, PlusIcon } from '../components/common/Icons';

export const OwnerDashboardPage: React.FC = () => {
  const [cars, setCars] = useState<OwnerCar[]>([]);
  const [profile, setProfile] = useState<OwnerProfile | null>(null);
  const [activeTrips, setActiveTrips] = useState<OwnerTripSummary[]>([]);
  const [completedTrips, setCompletedTrips] = useState<OwnerTripSummary[]>([]);
  const [earnings, setEarnings] = useState<OwnerEarningsSummaryResponse | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Onboarding / Edit Profile modal state
  const [showProfileModal, setShowProfileModal] = useState<boolean>(false);
  const [businessName, setBusinessName] = useState<string>('');
  const [businessType, setBusinessType] = useState<string>('INDIVIDUAL');
  const [panNumber, setPanNumber] = useState<string>('');
  const [gstNumber, setGstNumber] = useState<string>('');
  const [addressLine1, setAddressLine1] = useState<string>('');
  const [city, setCity] = useState<string>('Hyderabad');
  const [stateName, setStateName] = useState<string>('Telangana');
  const [postalCode, setPostalCode] = useState<string>('500081');
  const [idProofFile, setIdProofFile] = useState<File | null>(null);
  const [addressProofFile, setAddressProofFile] = useState<File | null>(null);
  const [savingProfile, setSavingProfile] = useState<boolean>(false);

  // Maintenance block modal state (list + create + delete)
  const [maintCar, setMaintCar] = useState<OwnerCar | null>(null);
  const [maintBlocks, setMaintBlocks] = useState<CarMaintenanceBlock[]>([]);
  const [maintStart, setMaintStart] = useState<string>(() => {
    const d = new Date(Date.now() + 2 * 86400000);
    return d.toISOString().slice(0, 16);
  });
  const [maintEnd, setMaintEnd] = useState<string>(() => {
    const d = new Date(Date.now() + 3 * 86400000);
    return d.toISOString().slice(0, 16);
  });
  const [maintReason, setMaintReason] = useState<string>('Periodic maintenance service');
  const [savingMaint, setSavingMaint] = useState<boolean>(false);

  // Vehicle Compliance Documents modal state
  const [docsCar, setDocsCar] = useState<OwnerCar | null>(null);
  const [carDocs, setCarDocs] = useState<OwnerCarDocument[]>([]);
  const [carDocType, setCarDocType] = useState<string>('RC');
  const [carDocNumber, setCarDocNumber] = useState<string>('');
  const [carDocExpiry, setCarDocExpiry] = useState<string>('2028-12-31');
  const [carDocFile, setCarDocFile] = useState<File | null>(null);
  const [savingDoc, setSavingDoc] = useState<boolean>(false);

  // Vehicle Bookings modal state
  const [bookingsCar, setBookingsCar] = useState<OwnerCar | null>(null);
  const [carBookings, setCarBookings] = useState<BookingDetail[]>([]);
  const [loadingCarBookings, setLoadingCarBookings] = useState<boolean>(false);

  useEffect(() => {
    loadDashboard();
  }, []);

  async function loadDashboard() {
    setLoading(true);
    setError(null);
    try {
      const [carsData, earningsData, activeData, completedData] = await Promise.all([
        getOwnerCars(),
        getOwnerEarnings().catch(() => null),
        getOwnerActiveTrips().catch(() => []),
        getOwnerCompletedTrips().catch(() => []),
      ]);
      setCars(carsData.items || []);
      setEarnings(earningsData);
      setActiveTrips(activeData || []);
      setCompletedTrips(completedData || []);

      try {
        const prof = await getOwnerProfile();
        setProfile(prof);
      } catch {
        setProfile(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load owner dashboard.');
    } finally {
      setLoading(false);
    }
  }

  const openProfileModal = () => {
    if (profile) {
      setBusinessName(profile.business_name || '');
      setBusinessType(profile.business_type || 'INDIVIDUAL');
      setPanNumber(profile.pan_number || '');
      setGstNumber(profile.gst_number || '');
      setAddressLine1(profile.address_line1 || '');
      setCity(profile.city || 'Hyderabad');
      setStateName(profile.state || 'Telangana');
      setPostalCode(profile.postal_code || '500081');
    }
    setIdProofFile(null);
    setAddressProofFile(null);
    setShowProfileModal(true);
  };

  const handleProfileSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingProfile(true);
    setError(null);
    try {
      let idProofDocId = profile?.id_proof_doc_id || undefined;
      let addressProofDocId = profile?.address_proof_doc_id || undefined;

      if (idProofFile) {
        const up = await uploadDocument(idProofFile, 'OWNER_ID_PROOF');
        idProofDocId = up.id;
      }
      if (addressProofFile) {
        const up = await uploadDocument(addressProofFile, 'OWNER_ADDRESS_PROOF');
        addressProofDocId = up.id;
      }

      const payload = {
        business_name: businessName.trim() || undefined,
        business_type: businessType,
        pan_number: panNumber.trim().toUpperCase() || undefined,
        gst_number: gstNumber.trim().toUpperCase() || undefined,
        address_line1: addressLine1.trim() || undefined,
        city: city.trim() || undefined,
        state: stateName.trim() || undefined,
        postal_code: postalCode.trim() || undefined,
        id_proof_doc_id: idProofDocId,
        address_proof_doc_id: addressProofDocId,
      };

      const saved = profile
        ? await updateOwnerProfile(payload)
        : await createOwnerProfile(payload);
      setProfile(saved);
      setShowProfileModal(false);
      setSuccessMsg(profile ? 'Owner business profile updated successfully!' : 'Owner business profile registered successfully!');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save owner profile.');
    } finally {
      setSavingProfile(false);
    }
  };

  const handleToggleAvailability = async (carId: string, currentStatus: boolean) => {
    setError(null);
    try {
      const updated = await setOwnerCarAvailability(carId, !currentStatus);
      setCars(cars.map((c) => (c.id === carId ? { ...c, is_available: updated.is_available } : c)));
      setSuccessMsg(`Vehicle availability updated to ${updated.is_available ? 'ONLINE' : 'OFFLINE'}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to toggle availability.');
    }
  };

  const handleSubmitCarForVerification = async (car: OwnerCar) => {
    setError(null);
    try {
      const updated = await submitOwnerCar(car.id);
      setCars(cars.map((c) => (c.id === car.id ? updated : c)));
      setSuccessMsg(`${car.make} ${car.model} submitted for administrator verification.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit vehicle for verification.');
    }
  };

  const handleSubmitProfileForReview = async () => {
    setError(null);
    try {
      const res = await submitOwnerProfile();
      setProfile(res);
      setSuccessMsg('Profile submitted for admin approval.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Submission failed.');
    }
  };

  const openMaintenanceModal = async (car: OwnerCar) => {
    setMaintCar(car);
    try {
      const blocks = await getCarMaintenanceBlocks(car.id);
      setMaintBlocks(blocks || []);
    } catch {
      setMaintBlocks([]);
    }
  };

  const handleMaintenanceSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!maintCar) return;
    setSavingMaint(true);
    setError(null);
    try {
      const block = await createCarMaintenanceBlock(maintCar.id, {
        start_time: new Date(maintStart).toISOString(),
        end_time: new Date(maintEnd).toISOString(),
        reason: maintReason.trim(),
      });
      setMaintBlocks([block, ...maintBlocks]);
      setSuccessMsg(`Maintenance block scheduled for ${maintCar.make} ${maintCar.model}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to schedule maintenance block.');
    } finally {
      setSavingMaint(false);
    }
  };

  const handleDeleteMaintenance = async (blockId: string) => {
    if (!maintCar) return;
    setError(null);
    try {
      await deleteCarMaintenanceBlock(maintCar.id, blockId);
      setMaintBlocks(maintBlocks.filter((b) => b.id !== blockId));
      setSuccessMsg('Maintenance block removed.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove maintenance block.');
    }
  };

  const openCarDocsModal = async (car: OwnerCar) => {
    setDocsCar(car);
    setCarDocFile(null);
    setCarDocNumber('');
    try {
      const docs = await getOwnerCarDocuments(car.id);
      setCarDocs(docs || []);
    } catch {
      setCarDocs([]);
    }
  };

  const handleCarDocSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!docsCar) return;
    if (!carDocFile) {
      setError('Please attach a PDF, PNG, or JPEG scan of the vehicle compliance document.');
      return;
    }
    setSavingDoc(true);
    setError(null);
    try {
      const uploaded = await uploadDocument(carDocFile, `CAR_${carDocType}`);
      const doc = await uploadOwnerCarDocument(docsCar.id, {
        doc_type: carDocType,
        document_id: uploaded.id,
        document_number: carDocNumber.trim() || undefined,
        expiry_date: carDocExpiry || undefined,
      });
      setCarDocs([doc, ...carDocs]);
      setCarDocFile(null);
      setCarDocNumber('');
      setSuccessMsg(`Uploaded ${carDocType} document for ${docsCar.make} ${docsCar.model}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to upload vehicle document.');
    } finally {
      setSavingDoc(false);
    }
  };

  const handleDeleteCarDoc = async (docId: string) => {
    if (!docsCar) return;
    setError(null);
    try {
      await deleteOwnerCarDocument(docsCar.id, docId);
      setCarDocs(carDocs.filter((d) => d.id !== docId));
      setSuccessMsg('Vehicle document removed.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete vehicle document.');
    }
  };

  const openCarBookingsModal = async (car: OwnerCar) => {
    setBookingsCar(car);
    setLoadingCarBookings(true);
    try {
      const list = await getOwnerCarBookings(car.id);
      setCarBookings(list || []);
    } catch {
      setCarBookings([]);
    } finally {
      setLoadingCarBookings(false);
    }
  };

  if (loading) {
    return (
      <div className="container" style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner size="lg" text="Loading owner portal..." />
      </div>
    );
  }

  const activeCars = cars.filter((c) => c.is_available && c.is_active);

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      {/* Header */}
      <div className="dashboard-header" style={{ marginBottom: '2rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>
            Owner Fleet & Earnings Portal
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.35rem' }}>
            Manage vehicles, compliance documents, maintenance schedules, bookings, and double-entry settlements. Rental pricing is platform-controlled.
          </p>
        </div>
        <div style={{ display: 'flex', gap: '0.65rem', flexWrap: 'wrap' }}>
          <Button variant="outline" size="sm" onClick={openProfileModal}>
            {profile ? 'Edit Owner Profile' : 'Setup Owner Profile'}
          </Button>
          <Link to="/owner/cars" className="btn btn-primary btn-sm">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
              <PlusIcon size={16} />
              <span>Manage Fleet</span>
            </span>
          </Link>
          <Link to="/owner/earnings" className="btn btn-outline btn-sm">
            Settlement Ledger
          </Link>
        </div>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
      {successMsg && (
        <div className="alert alert-success" style={{ marginBottom: '1.5rem', padding: '1rem', borderRadius: 'var(--radius-sm)' }}>
          {successMsg}
        </div>
      )}

      {/* Onboarding / Business Profile Banner */}
      {!profile ? (
        <div
          className="card"
          style={{
            padding: '1.5rem',
            marginBottom: '2rem',
            border: '1.5px solid var(--primary)',
            backgroundColor: 'rgba(225, 29, 72, 0.04)',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '1rem',
          }}
        >
          <div>
            <h3 style={{ margin: '0 0 0.35rem', color: 'var(--text-main)' }}>
              Complete Owner Business & Compliance Profile
            </h3>
            <p style={{ margin: 0, fontSize: '0.875rem', color: 'var(--text-muted)' }}>
              Provide your business details, address, PAN/GST, and identity documents to verify your owner account.
            </p>
          </div>
          <Button variant="primary" onClick={openProfileModal}>
            Setup Owner Profile
          </Button>
        </div>
      ) : (
        <div
          className={profile.verification_status === 'APPROVED' ? 'card' : 'alert alert-warning'}
          style={{
            marginBottom: '2rem',
            padding: '1rem 1.25rem',
            borderRadius: 'var(--radius-sm)',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '1rem',
          }}
        >
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <strong>Owner Profile: {profile.business_name || profile.business_type}</strong>
              <StatusBadge status={profile.verification_status} />
            </div>
            <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginTop: '0.25rem' }}>
              {profile.city || 'City N/A'} • PAN: {profile.pan_number || 'Not provided'}
              {profile.id_proof_doc_id ? ' • ID Proof Uploaded' : ''}
            </div>
          </div>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <Button variant="outline" size="sm" onClick={openProfileModal}>
              Edit / Upload Proofs
            </Button>
            {['NOT_STARTED', 'DRAFT', 'REJECTED'].includes(profile.verification_status) && (
              <Button variant="primary" size="sm" onClick={handleSubmitProfileForReview}>
                Submit for Admin Verification
              </Button>
            )}
          </div>
        </div>
      )}

      {/* KPI Stats */}
      <div
        className="kpi-grid"
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
          gap: '1.25rem',
          marginBottom: '2rem',
        }}
      >
        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>Total Vehicles</span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: 'var(--text-main)' }}>{cars.length}</div>
        </div>
        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>Available for Rent</span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: '#16a34a' }}>{activeCars.length}</div>
        </div>
        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>Active / Completed Trips</span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: '#0284c7' }}>
            {activeTrips.length} / {completedTrips.length}
          </div>
        </div>
        <div className="card" style={{ padding: '1.25rem' }}>
          <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 500 }}>Net Payable Earnings</span>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, margin: '0.5rem 0 0', color: 'var(--primary)' }}>
            ₹{parseFloat(earnings?.remaining_payable_amount || '0').toLocaleString('en-IN')}
          </div>
        </div>
      </div>

      {/* Fleet Overview List */}
      <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem', flexWrap: 'wrap', gap: '0.5rem' }}>
          <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0, color: 'var(--text-main)' }}>
            Your Vehicle Fleet
          </h2>
          <Link to="/owner/cars" style={{ fontSize: '0.9rem', color: 'var(--primary)', fontWeight: 600 }}>
            Register Cars & Manage Photos →
          </Link>
        </div>

        {cars.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '2.5rem 1rem', color: 'var(--text-muted)' }}>
            <CarIcon size={40} color="var(--border-color)" />
            <p style={{ marginTop: '0.75rem' }}>No vehicles registered under your account yet.</p>
            <Link to="/owner/cars" className="btn btn-primary btn-sm" style={{ marginTop: '0.5rem' }}>
              Register First Vehicle
            </Link>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            {cars.map((car) => (
              <div
                key={car.id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '1rem',
                  border: '1px solid var(--border-color)',
                  borderRadius: 'var(--radius-sm)',
                  flexWrap: 'wrap',
                  gap: '1rem',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
                  <div style={{ width: '44px', height: '44px', borderRadius: 'var(--radius-sm)', backgroundColor: 'var(--bg-secondary)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                    <CarIcon size={24} color="var(--primary)" />
                  </div>
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                      <strong style={{ color: 'var(--text-main)' }}>{car.year} {car.make} {car.model}</strong>
                      {car.verification_status && <StatusBadge status={car.verification_status} />}
                    </div>
                    <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                      {car.license_plate} • {car.location_city} • {car.transmission}
                    </div>
                  </div>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                  <span className={`badge ${car.is_available ? 'badge-success' : 'badge-secondary'}`}>
                    {car.is_available ? 'Online' : 'Offline'}
                  </span>
                  {car.verification_status && ['DRAFT', 'REJECTED'].includes(car.verification_status) && (
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => handleSubmitCarForVerification(car)}
                    >
                      Submit for Approval
                    </button>
                  )}
                  <button type="button" className="btn btn-outline btn-sm" onClick={() => handleToggleAvailability(car.id, car.is_available)}>
                    {car.is_available ? 'Go Offline' : 'Go Online'}
                  </button>
                  <button type="button" className="btn btn-outline btn-sm" onClick={() => openCarDocsModal(car)}>
                    Documents
                  </button>
                  <button type="button" className="btn btn-outline btn-sm" onClick={() => openMaintenanceModal(car)}>
                    Schedule Maintenance
                  </button>
                  <button type="button" className="btn btn-outline btn-sm" onClick={() => openCarBookingsModal(car)}>
                    Bookings
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Active & Recent Fleet Trips */}
      {(activeTrips.length > 0 || completedTrips.length > 0) && (
        <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem' }}>
          <h2 style={{ fontSize: '1.2rem', fontWeight: 700, margin: '0 0 1rem', color: 'var(--text-main)' }}>
            Fleet Trip Activity ({activeTrips.length} Active, {completedTrips.length} Completed)
          </h2>
          <div style={{ overflowX: 'auto' }}>
            <table className="table" style={{ width: '100%', fontSize: '0.85rem' }}>
              <thead>
                <tr>
                  <th>Booking</th>
                  <th>Vehicle</th>
                  <th>Type</th>
                  <th>Schedule</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {[...activeTrips, ...completedTrips.slice(0, 10)].map((t) => (
                  <tr key={t.booking_id}>
                    <td style={{ fontFamily: 'monospace' }}>{t.booking_id.slice(0, 8)}...</td>
                    <td>{t.car_make_model} ({t.license_plate})</td>
                    <td><span className="badge badge-info">{t.booking_type}</span></td>
                    <td>{new Date(t.start_time).toLocaleDateString('en-IN')}</td>
                    <td><StatusBadge status={t.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Owner Profile Modal */}
      {showProfileModal && (
        <div className="modal-backdrop">
          <div className="modal-card" style={{ maxWidth: '580px' }}>
            <div className="modal-header">
              <h3>{profile ? 'Update Owner Business Profile' : 'Register Owner Business Profile'}</h3>
              <button className="modal-close-btn" onClick={() => setShowProfileModal(false)} disabled={savingProfile}>✕</button>
            </div>

            <form onSubmit={handleProfileSubmit}>
              <div className="responsive-form-grid" style={{ marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="business-name">Business / Trade Name</label>
                  <input id="business-name" type="text" className="form-input" placeholder="e.g. Apex Fleet Services" value={businessName} onChange={(e) => setBusinessName(e.target.value)} />
                </div>
                <div className="form-group">
                  <label className="form-label" htmlFor="business-type">Business Type</label>
                  <select id="business-type" className="form-input" value={businessType} onChange={(e) => setBusinessType(e.target.value)}>
                    <option value="INDIVIDUAL">Individual Owner</option>
                    <option value="COMPANY">Registered Company</option>
                    <option value="FLEET_OPERATOR">Fleet Operator</option>
                  </select>
                </div>
              </div>

              <div className="responsive-form-grid" style={{ marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="pan-number">PAN Number</label>
                  <input id="pan-number" type="text" className="form-input" placeholder="e.g. ABCDE1234F" value={panNumber} onChange={(e) => setPanNumber(e.target.value)} />
                </div>
                <div className="form-group">
                  <label className="form-label" htmlFor="gst-number">GSTIN (Optional)</label>
                  <input id="gst-number" type="text" className="form-input" placeholder="e.g. 36ABCDE1234F1Z5" value={gstNumber} onChange={(e) => setGstNumber(e.target.value)} />
                </div>
              </div>

              <div className="form-group" style={{ marginBottom: '1rem' }}>
                <label className="form-label" htmlFor="address-line1">Operating Address</label>
                <input id="address-line1" type="text" className="form-input" placeholder="e.g. Plot 42, Jubilee Hills" value={addressLine1} onChange={(e) => setAddressLine1(e.target.value)} />
              </div>

              <div className="responsive-form-grid" style={{ marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="owner-city">City</label>
                  <input id="owner-city" type="text" className="form-input" value={city} onChange={(e) => setCity(e.target.value)} />
                </div>
                <div className="form-group">
                  <label className="form-label" htmlFor="owner-state">State</label>
                  <input id="owner-state" type="text" className="form-input" value={stateName} onChange={(e) => setStateName(e.target.value)} />
                </div>
                <div className="form-group">
                  <label className="form-label" htmlFor="owner-postal">Postal Code</label>
                  <input id="owner-postal" type="text" className="form-input" value={postalCode} onChange={(e) => setPostalCode(e.target.value)} />
                </div>
              </div>

              <div className="responsive-form-grid" style={{ marginBottom: '1.25rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="owner-id-proof">Identity Proof (PDF/PNG/JPG)</label>
                  <input id="owner-id-proof" type="file" accept=".pdf,.png,.jpg,.jpeg" className="form-input" onChange={(e) => setIdProofFile(e.target.files?.[0] || null)} />
                </div>
                <div className="form-group">
                  <label className="form-label" htmlFor="owner-addr-proof">Address Proof (PDF/PNG/JPG)</label>
                  <input id="owner-addr-proof" type="file" accept=".pdf,.png,.jpg,.jpeg" className="form-input" onChange={(e) => setAddressProofFile(e.target.files?.[0] || null)} />
                </div>
              </div>

              <div className="modal-actions">
                <Button type="button" variant="outline" onClick={() => setShowProfileModal(false)} disabled={savingProfile}>Cancel</Button>
                <Button type="submit" variant="primary" isLoading={savingProfile}>Save Owner Profile</Button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Maintenance Scheduling & Blocks Modal */}
      {maintCar && (
        <div className="modal-backdrop">
          <div className="modal-card" style={{ maxWidth: '540px' }}>
            <div className="modal-header">
              <h3>Schedule Maintenance ({maintCar.make} {maintCar.model})</h3>
              <button className="modal-close-btn" onClick={() => setMaintCar(null)} disabled={savingMaint}>✕</button>
            </div>
            <form onSubmit={handleMaintenanceSubmit} style={{ marginBottom: '1.25rem' }}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="maint-start">Start Time *</label>
                  <input id="maint-start" type="datetime-local" className="form-input" value={maintStart} onChange={(e) => setMaintStart(e.target.value)} required />
                </div>
                <div className="form-group">
                  <label className="form-label" htmlFor="maint-end">End Time *</label>
                  <input id="maint-end" type="datetime-local" className="form-input" value={maintEnd} onChange={(e) => setMaintEnd(e.target.value)} required />
                </div>
              </div>
              <div className="form-group" style={{ marginBottom: '1rem' }}>
                <label className="form-label" htmlFor="maint-reason">Maintenance Reason *</label>
                <input id="maint-reason" type="text" className="form-input" value={maintReason} onChange={(e) => setMaintReason(e.target.value)} required />
              </div>
              <div className="modal-actions">
                <Button type="button" variant="outline" onClick={() => setMaintCar(null)} disabled={savingMaint}>Close</Button>
                <Button type="submit" variant="primary" isLoading={savingMaint}>Confirm Maintenance Block</Button>
              </div>
            </form>

            {maintBlocks.length > 0 && (
              <div style={{ borderTop: '1px solid var(--border-color)', paddingTop: '1rem' }}>
                <strong style={{ display: 'block', marginBottom: '0.5rem', fontSize: '0.9rem' }}>
                  Scheduled Blocks ({maintBlocks.length})
                </strong>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', maxHeight: '180px', overflowY: 'auto' }}>
                  {maintBlocks.map((b) => (
                    <div key={b.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.8rem', padding: '0.5rem', background: 'var(--bg-secondary)', borderRadius: 'var(--radius-sm)' }}>
                      <div>
                        <strong>{b.reason}</strong>
                        <div style={{ color: 'var(--text-muted)' }}>
                          {new Date(b.start_time).toLocaleDateString()} → {new Date(b.end_time).toLocaleDateString()}
                        </div>
                      </div>
                      <Button type="button" variant="outline" size="sm" onClick={() => handleDeleteMaintenance(b.id)}>Remove</Button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Vehicle Compliance Documents Modal */}
      {docsCar && (
        <div className="modal-backdrop">
          <div className="modal-card" style={{ maxWidth: '560px' }}>
            <div className="modal-header">
              <h3>Vehicle Documents ({docsCar.make} {docsCar.model})</h3>
              <button className="modal-close-btn" onClick={() => setDocsCar(null)}>✕</button>
            </div>
            <form onSubmit={handleCarDocSubmit} style={{ marginBottom: '1.25rem' }}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '0.75rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="car-doc-type">Document Type *</label>
                  <select id="car-doc-type" className="form-input" value={carDocType} onChange={(e) => setCarDocType(e.target.value)}>
                    <option value="RC">Registration Certificate (RC)</option>
                    <option value="INSURANCE">Comprehensive Insurance</option>
                    <option value="PUC">Pollution Under Control (PUC)</option>
                    <option value="PERMIT">Commercial Permit</option>
                  </select>
                </div>
                <div className="form-group">
                  <label className="form-label" htmlFor="car-doc-num">Document / Policy #</label>
                  <input id="car-doc-num" type="text" className="form-input" value={carDocNumber} onChange={(e) => setCarDocNumber(e.target.value)} placeholder="e.g. INS-2026-8812" />
                </div>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="car-doc-exp">Expiry Date</label>
                  <input id="car-doc-exp" type="date" className="form-input" value={carDocExpiry} onChange={(e) => setCarDocExpiry(e.target.value)} />
                </div>
                <div className="form-group">
                  <label className="form-label" htmlFor="car-doc-file">Attach Scan (PDF/PNG/JPG)</label>
                  <input id="car-doc-file" type="file" accept=".pdf,.png,.jpg,.jpeg" className="form-input" onChange={(e) => setCarDocFile(e.target.files?.[0] || null)} />
                </div>
              </div>
              <div className="modal-actions">
                <Button type="button" variant="outline" onClick={() => setDocsCar(null)}>Close</Button>
                <Button type="submit" variant="primary" isLoading={savingDoc}>Upload Vehicle Document</Button>
              </div>
            </form>

            <div style={{ borderTop: '1px solid var(--border-color)', paddingTop: '0.85rem' }}>
              <strong style={{ display: 'block', marginBottom: '0.5rem', fontSize: '0.9rem' }}>
                Uploaded Compliance Documents ({carDocs.length})
              </strong>
              {carDocs.length === 0 ? (
                <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', margin: 0 }}>No compliance documents attached yet.</p>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', maxHeight: '200px', overflowY: 'auto' }}>
                  {carDocs.map((d) => (
                    <div key={d.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.82rem', padding: '0.5rem', background: 'var(--bg-secondary)', borderRadius: 'var(--radius-sm)' }}>
                      <div>
                        <strong>{d.doc_type}</strong> {d.document_number ? `• ${d.document_number}` : ''}
                        <div style={{ color: 'var(--text-muted)' }}>
                          Status: {d.verification_status} {d.expiry_date ? `• Exp: ${d.expiry_date}` : ''}
                        </div>
                      </div>
                      <Button type="button" variant="outline" size="sm" onClick={() => handleDeleteCarDoc(d.id)}>Delete</Button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Vehicle Bookings Visibility Modal */}
      {bookingsCar && (
        <div className="modal-backdrop">
          <div className="modal-card" style={{ maxWidth: '600px' }}>
            <div className="modal-header">
              <h3>Bookings for {bookingsCar.year} {bookingsCar.make} {bookingsCar.model}</h3>
              <button className="modal-close-btn" onClick={() => setBookingsCar(null)}>✕</button>
            </div>
            {loadingCarBookings ? (
              <LoadingSpinner size="md" text="Loading vehicle bookings..." />
            ) : carBookings.length === 0 ? (
              <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem' }}>No bookings recorded for this vehicle yet.</p>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem', maxHeight: '340px', overflowY: 'auto' }}>
                {carBookings.map((b) => (
                  <div key={b.id} style={{ padding: '0.75rem', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-sm)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                    <div>
                      <div style={{ fontWeight: 700, fontSize: '0.85rem' }}>#{b.id.slice(0, 8)} • {b.booking_type}</div>
                      <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                        {new Date(b.start_time).toLocaleDateString()} → {new Date(b.end_time).toLocaleDateString()} ({b.pickup_location})
                      </div>
                    </div>
                    <StatusBadge status={b.status} />
                  </div>
                ))}
              </div>
            )}
            <div className="modal-actions" style={{ marginTop: '1rem' }}>
              <Button type="button" variant="outline" onClick={() => setBookingsCar(null)}>Close</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default OwnerDashboardPage;
