import React, { useEffect, useState } from 'react';
import {
  getOwnerCars,
  createOwnerCar,
  updateOwnerCar,
  deleteOwnerCar,
  getOwnerEarnings,
  uploadOwnerCarImages,
  getOwnerCarImages,
  setPrimaryOwnerCarImage,
  deleteOwnerCarImage,
} from '../api/owner';
import type { OwnerCar, OwnerCarCreateData, OwnerCarUpdateData } from '../types/owner';
import type { CarImage } from '../types/cars';
import type { OwnerEarningsSummaryResponse } from '../types/earnings';
import { getImageUrl } from '../utils/imageUrl';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';
import LoadingSpinner from '../components/common/LoadingSpinner';

export const OwnerCarsPage: React.FC = () => {
  const [activeTab, setActiveTab] = useState<'fleet' | 'earnings'>('fleet');
  const [cars, setCars] = useState<OwnerCar[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  // Earnings state
  const [earningsData, setEarningsData] = useState<OwnerEarningsSummaryResponse | null>(null);
  const [isLoadingEarnings, setIsLoadingEarnings] = useState<boolean>(false);
  const [earningsError, setEarningsError] = useState<string | null>(null);

  // Create form modal state
  const [isFormOpen, setIsFormOpen] = useState<boolean>(false);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Create form inputs
  const [make, setMake] = useState<string>('');
  const [model, setModel] = useState<string>('');
  const [year, setYear] = useState<number>(new Date().getFullYear());
  const [licensePlate, setLicensePlate] = useState<string>('');
  const [vin, setVin] = useState<string>('');
  const [color, setColor] = useState<string>('');
  const [seatingCapacity, setSeatingCapacity] = useState<number>(5);
  const [fuelType, setFuelType] = useState<string>('PETROL');
  const [transmission, setTransmission] = useState<string>('AUTOMATIC');
  const [locationCity, setLocationCity] = useState<string>('Hyderabad');

  // Vehicle Photos state for Create Form
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [previewItems, setPreviewItems] = useState<{ file: File; url: string; isPrimary: boolean }[]>([]);
  const [photoError, setPhotoError] = useState<string | null>(null);
  const [photoUploadProgress, setPhotoUploadProgress] = useState<string | null>(null);

  // Edit modal state
  const [editingCar, setEditingCar] = useState<OwnerCar | null>(null);
  const [isEditSubmitting, setIsEditSubmitting] = useState<boolean>(false);
  const [editError, setEditError] = useState<string | null>(null);
  const [editMake, setEditMake] = useState<string>('');
  const [editModel, setEditModel] = useState<string>('');
  const [editYear, setEditYear] = useState<number>(new Date().getFullYear());
  const [editLicensePlate, setEditLicensePlate] = useState<string>('');
  const [editVin, setEditVin] = useState<string>('');
  const [editColor, setEditColor] = useState<string>('');
  const [editSeatingCapacity, setEditSeatingCapacity] = useState<number>(5);
  const [editFuelType, setEditFuelType] = useState<string>('PETROL');
  const [editTransmission, setEditTransmission] = useState<string>('AUTOMATIC');
  const [editLocationCity, setEditLocationCity] = useState<string>('');
  const [editIsAvailable, setEditIsAvailable] = useState<boolean>(true);
  const [editIsActive, setEditIsActive] = useState<boolean>(true);

  // Vehicle Photos state for Edit Form
  const [editImages, setEditImages] = useState<CarImage[]>([]);
  const [isLoadingEditImages, setIsLoadingEditImages] = useState<boolean>(false);
  const [editPhotoError, setEditPhotoError] = useState<string | null>(null);
  const [isUploadingMorePhotos, setIsUploadingMorePhotos] = useState<boolean>(false);

  // Delete / Deactivate modal state
  const [deletingCar, setDeletingCar] = useState<OwnerCar | null>(null);
  const [isDeleteSubmitting, setIsDeleteSubmitting] = useState<boolean>(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const fetchCars = async () => {
    setIsLoading(true);
    setErrorMessage(null);
    try {
      const data = await getOwnerCars();
      setCars(data.items);
      setTotal(data.total);
    } catch (err: any) {
      setErrorMessage(err.message || 'Failed to load your vehicle fleet.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchCars();
  }, []);

  const fetchEarnings = async () => {
    setIsLoadingEarnings(true);
    setEarningsError(null);
    try {
      const data = await getOwnerEarnings();
      setEarningsData(data);
    } catch (err: any) {
      setEarningsError(err.message || 'Failed to load owner earnings and settlement data.');
    } finally {
      setIsLoadingEarnings(false);
    }
  };

  useEffect(() => {
    if (activeTab === 'earnings') {
      fetchEarnings();
    }
  }, [activeTab]);

  const resetForm = () => {
    setMake('');
    setModel('');
    setYear(new Date().getFullYear());
    setLicensePlate('');
    setVin('');
    setColor('');
    setSeatingCapacity(5);
    setFuelType('PETROL');
    setTransmission('AUTOMATIC');
    setLocationCity('Hyderabad');
    setFormError(null);
    previewItems.forEach((p) => URL.revokeObjectURL(p.url));
    setSelectedFiles([]);
    setPreviewItems([]);
    setPhotoError(null);
    setPhotoUploadProgress(null);
  };

  const handleOpenForm = () => {
    resetForm();
    setIsFormOpen(true);
    setSuccessMessage(null);
  };

  const handleCloseForm = () => {
    setIsFormOpen(false);
    resetForm();
  };

  const handleSelectFiles = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (!e.target.files) return;
    const newFiles = Array.from(e.target.files);
    e.target.value = '';
    setPhotoError(null);

    const allowedMimes = ['image/jpeg', 'image/png', 'image/webp'];
    const maxBytes = 5 * 1024 * 1024;

    const validNewFiles: File[] = [];
    for (const file of newFiles) {
      if (!allowedMimes.includes(file.type)) {
        setPhotoError(`"${file.name}" is not supported. Use JPG, PNG, or WebP.`);
        return;
      }
      if (file.size > maxBytes) {
        setPhotoError(`"${file.name}" exceeds the 5 MB file size limit.`);
        return;
      }
      validNewFiles.push(file);
    }

    if (selectedFiles.length + validNewFiles.length > 10) {
      setPhotoError('Maximum 10 photos allowed per vehicle.');
      return;
    }

    const updatedFiles = [...selectedFiles, ...validNewFiles];
    const updatedPreviews = [
      ...previewItems,
      ...validNewFiles.map((f, idx) => ({
        file: f,
        url: URL.createObjectURL(f),
        isPrimary: previewItems.length === 0 && idx === 0,
      })),
    ];

    setSelectedFiles(updatedFiles);
    setPreviewItems(updatedPreviews);
  };

  const handleSetPreviewPrimary = (indexToPrimary: number) => {
    setPreviewItems((prev) =>
      prev.map((item, idx) => ({
        ...item,
        isPrimary: idx === indexToPrimary,
      }))
    );
  };

  const handleRemovePreview = (indexToRemove: number) => {
    setPreviewItems((prev) => {
      const removed = prev[indexToRemove];
      if (removed) {
        URL.revokeObjectURL(removed.url);
      }
      const filtered = prev.filter((_, idx) => idx !== indexToRemove);
      if (filtered.length > 0 && !filtered.some((p) => p.isPrimary)) {
        filtered[0].isPrimary = true;
      }
      return filtered;
    });
    setSelectedFiles((prev) => prev.filter((_, idx) => idx !== indexToRemove));
  };

  const handleCreateCar = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (!make.trim() || !model.trim() || !licensePlate.trim() || !locationCity.trim()) {
      setFormError('Please fill in all required fields.');
      return;
    }

    if (year < 1990) {
      setFormError('Vehicle model year must be 1990 or newer.');
      return;
    }

    if (seatingCapacity < 1) {
      setFormError('Seating capacity must be at least 1.');
      return;
    }

    const payload: OwnerCarCreateData = {
      make: make.trim(),
      model: model.trim(),
      year: Number(year),
      license_plate: licensePlate.trim().toUpperCase(),
      vin: vin.trim() ? vin.trim().toUpperCase() : undefined,
      color: color.trim() ? color.trim() : undefined,
      seating_capacity: Number(seatingCapacity),
      fuel_type: fuelType,
      transmission,
      location_city: locationCity.trim(),
    };

    setIsSubmitting(true);
    try {
      const createdCar = await createOwnerCar(payload);

      // Upload photos if any were selected
      if (selectedFiles.length > 0) {
        setPhotoUploadProgress('Uploading vehicle photos...');
        try {
          const uploaded = await uploadOwnerCarImages(createdCar.id, selectedFiles);
          const primaryIdx = previewItems.findIndex((p) => p.isPrimary);
          if (primaryIdx > 0 && uploaded[primaryIdx]) {
            await setPrimaryOwnerCarImage(createdCar.id, uploaded[primaryIdx].id);
          }
        } catch (uploadErr: any) {
          console.warn('Vehicle photo upload warning:', uploadErr);
        }
      }

      setSuccessMessage(`Vehicle ${payload.make} ${payload.model} (${payload.license_plate}) attached successfully!`);
      setIsFormOpen(false);
      resetForm();
      await fetchCars();
    } catch (err: any) {
      setFormError(err.message || 'Failed to register vehicle. Please check details.');
    } finally {
      setIsSubmitting(false);
      setPhotoUploadProgress(null);
    }
  };

  // Open edit modal
  const handleOpenEdit = async (car: OwnerCar) => {
    setEditingCar(car);
    setEditMake(car.make);
    setEditModel(car.model);
    setEditYear(car.year);
    setEditLicensePlate(car.license_plate);
    setEditVin(car.vin || '');
    setEditColor(car.color || '');
    setEditSeatingCapacity(car.seating_capacity);
    setEditFuelType(car.fuel_type);
    setEditTransmission(car.transmission);
    setEditLocationCity(car.location_city);
    setEditIsAvailable(car.is_available);
    setEditIsActive(car.is_active);
    setEditError(null);
    setSuccessMessage(null);
    setEditPhotoError(null);
    setEditImages((car.images || []).filter((img) => !img.car_id || img.car_id === car.id));

    setIsLoadingEditImages(true);
    try {
      const imgs = await getOwnerCarImages(car.id);
      setEditImages(imgs.filter((img) => !img.car_id || img.car_id === car.id));
    } catch {
      setEditImages((car.images || []).filter((img) => !img.car_id || img.car_id === car.id));
    } finally {
      setIsLoadingEditImages(false);
    }
  };

  const handleSetEditPrimary = async (imageId: string) => {
    if (!editingCar) return;
    try {
      await setPrimaryOwnerCarImage(editingCar.id, imageId);
      const updated = await getOwnerCarImages(editingCar.id);
      setEditImages(updated);
      await fetchCars();
    } catch (err: any) {
      setEditPhotoError(err.message || 'Failed to set cover photo.');
    }
  };

  const handleDeleteSavedImage = async (imageId: string) => {
    if (!editingCar) return;
    try {
      await deleteOwnerCarImage(editingCar.id, imageId);
      const updated = await getOwnerCarImages(editingCar.id);
      setEditImages(updated);
      await fetchCars();
    } catch (err: any) {
      setEditPhotoError(err.message || 'Failed to delete photo.');
    }
  };

  const handleUploadMorePhotos = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (!editingCar || !e.target.files || e.target.files.length === 0) return;
    const newFiles = Array.from(e.target.files);
    e.target.value = '';
    setEditPhotoError(null);

    const allowedMimes = ['image/jpeg', 'image/png', 'image/webp'];
    const maxBytes = 5 * 1024 * 1024;
    for (const f of newFiles) {
      if (!allowedMimes.includes(f.type)) {
        setEditPhotoError(`"${f.name}" is not supported. Use JPG, PNG, or WebP.`);
        return;
      }
      if (f.size > maxBytes) {
        setEditPhotoError(`"${f.name}" exceeds the 5 MB limit.`);
        return;
      }
    }

    if (editImages.length + newFiles.length > 10) {
      setEditPhotoError(`Maximum 10 photos allowed per vehicle. Currently has ${editImages.length}.`);
      return;
    }

    setIsUploadingMorePhotos(true);
    try {
      await uploadOwnerCarImages(editingCar.id, newFiles);
      const updated = await getOwnerCarImages(editingCar.id);
      setEditImages(updated);
      await fetchCars();
    } catch (err: any) {
      setEditPhotoError(err.message || 'Failed to upload additional photos.');
    } finally {
      setIsUploadingMorePhotos(false);
    }
  };


  const handleCloseEdit = () => {
    setEditingCar(null);
    setEditError(null);
  };

  const handleUpdateCar = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingCar) return;
    setEditError(null);

    if (!editMake.trim() || !editModel.trim() || !editLicensePlate.trim() || !editLocationCity.trim()) {
      setEditError('Please fill in all required fields.');
      return;
    }

    const payload: OwnerCarUpdateData = {
      make: editMake.trim(),
      model: editModel.trim(),
      year: Number(editYear),
      license_plate: editLicensePlate.trim().toUpperCase(),
      vin: editVin.trim() ? editVin.trim().toUpperCase() : null,
      color: editColor.trim() ? editColor.trim() : null,
      seating_capacity: Number(editSeatingCapacity),
      fuel_type: editFuelType,
      transmission: editTransmission,
      location_city: editLocationCity.trim(),
      is_available: editIsAvailable,
      is_active: editIsActive,
    };

    setIsEditSubmitting(true);
    try {
      const updated = await updateOwnerCar(editingCar.id, payload);
      setSuccessMessage(`Vehicle ${updated.make} ${updated.model} (${updated.license_plate}) updated successfully.`);
      setEditingCar(null);
      await fetchCars();
    } catch (err: any) {
      setEditError(err.message || 'Failed to update vehicle.');
    } finally {
      setIsEditSubmitting(false);
    }
  };

  // Open delete modal
  const handleOpenDelete = (car: OwnerCar) => {
    setDeletingCar(car);
    setDeleteError(null);
    setSuccessMessage(null);
  };

  const handleCloseDelete = () => {
    setDeletingCar(null);
    setDeleteError(null);
  };

  const handleConfirmDelete = async () => {
    if (!deletingCar) return;
    setIsDeleteSubmitting(true);
    setDeleteError(null);
    try {
      const res = await deleteOwnerCar(deletingCar.id);
      setSuccessMessage(res.message);
      setDeletingCar(null);
      await fetchCars();
    } catch (err: any) {
      setDeleteError(err.message || 'Failed to remove or deactivate vehicle.');
    } finally {
      setIsDeleteSubmitting(false);
    }
  };

  return (
    <div className="owner-cars-container" style={{ maxWidth: '1200px', margin: '0 auto', padding: '2rem 1rem' }}>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '2rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: '0.75rem' }}>
            <h1 style={{ fontSize: '2rem', fontWeight: '700', color: 'var(--secondary)' }}>My Vehicle Fleet</h1>
            <span style={{ fontSize: '0.875rem', color: 'var(--text-muted)' }}>({total} {total === 1 ? 'vehicle' : 'vehicles'})</span>
          </div>
          <p style={{ color: 'var(--text-secondary)', marginTop: '0.25rem' }}>
            Manage and list your personal cars on GoCars. Pricing is automatically backed by platform guarantees.
          </p>
        </div>
        <Button variant="primary" onClick={handleOpenForm}>
          + Add New Vehicle
        </Button>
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
          onRetry={fetchCars}
          className="mb-6"
        />
      )}

      {/* Tab Navigation */}
      <div style={{ display: 'flex', borderBottom: '1px solid var(--border-color)', marginBottom: '2rem', gap: '1rem' }}>
        <button
          type="button"
          onClick={() => setActiveTab('fleet')}
          style={{
            padding: '0.75rem 1.25rem',
            border: 'none',
            background: 'none',
            fontSize: '1rem',
            fontWeight: activeTab === 'fleet' ? '600' : '400',
            color: activeTab === 'fleet' ? 'var(--primary)' : 'var(--text-secondary)',
            borderBottom: activeTab === 'fleet' ? '2px solid var(--primary)' : '2px solid transparent',
            cursor: 'pointer',
          }}
        >
          🚗 Vehicle Fleet ({total})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('earnings')}
          style={{
            padding: '0.75rem 1.25rem',
            border: 'none',
            background: 'none',
            fontSize: '1rem',
            fontWeight: activeTab === 'earnings' ? '600' : '400',
            color: activeTab === 'earnings' ? 'var(--primary)' : 'var(--text-secondary)',
            borderBottom: activeTab === 'earnings' ? '2px solid var(--primary)' : '2px solid transparent',
            cursor: 'pointer',
          }}
        >
          💰 Earnings & Settlements
        </button>
      </div>

      {activeTab === 'fleet' ? (
        isLoading ? (
          <div style={{ padding: '4rem 0', textAlign: 'center' }}>
            <LoadingSpinner size="lg" text="Loading your registered fleet..." />
          </div>
        ) : cars.length === 0 ? (
            <div style={{
              backgroundColor: 'var(--bg-card)',
              border: '2px dashed var(--border-color)',
              borderRadius: 'var(--radius-lg)',
              padding: '4rem 2rem',
              textAlign: 'center',
            }}>
              <span style={{ fontSize: '3.5rem', display: 'block', marginBottom: '1rem' }}>🚙</span>
              <h3 style={{ fontSize: '1.25rem', fontWeight: '600', color: 'var(--secondary)', marginBottom: '0.5rem' }}>
                No vehicles listed yet
              </h3>
              <p style={{ color: 'var(--text-secondary)', maxWidth: '480px', margin: '0 auto 1.5rem auto' }}>
                You have not attached any vehicles to your owner account. Add your first vehicle to make it discoverable for self-drive or chauffeured rentals.
              </p>
              <Button variant="primary" onClick={handleOpenForm}>
                Attach Your First Car
              </Button>
            </div>
          ) : (
            /* Fleet Cards Grid */
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(min(300px, 100%), 1fr))', gap: '1.5rem' }}>
              {cars.map((car) => (
                <div
                  key={car.id}
                  style={{
                    backgroundColor: 'var(--bg-card)',
                    border: '1px solid var(--border-color)',
                    borderRadius: 'var(--radius-md)',
                    padding: '1.5rem',
                    boxShadow: 'var(--shadow-sm)',
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'space-between',
                  }}
                >
                  <div>
                    {car.primary_image_url ? (
                      <div style={{ width: '100%', height: '140px', borderRadius: 'var(--radius-sm)', overflow: 'hidden', marginBottom: '1rem', background: '#f1f5f9' }}>
                        <img
                          src={getImageUrl(car.primary_image_url)}
                          alt={`${car.make} ${car.model}`}
                          style={{ width: '100%', height: '140px', objectFit: 'cover' }}
                        />
                      </div>
                    ) : (
                      <div
                        className="car-image-silhouette"
                        style={{
                          width: '100%',
                          height: '140px',
                          borderRadius: 'var(--radius-sm)',
                          marginBottom: '1rem',
                          background: '#f8fafc',
                          border: '1px dashed var(--border-color)',
                          display: 'flex',
                          flexDirection: 'column',
                          alignItems: 'center',
                          justifyContent: 'center',
                          gap: '0.35rem',
                          color: 'var(--text-muted)',
                          fontSize: '0.8rem',
                        }}
                      >
                        <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <path d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9A3.7 3.7 0 0 0 2 12v4c0 .6.4 1 1 1h2" />
                          <circle cx="7" cy="17" r="2" />
                          <path d="M9 17h6" />
                          <circle cx="17" cy="17" r="2" />
                        </svg>
                        <span>No verified vehicle photos</span>
                      </div>
                    )}
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '0.75rem' }}>
                      <h3 style={{ fontSize: '1.25rem', fontWeight: '700', color: 'var(--secondary)' }}>
                        {car.year} {car.make} {car.model}
                      </h3>
                      <span
                        style={{
                          fontSize: '0.75rem',
                          fontWeight: '600',
                          padding: '0.25rem 0.6rem',
                          borderRadius: 'var(--radius-full)',
                          backgroundColor: car.is_active ? 'var(--success-light)' : 'var(--error-light)',
                          color: car.is_active ? 'var(--success)' : 'var(--error)',
                          border: `1px solid ${car.is_active ? 'var(--success-border)' : 'var(--error-border)'}`,
                        }}
                      >
                        {car.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </div>

                    <div style={{
                      display: 'inline-block',
                      fontFamily: 'monospace',
                      fontWeight: '700',
                      letterSpacing: '0.05em',
                      backgroundColor: '#f1f5f9',
                      border: '1px solid #cbd5e1',
                      padding: '0.25rem 0.5rem',
                      borderRadius: 'var(--radius-sm)',
                      marginBottom: '1rem',
                      color: 'var(--secondary)',
                    }}>
                      {car.license_plate}
                    </div>

                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', fontSize: '0.875rem', color: 'var(--text-secondary)' }}>
                      <div>
                        <span style={{ color: 'var(--text-muted)', display: 'block', fontSize: '0.75rem' }}>City</span>
                        <strong>{car.location_city}</strong>
                      </div>
                      <div>
                        <span style={{ color: 'var(--text-muted)', display: 'block', fontSize: '0.75rem' }}>Fuel</span>
                        <strong>{car.fuel_type}</strong>
                      </div>
                      <div>
                        <span style={{ color: 'var(--text-muted)', display: 'block', fontSize: '0.75rem' }}>Transmission</span>
                        <strong>{car.transmission}</strong>
                      </div>
                      <div>
                        <span style={{ color: 'var(--text-muted)', display: 'block', fontSize: '0.75rem' }}>Capacity</span>
                        <strong>{car.seating_capacity} Seats</strong>
                      </div>
                      {car.color && (
                        <div>
                          <span style={{ color: 'var(--text-muted)', display: 'block', fontSize: '0.75rem' }}>Color</span>
                          <span>{car.color}</span>
                        </div>
                      )}
                      {car.vin && (
                        <div>
                          <span style={{ color: 'var(--text-muted)', display: 'block', fontSize: '0.75rem' }}>VIN</span>
                          <span style={{ fontFamily: 'monospace' }}>{car.vin.slice(0, 10)}...</span>
                        </div>
                      )}
                    </div>
                  </div>

                  <div>
                    <div style={{ marginTop: '1.25rem', paddingTop: '1rem', borderTop: '1px solid var(--border-color)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                        Pricing: Global Fallback
                      </span>
                      <span
                        style={{
                          fontSize: '0.75rem',
                          color: car.is_available ? 'var(--success)' : 'var(--text-muted)',
                          fontWeight: '600',
                        }}
                      >
                        ● {car.is_available ? 'Available' : 'Unavailable'}
                      </span>
                    </div>

                    {/* Action buttons */}
                    <div style={{ display: 'flex', gap: '0.5rem', marginTop: '1rem' }}>
                      <Button
                        variant="secondary"
                        size="sm"
                        style={{ flex: 1 }}
                        onClick={() => handleOpenEdit(car)}
                      >
                        Edit
                      </Button>
                      <Button
                        variant="danger"
                        size="sm"
                        style={{ flex: 1 }}
                        onClick={() => handleOpenDelete(car)}
                      >
                        Remove
                      </Button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )
        ) : (
        /* Earnings & Settlements View */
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
              <LoadingSpinner size="lg" text="Loading authoritative earnings from ledger..." />
            </div>
          ) : earningsData ? (
            <>
              {/* Stat Cards */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', marginBottom: '2rem' }}>
                <div style={{ backgroundColor: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-md)', padding: '1.25rem', boxShadow: 'var(--shadow-sm)' }}>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: '600' }}>Gross Rental</span>
                  <div style={{ fontSize: '1.5rem', fontWeight: '700', color: 'var(--secondary)', marginTop: '0.25rem' }}>
                    ₹{Number(earningsData.gross_rental_earnings).toFixed(2)}
                  </div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Total vehicle tariff</span>
                </div>

                <div style={{ backgroundColor: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-md)', padding: '1.25rem', boxShadow: 'var(--shadow-sm)' }}>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: '600' }}>Platform Deductions</span>
                  <div style={{ fontSize: '1.5rem', fontWeight: '700', color: 'var(--text-secondary)', marginTop: '0.25rem' }}>
                    ₹{Number(earningsData.platform_deductions).toFixed(2)}
                  </div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Documented deductions</span>
                </div>

                <div style={{ backgroundColor: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-md)', padding: '1.25rem', boxShadow: 'var(--shadow-sm)' }}>
                  <span style={{ fontSize: '0.75rem', color: 'var(--primary)', textTransform: 'uppercase', fontWeight: '600' }}>Net Entitlement</span>
                  <div style={{ fontSize: '1.5rem', fontWeight: '700', color: 'var(--primary)', marginTop: '0.25rem' }}>
                    ₹{Number(earningsData.net_owner_entitlement).toFixed(2)}
                  </div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Contractual partner share</span>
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
                  <h3 style={{ fontSize: '1.125rem', fontWeight: '600', color: 'var(--secondary)' }}>Booking Earnings Breakdown</h3>
                  <span style={{ fontSize: '0.875rem', color: 'var(--text-muted)' }}>{earningsData.total_bookings} total bookings</span>
                </div>

                {earningsData.items.length === 0 ? (
                  <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                    No bookings recorded for your fleet vehicles yet.
                  </div>
                ) : (
                  <div style={{ overflowX: 'auto' }}>
                    <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '0.875rem' }}>
                      <thead>
                        <tr style={{ backgroundColor: 'var(--bg-alt)', borderBottom: '1px solid var(--border-color)', color: 'var(--text-muted)', fontSize: '0.75rem', textTransform: 'uppercase' }}>
                          <th style={{ padding: '0.75rem 1rem' }}>Booking ID</th>
                          <th style={{ padding: '0.75rem 1rem' }}>Vehicle</th>
                          <th style={{ padding: '0.75rem 1rem' }}>Product</th>
                          <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Gross Tariff</th>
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
                            <td style={{ padding: '0.75rem 1rem', fontWeight: '500' }}>
                              {item.car_name || 'Vehicle'}
                            </td>
                            <td style={{ padding: '0.75rem 1rem' }}>
                              <span style={{ fontSize: '0.75rem', padding: '0.2rem 0.5rem', backgroundColor: 'var(--bg-alt)', borderRadius: 'var(--radius-sm)' }}>
                                {item.booking_type}
                              </span>
                            </td>
                            <td style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>
                              ₹{Number(item.gross_rental_amount).toFixed(2)}
                            </td>
                            <td style={{ padding: '0.75rem 1rem', textAlign: 'right', fontWeight: '600', color: 'var(--primary)' }}>
                              ₹{Number(item.net_owner_entitlement).toFixed(2)}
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

      {/* Add Car Modal */}
      {isFormOpen && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          backgroundColor: 'rgba(15, 23, 42, 0.6)',
          backdropFilter: 'blur(4px)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          zIndex: 1000,
          padding: '1rem',
        }}>
          <div style={{
            backgroundColor: 'var(--bg-card)',
            borderRadius: 'var(--radius-lg)',
            width: '100%',
            maxWidth: '600px',
            maxHeight: '90vh',
            overflowY: 'auto',
            padding: '2rem',
            boxShadow: 'var(--shadow-lg)',
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem' }}>
              <h2 style={{ fontSize: '1.5rem', fontWeight: '700', color: 'var(--secondary)' }}>List a New Vehicle</h2>
              <button
                onClick={handleCloseForm}
                style={{ background: 'none', border: 'none', fontSize: '1.5rem', cursor: 'pointer', color: 'var(--text-muted)' }}
              >
                ✕
              </button>
            </div>

            {formError && (
              <ErrorAlert
                message={formError}
                className="mb-4"
              />
            )}

            <form onSubmit={handleCreateCar} noValidate>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label">Make *</label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="e.g. Maruti, Hyundai, Tata"
                    value={make}
                    onChange={(e) => setMake(e.target.value)}
                    required
                    disabled={isSubmitting}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">Model *</label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="e.g. Ertiga, Creta, Nexon"
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    required
                    disabled={isSubmitting}
                  />
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label">Manufacturing Year *</label>
                  <input
                    type="number"
                    className="form-input"
                    min="1990"
                    max={new Date().getFullYear() + 1}
                    value={year}
                    onChange={(e) => setYear(Number(e.target.value))}
                    required
                    disabled={isSubmitting}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">License Plate *</label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="e.g. TS09AB1234"
                    value={licensePlate}
                    onChange={(e) => setLicensePlate(e.target.value.toUpperCase())}
                    required
                    disabled={isSubmitting}
                  />
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label">Fuel Type *</label>
                  <select
                    className="form-input"
                    value={fuelType}
                    onChange={(e) => setFuelType(e.target.value)}
                    disabled={isSubmitting}
                  >
                    <option value="PETROL">Petrol</option>
                    <option value="DIESEL">Diesel</option>
                    <option value="ELECTRIC">Electric</option>
                    <option value="HYBRID">Hybrid</option>
                    <option value="CNG">CNG</option>
                  </select>
                </div>
                <div className="form-group">
                  <label className="form-label">Transmission *</label>
                  <select
                    className="form-input"
                    value={transmission}
                    onChange={(e) => setTransmission(e.target.value)}
                    disabled={isSubmitting}
                  >
                    <option value="AUTOMATIC">Automatic</option>
                    <option value="MANUAL">Manual</option>
                  </select>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label">Seating Capacity *</label>
                  <input
                    type="number"
                    className="form-input"
                    min="1"
                    max="15"
                    value={seatingCapacity}
                    onChange={(e) => setSeatingCapacity(Number(e.target.value))}
                    required
                    disabled={isSubmitting}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">City *</label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="e.g. Hyderabad, Bangalore"
                    value={locationCity}
                    onChange={(e) => setLocationCity(e.target.value)}
                    required
                    disabled={isSubmitting}
                  />
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1.5rem' }}>
                <div className="form-group">
                  <label className="form-label">Color (Optional)</label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="e.g. Pearl White"
                    value={color}
                    onChange={(e) => setColor(e.target.value)}
                    disabled={isSubmitting}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">VIN (Optional)</label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="17-character VIN"
                    value={vin}
                    onChange={(e) => setVin(e.target.value.toUpperCase())}
                    disabled={isSubmitting}
                  />
                </div>
              </div>

              {/* Vehicle Photos Section */}
              <div className="vehicle-photos-section" style={{ marginBottom: '1.5rem', borderTop: '1px solid var(--border-color)', paddingTop: '1.25rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                  <h4 style={{ fontSize: '1rem', fontWeight: '700', color: 'var(--secondary)', margin: 0 }}>
                    Vehicle Photos
                  </h4>
                  <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    {previewItems.length} / 10 photos selected
                  </span>
                </div>
                <p style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', marginBottom: '1rem' }}>
                  Upload JPEG, PNG, or WebP photos (up to 5 MB each). The photo marked as <strong>Cover</strong> will be the catalog cover photo.
                </p>

                {/* Dropzone / File Picker */}
                <div className="photo-upload-dropzone">
                  <input
                    type="file"
                    id="add-car-photo-input"
                    multiple
                    accept="image/jpeg,image/png,image/webp"
                    style={{ display: 'none' }}
                    onChange={handleSelectFiles}
                    disabled={isSubmitting}
                  />
                  <label htmlFor="add-car-photo-input" className="photo-dropzone-label">
                    <span style={{ fontSize: '1.75rem', display: 'block', marginBottom: '0.25rem' }}>📸</span>
                    <span style={{ fontWeight: '600', color: 'var(--primary)' }}>Choose photos from your device</span>
                    <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>JPG, PNG, or WebP • Max 5 MB each</span>
                  </label>
                </div>

                {photoError && (
                  <div style={{ color: 'var(--error)', fontSize: '0.85rem', marginTop: '0.5rem' }}>
                    ⚠️ {photoError}
                  </div>
                )}

                {photoUploadProgress && (
                  <div style={{ color: 'var(--primary)', fontSize: '0.85rem', marginTop: '0.5rem', fontWeight: '600' }}>
                    ⏳ {photoUploadProgress}
                  </div>
                )}

                {/* Previews Grid */}
                {previewItems.length > 0 ? (
                  <div className="photo-preview-grid">
                    {previewItems.map((item, idx) => (
                      <div key={idx} className="photo-preview-card">
                        <img src={item.url} alt={`Preview ${idx + 1}`} className="photo-preview-thumb" />
                        <div className="photo-preview-overlay">
                          {item.isPrimary ? (
                            <span className="photo-cover-tag">Cover Photo</span>
                          ) : (
                            <button
                              type="button"
                              className="photo-make-cover-btn"
                              onClick={() => handleSetPreviewPrimary(idx)}
                              disabled={isSubmitting}
                            >
                              Set Cover
                            </button>
                          )}
                          <button
                            type="button"
                            className="photo-remove-btn"
                            onClick={() => handleRemovePreview(idx)}
                            disabled={isSubmitting}
                            title="Remove photo"
                          >
                            ✕
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="photo-empty-state">
                    <span>No photos added yet. Upload high-quality vehicle images to attract more bookings.</span>
                  </div>
                )}
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '1rem' }}>
                <Button variant="outline" type="button" onClick={handleCloseForm} disabled={isSubmitting}>
                  Cancel
                </Button>
                <Button variant="primary" type="submit" isLoading={isSubmitting}>
                  Attach Car
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Edit Car Modal */}
      {editingCar && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          backgroundColor: 'rgba(15, 23, 42, 0.6)',
          backdropFilter: 'blur(4px)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          zIndex: 1000,
          padding: '1rem',
        }}>
          <div style={{
            backgroundColor: 'var(--bg-card)',
            borderRadius: 'var(--radius-lg)',
            width: '100%',
            maxWidth: '600px',
            maxHeight: '90vh',
            overflowY: 'auto',
            padding: '2rem',
            boxShadow: 'var(--shadow-lg)',
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem' }}>
              <h2 style={{ fontSize: '1.5rem', fontWeight: '700', color: 'var(--secondary)' }}>
                Edit Vehicle Listing
              </h2>
              <button
                onClick={handleCloseEdit}
                style={{ background: 'none', border: 'none', fontSize: '1.5rem', cursor: 'pointer', color: 'var(--text-muted)' }}
              >
                ✕
              </button>
            </div>

            {editError && (
              <ErrorAlert
                message={editError}
                className="mb-4"
              />
            )}

            <form onSubmit={handleUpdateCar} noValidate>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label">Make *</label>
                  <input
                    type="text"
                    className="form-input"
                    value={editMake}
                    onChange={(e) => setEditMake(e.target.value)}
                    required
                    disabled={isEditSubmitting}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">Model *</label>
                  <input
                    type="text"
                    className="form-input"
                    value={editModel}
                    onChange={(e) => setEditModel(e.target.value)}
                    required
                    disabled={isEditSubmitting}
                  />
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label">Year *</label>
                  <input
                    type="number"
                    className="form-input"
                    min="1990"
                    max={new Date().getFullYear() + 1}
                    value={editYear}
                    onChange={(e) => setEditYear(Number(e.target.value))}
                    required
                    disabled={isEditSubmitting}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">License Plate *</label>
                  <input
                    type="text"
                    className="form-input"
                    value={editLicensePlate}
                    onChange={(e) => setEditLicensePlate(e.target.value.toUpperCase())}
                    required
                    disabled={isEditSubmitting}
                  />
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label">Fuel Type *</label>
                  <select
                    className="form-input"
                    value={editFuelType}
                    onChange={(e) => setEditFuelType(e.target.value)}
                    disabled={isEditSubmitting}
                  >
                    <option value="PETROL">Petrol</option>
                    <option value="DIESEL">Diesel</option>
                    <option value="ELECTRIC">Electric</option>
                    <option value="HYBRID">Hybrid</option>
                    <option value="CNG">CNG</option>
                  </select>
                </div>
                <div className="form-group">
                  <label className="form-label">Transmission *</label>
                  <select
                    className="form-input"
                    value={editTransmission}
                    onChange={(e) => setEditTransmission(e.target.value)}
                    disabled={isEditSubmitting}
                  >
                    <option value="AUTOMATIC">Automatic</option>
                    <option value="MANUAL">Manual</option>
                  </select>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label">Seating Capacity *</label>
                  <input
                    type="number"
                    className="form-input"
                    min="1"
                    max="15"
                    value={editSeatingCapacity}
                    onChange={(e) => setEditSeatingCapacity(Number(e.target.value))}
                    required
                    disabled={isEditSubmitting}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">City *</label>
                  <input
                    type="text"
                    className="form-input"
                    value={editLocationCity}
                    onChange={(e) => setEditLocationCity(e.target.value)}
                    required
                    disabled={isEditSubmitting}
                  />
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div className="form-group">
                  <label className="form-label">Color</label>
                  <input
                    type="text"
                    className="form-input"
                    value={editColor}
                    onChange={(e) => setEditColor(e.target.value)}
                    disabled={isEditSubmitting}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">VIN</label>
                  <input
                    type="text"
                    className="form-input"
                    value={editVin}
                    onChange={(e) => setEditVin(e.target.value.toUpperCase())}
                    disabled={isEditSubmitting}
                  />
                </div>
              </div>

              {/* Status toggles */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1.5rem', padding: '1rem', backgroundColor: '#f8fafc', borderRadius: 'var(--radius-md)', border: '1px solid var(--border-color)' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', fontSize: '0.875rem' }}>
                  <input
                    type="checkbox"
                    checked={editIsActive}
                    onChange={(e) => setEditIsActive(e.target.checked)}
                    disabled={isEditSubmitting}
                  />
                  <span>Listing Active</span>
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', fontSize: '0.875rem' }}>
                  <input
                    type="checkbox"
                    checked={editIsAvailable}
                    onChange={(e) => setEditIsAvailable(e.target.checked)}
                    disabled={isEditSubmitting}
                  />
                  <span>Available for Booking</span>
                </label>
              </div>

              {/* Vehicle Photos Section (Edit Mode) */}
              <div className="vehicle-photos-section" style={{ marginBottom: '1.5rem', borderTop: '1px solid var(--border-color)', paddingTop: '1.25rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                  <h4 style={{ fontSize: '1rem', fontWeight: '700', color: 'var(--secondary)', margin: 0 }}>
                    Vehicle Photos
                  </h4>
                  <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    {editImages.length} / 10 photos saved
                  </span>
                </div>
                <p style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', marginBottom: '1rem' }}>
                  Manage photos for this vehicle. Choose which photo appears as the primary cover photo in customer search listings.
                </p>

                {editPhotoError && (
                  <div style={{ color: 'var(--error)', fontSize: '0.85rem', marginBottom: '0.75rem' }}>
                    ⚠️ {editPhotoError}
                  </div>
                )}

                {isLoadingEditImages ? (
                  <div style={{ padding: '1.5rem', textAlign: 'center' }}>
                    <LoadingSpinner size="sm" text="Loading vehicle photos..." />
                  </div>
                ) : editImages.length > 0 ? (
                  <div className="photo-preview-grid" style={{ marginBottom: '1rem' }}>
                    {editImages.map((img) => {
                      const fullUrl = getImageUrl(img.image_url);
                      return (
                        <div key={img.id} className="photo-preview-card">
                          <img src={fullUrl} alt="Vehicle photo" className="photo-preview-thumb" />
                          <div className="photo-preview-overlay">
                            {img.is_primary ? (
                              <span className="photo-cover-tag">Cover Photo</span>
                            ) : (
                              <button
                                type="button"
                                className="photo-make-cover-btn"
                                onClick={() => handleSetEditPrimary(img.id)}
                                disabled={isEditSubmitting}
                              >
                                Set Cover
                              </button>
                            )}
                            <button
                              type="button"
                              className="photo-remove-btn"
                              onClick={() => handleDeleteSavedImage(img.id)}
                              disabled={isEditSubmitting}
                              title="Delete photo"
                            >
                              ✕
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="photo-empty-state" style={{ marginBottom: '1rem' }}>
                    <span>No photos saved yet for this vehicle. Add photos below.</span>
                  </div>
                )}

                {/* Add More Photos in Edit Form */}
                {editImages.length < 10 && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginTop: '0.5rem' }}>
                    <input
                      type="file"
                      id="edit-car-photo-input"
                      multiple
                      accept="image/jpeg,image/png,image/webp"
                      style={{ display: 'none' }}
                      onChange={handleUploadMorePhotos}
                      disabled={isUploadingMorePhotos || isEditSubmitting}
                    />
                    <label htmlFor="edit-car-photo-input" className="btn btn-outline btn-sm" style={{ cursor: isUploadingMorePhotos ? 'wait' : 'pointer', margin: 0 }}>
                      {isUploadingMorePhotos ? 'Uploading...' : '📷 Add More Photos'}
                    </label>
                    <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                      JPEG, PNG, WebP • Max 5 MB each
                    </span>
                  </div>
                )}
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '1rem' }}>
                <Button variant="outline" type="button" onClick={handleCloseEdit} disabled={isEditSubmitting}>
                  Cancel
                </Button>
                <Button variant="primary" type="submit" isLoading={isEditSubmitting}>
                  Save Changes
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Delete / Deactivate Confirmation Modal */}
      {deletingCar && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          backgroundColor: 'rgba(15, 23, 42, 0.6)',
          backdropFilter: 'blur(4px)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          zIndex: 1000,
          padding: '1rem',
        }}>
          <div style={{
            backgroundColor: 'var(--bg-card)',
            borderRadius: 'var(--radius-lg)',
            width: '100%',
            maxWidth: '500px',
            padding: '2rem',
            boxShadow: 'var(--shadow-lg)',
          }}>
            <h3 style={{ fontSize: '1.25rem', fontWeight: '700', color: 'var(--error)', marginBottom: '0.75rem' }}>
              Confirm Removal / Deactivation
            </h3>

            {deleteError && (
              <ErrorAlert
                message={deleteError}
                className="mb-4"
              />
            )}

            <p style={{ color: 'var(--text-secondary)', marginBottom: '1rem', lineHeight: '1.5' }}>
              Are you sure you want to remove <strong>{deletingCar.year} {deletingCar.make} {deletingCar.model}</strong> ({deletingCar.license_plate})?
            </p>

            <div style={{ padding: '0.75rem 1rem', backgroundColor: '#fffbeb', border: '1px solid #fef3c7', borderRadius: 'var(--radius-md)', color: '#92400e', fontSize: '0.8125rem', marginBottom: '1.5rem', lineHeight: '1.4' }}>
              ℹ️ <strong>Safety Guarantee:</strong> If this vehicle has completed past bookings, it will be safely deactivated to protect historical booking and financial ledgers. If it has active bookings underway, removal will be rejected.
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '1rem' }}>
              <Button
                variant="outline"
                onClick={handleCloseDelete}
                disabled={isDeleteSubmitting}
              >
                Cancel
              </Button>
              <Button
                variant="danger"
                onClick={handleConfirmDelete}
                isLoading={isDeleteSubmitting}
              >
                Confirm Removal
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default OwnerCarsPage;
