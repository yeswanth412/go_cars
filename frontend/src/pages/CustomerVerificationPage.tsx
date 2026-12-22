import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { getCustomerVerification, submitCustomerVerification } from '../api/customer';
import { uploadDocument } from '../api/documents';
import type { CustomerVerification } from '../types/verification';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';
import LoadingSpinner from '../components/common/LoadingSpinner';
import StatusBadge from '../components/common/StatusBadge';
import PageHeader from '../components/common/PageHeader';
import {
  ShieldCheckIcon,
  CheckCircleIcon,
  ClockIcon,
  AlertTriangleIcon,
} from '../components/common/Icons';

export const CustomerVerificationPage: React.FC = () => {
  const { user, refreshUser } = useAuth();
  const [verification, setVerification] = useState<CustomerVerification | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  // Form states
  const [legalName, setLegalName] = useState<string>(
    user ? `${user.first_name} ${user.last_name}`.trim() : ''
  );
  const [identityDocType, setIdentityDocType] = useState<string>('DRIVING_LICENSE');
  const [licenseNumber, setLicenseNumber] = useState<string>('');
  const [licenseExpiryDate, setLicenseExpiryDate] = useState<string>('');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);

  const fetchVerificationStatus = async () => {
    setIsLoading(true);
    try {
      const data = await getCustomerVerification();
      setVerification(data);
      if (data) {
        setLegalName(data.legal_name);
        setIdentityDocType(data.identity_doc_type);
        setLicenseNumber(data.license_number);
        setLicenseExpiryDate(data.license_expiry_date);
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to fetch verification status.';
      setErrorMessage(msg);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchVerificationStatus();
  }, []);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      const file = e.target.files[0];
      if (file.size > 5 * 1024 * 1024) {
        setErrorMessage('File size must be 5 MB or smaller.');
        setSelectedFile(null);
        return;
      }
      setSelectedFile(file);
      setErrorMessage(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);
    setSuccessMessage(null);

    if (!legalName.trim()) {
      setErrorMessage('Legal name is required.');
      return;
    }
    if (!licenseNumber.trim()) {
      setErrorMessage('Driving license number is required.');
      return;
    }
    if (!licenseExpiryDate) {
      setErrorMessage('License expiry date is required.');
      return;
    }

    const expDate = new Date(licenseExpiryDate);
    if (expDate <= new Date()) {
      setErrorMessage('Driving license must not be expired.');
      return;
    }

    setIsSubmitting(true);
    try {
      let uploadedDocId: string | undefined = undefined;

      // 1. Upload private document if provided
      if (selectedFile) {
        setUploadStatus('Uploading private identity document...');
        const docUpload = await uploadDocument(selectedFile, 'DRIVING_LICENSE');
        uploadedDocId = docUpload.id;
      }

      // 2. Submit verification record
      setUploadStatus('Submitting verification application for administrative review...');
      const updated = await submitCustomerVerification({
        legal_name: legalName.trim(),
        identity_doc_type: identityDocType,
        license_number: licenseNumber.trim().toUpperCase(),
        license_expiry_date: licenseExpiryDate,
        document_id: uploadedDocId,
      });

      setVerification(updated);
      setSuccessMessage('Driving license verification submitted successfully! Awaiting administrator review.');
      await refreshUser();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Submission failed. Please try again.';
      setErrorMessage(msg);
    } finally {
      setIsSubmitting(false);
      setUploadStatus(null);
    }
  };

  if (isLoading) {
    return (
      <div className="container" style={{ padding: '4rem 1rem', display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner size="lg" text="Loading customer verification profile..." />
      </div>
    );
  }

  return (
    <div className="container" style={{ maxWidth: '820px', margin: '2rem auto', padding: '0 1rem' }}>
      <PageHeader
        title="Customer Identity & Verification"
        subtitle="Complete your driving license verification to unlock Self-Drive rentals across GoCars. Chauffeur-assisted rentals remain immediately available."
        backTo={{ label: 'Back to Catalog', href: '/cars' }}
        badge={
          verification ? (
            <StatusBadge status={verification.status} />
          ) : (
            <StatusBadge status="NOT_STARTED" label="Action Required" />
          )
        }
      />

      <div className="verification-card" style={{ backgroundColor: 'var(--bg-surface)', borderRadius: 'var(--radius-lg)', padding: '2rem', boxShadow: 'var(--shadow-sm)', border: '1px solid var(--border-color)' }}>
        {errorMessage && <ErrorAlert message={errorMessage} className="mb-4" />}
        {successMessage && (
          <div className="alert alert-success" style={{ marginBottom: '1.5rem', backgroundColor: 'var(--success-light)', color: 'var(--success)', border: '1px solid var(--success-border)', padding: '0.75rem 1rem', borderRadius: 'var(--radius-md)' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <CheckCircleIcon size={16} />
              <span>{successMessage}</span>
            </div>
          </div>
        )}

        {/* Current Status Tracker */}
        {verification && (
          <div style={{
            marginBottom: '2rem',
            padding: '1.25rem',
            borderRadius: 'var(--radius-md)',
            backgroundColor:
              verification.status === 'APPROVED' ? 'var(--success-light)' :
              verification.status === 'SUBMITTED' ? 'var(--info-light)' :
              verification.status === 'REJECTED' ? 'var(--error-light)' : 'var(--bg-muted)',
            border: `1px solid ${
              verification.status === 'APPROVED' ? 'var(--success-border)' :
              verification.status === 'SUBMITTED' ? 'var(--info-border)' :
              verification.status === 'REJECTED' ? 'var(--error-border)' : 'var(--border-color)'
            }`
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
              <span style={{ fontWeight: 700, fontSize: '1rem', color: 'var(--text-main)' }}>
                Application Details
              </span>
              <StatusBadge status={verification.status} />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.75rem', fontSize: '0.875rem', color: 'var(--text-secondary)' }}>
              <div>
                <span style={{ color: 'var(--text-muted)', display: 'block', fontSize: '0.75rem' }}>Legal Name</span>
                <strong>{verification.legal_name}</strong>
              </div>
              <div>
                <span style={{ color: 'var(--text-muted)', display: 'block', fontSize: '0.75rem' }}>License Number</span>
                <strong>{verification.license_number}</strong>
              </div>
              <div>
                <span style={{ color: 'var(--text-muted)', display: 'block', fontSize: '0.75rem' }}>Expiry Date</span>
                <strong>{verification.license_expiry_date}</strong>
              </div>
              <div>
                <span style={{ color: 'var(--text-muted)', display: 'block', fontSize: '0.75rem' }}>Submission Time</span>
                <span>{new Date(verification.submitted_at).toLocaleDateString()}</span>
              </div>
            </div>

            {verification.status === 'APPROVED' && (
              <div style={{ marginTop: '1.25rem', paddingTop: '1rem', borderTop: '1px solid var(--success-border)', color: 'var(--success)', fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.75rem' }}>
                <span style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                  <ShieldCheckIcon size={16} />
                  <span>You are verified for instant Self-Drive bookings!</span>
                </span>
                <Link to="/cars">
                  <Button variant="primary" size="sm">Browse Self-Drive Vehicles →</Button>
                </Link>
              </div>
            )}

            {verification.status === 'SUBMITTED' && (
              <div style={{ marginTop: '1rem', paddingTop: '0.75rem', borderTop: '1px solid var(--info-border)', color: 'var(--info)', fontSize: '0.875rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <ClockIcon size={16} />
                <span>Your documents are under review by an administrator. Verification typically takes 15–30 minutes.</span>
              </div>
            )}

            {verification.status === 'REJECTED' && (
              <div style={{ marginTop: '1rem', paddingTop: '0.75rem', borderTop: '1px solid var(--error-border)', color: 'var(--error)', fontSize: '0.875rem' }}>
                <strong>Rejection Reason:</strong> {verification.rejection_reason || 'Documents did not satisfy verification criteria.'}
                <p style={{ marginTop: '0.25rem' }}>Please review and resubmit the form below with valid credentials.</p>
              </div>
            )}

            {verification.status === 'EXPIRED' && (
              <div style={{ marginTop: '1rem', paddingTop: '0.75rem', borderTop: '1px solid var(--error-border)', color: 'var(--error)', fontSize: '0.875rem' }}>
                <AlertTriangleIcon size={16} />
                <span>Your license on file has expired. Please provide your renewed credentials to restore self-drive booking eligibility.</span>
              </div>
            )}
          </div>
        )}

        {/* Verification Form */}
        {(!verification || verification.status === 'REJECTED' || verification.status === 'EXPIRED' || verification.status === 'SUBMITTED') && (
          <form onSubmit={handleSubmit} noValidate>
            <h2 style={{ fontSize: '1.15rem', fontWeight: 700, color: 'var(--text-main)', marginBottom: '1.25rem', letterSpacing: '-0.01em' }}>
              {verification?.status === 'REJECTED' ? 'Update & Resubmit Credentials' : 'Submit Driving License Credentials'}
            </h2>

            <div className="form-group mb-4">
              <label htmlFor="legalName" className="form-label">Full Legal Name (as printed on license) *</label>
              <input
                id="legalName"
                type="text"
                value={legalName}
                onChange={(e) => setLegalName(e.target.value)}
                placeholder="Aarav Sharma"
                className="form-input"
                required
                disabled={isSubmitting}
              />
            </div>

            <div className="form-row mb-4">
              <div className="form-group">
                <label htmlFor="identityDocType" className="form-label">Identity Document Type *</label>
                <select
                  id="identityDocType"
                  value={identityDocType}
                  onChange={(e) => setIdentityDocType(e.target.value)}
                  className="form-input"
                  disabled={isSubmitting}
                >
                  <option value="DRIVING_LICENSE">Driving License</option>
                  <option value="PASSPORT">Passport</option>
                  <option value="VOTER_ID">Voter ID</option>
                  <option value="NATIONAL_ID">National ID</option>
                </select>
              </div>

              <div className="form-group">
                <label htmlFor="licenseNumber" className="form-label">Driving License Number *</label>
                <input
                  id="licenseNumber"
                  type="text"
                  value={licenseNumber}
                  onChange={(e) => setLicenseNumber(e.target.value.toUpperCase())}
                  placeholder="DL-0420110012345"
                  className="form-input"
                  required
                  disabled={isSubmitting}
                />
              </div>
            </div>

            <div className="form-row mb-4">
              <div className="form-group">
                <label htmlFor="licenseExpiryDate" className="form-label">License Expiry Date *</label>
                <input
                  id="licenseExpiryDate"
                  type="date"
                  value={licenseExpiryDate}
                  onChange={(e) => setLicenseExpiryDate(e.target.value)}
                  className="form-input"
                  required
                  disabled={isSubmitting}
                />
              </div>

              <div className="form-group">
                <label htmlFor="docFile" className="form-label">
                  Upload License Document (PDF, PNG, JPG up to 5 MB)
                </label>
                <input
                  id="docFile"
                  type="file"
                  accept=".pdf,.png,.jpg,.jpeg"
                  onChange={handleFileChange}
                  className="form-input"
                  disabled={isSubmitting}
                />
                <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'block', marginTop: '0.25rem' }}>
                  Securely stored on private storage. Validated with magic-byte header inspection.
                </span>
              </div>
            </div>

            {uploadStatus && (
              <p style={{ color: 'var(--info)', fontSize: '0.85rem', marginBottom: '1rem', fontWeight: 500 }}>
                {uploadStatus}
              </p>
            )}

            <Button
              type="submit"
              variant="primary"
              size="lg"
              isLoading={isSubmitting}
              style={{ width: '100%', marginTop: '0.5rem' }}
            >
              {verification ? 'Update & Resubmit Verification' : 'Submit for Verification →'}
            </Button>
          </form>
        )}
      </div>
    </div>
  );
};

export default CustomerVerificationPage;
