import React, { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { buildPurposeDestination, loadBookingIntent, type BookingIntent } from '../utils/bookingIntent';
import Button from '../components/common/Button';
import ErrorAlert from '../components/common/ErrorAlert';

type AccountPurpose = 'CUSTOMER' | 'OWNER' | 'DRIVER';

export const RegisterPage: React.FC = () => {
  const { register, isAuthenticated, user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const routeState = (location.state as { intent?: BookingIntent; email?: string } | null) || null;
  const activeBookingIntent = routeState?.intent || loadBookingIntent();

  // Selected Purpose
  const [purpose, setPurpose] = useState<AccountPurpose>('CUSTOMER');

  // Common Fields
  const [firstName, setFirstName] = useState<string>('');
  const [lastName, setLastName] = useState<string>('');
  const [email, setEmail] = useState<string>(() => routeState?.email || '');
  const [phone, setPhone] = useState<string>('');
  const [password, setPassword] = useState<string>('');
  const [confirmPassword, setConfirmPassword] = useState<string>('');

  // Driver-specific fields
  const [licenseNumber, setLicenseNumber] = useState<string>('');
  const [licenseExpiryDate, setLicenseExpiryDate] = useState<string>('');
  const [experienceYears, setExperienceYears] = useState<number>(2);

  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  React.useEffect(() => {
    if (isAuthenticated && user) {
      const dest =
        user.role === 'CUSTOMER' && activeBookingIntent
          ? buildPurposeDestination(activeBookingIntent)
          : user.onboarding_status?.recommended_destination || (
              user.role === 'ADMIN' ? '/admin/drivers' :
              user.role === 'OWNER' || user.role === 'CAR_OWNER' ? '/owner/cars' :
              user.role === 'DRIVER' ? '/driver/profile' : '/cars'
            );
      navigate(dest, { replace: true });
    }
  }, [isAuthenticated, user, navigate, activeBookingIntent]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);

    // Validation
    if (!firstName.trim() || !lastName.trim() || !email.trim() || !phone.trim() || !password) {
      setErrorMessage('Please fill in all required basic account fields.');
      return;
    }

    if (password.length < 6) {
      setErrorMessage('Password must be at least 6 characters long.');
      return;
    }

    if (password !== confirmPassword) {
      setErrorMessage('Passwords do not match.');
      return;
    }

    // Role-specific validation
    if (purpose === 'DRIVER') {
      if (!licenseNumber.trim()) {
        setErrorMessage('Driving license number is required for driver partner registration.');
        return;
      }
      if (!licenseExpiryDate) {
        setErrorMessage('Driving license expiry date is required.');
        return;
      }
      const expDate = new Date(licenseExpiryDate);
      if (expDate <= new Date()) {
        setErrorMessage('Driving license must not be expired.');
        return;
      }
    }

    setIsSubmitting(true);
    try {
      const registeredUser = await register({
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        email: email.trim().toLowerCase(),
        phone: phone.trim(),
        password,
        role: purpose,
        license_number: purpose === 'DRIVER' ? licenseNumber.trim().toUpperCase() : undefined,
        license_expiry_date: purpose === 'DRIVER' ? licenseExpiryDate : undefined,
        experience_years: purpose === 'DRIVER' ? Number(experienceYears) : undefined,
      });

      const dest =
        purpose === 'CUSTOMER' && activeBookingIntent
          ? buildPurposeDestination(activeBookingIntent)
          : registeredUser.onboarding_status?.recommended_destination || (
              purpose === 'OWNER' ? '/owner/cars' :
              purpose === 'DRIVER' ? '/driver/profile' : '/cars'
            );
      navigate(dest, { replace: true });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Registration failed. Please try again.';
      setErrorMessage(msg);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-card auth-card-lg">
        <div className="auth-header">
          <Link to="/" className="auth-brand">
            <span className="brand-logo">🚗</span>
            <span className="brand-text">Go<span className="brand-highlight">Cars</span></span>
          </Link>
          <h1 className="auth-title">Join GoCars</h1>
          <p className="auth-subtitle">Select your account purpose to get started with the right onboarding experience</p>
        </div>

        {errorMessage && (
          <ErrorAlert
            message={errorMessage}
            className="auth-error"
          />
        )}

        {/* Purpose Selection Cards */}
        <div className="form-group mb-6">
          <label className="form-label" style={{ fontWeight: 600, fontSize: '0.95rem' }}>
            Choose What You Want to Do
          </label>
          <div className="role-selector-grid">
            <div
              className={`role-option-card ${purpose === 'CUSTOMER' ? 'active' : ''}`}
              onClick={() => setPurpose('CUSTOMER')}
              role="button"
              tabIndex={0}
            >
              <div style={{ fontSize: '1.75rem', marginBottom: '0.35rem' }}>🚙</div>
              <span className="role-title">Rent a car</span>
              <span className="role-desc">Customer: Self-drive rentals or trips with professional chauffeurs</span>
            </div>

            <div
              className={`role-option-card ${purpose === 'OWNER' ? 'active' : ''}`}
              onClick={() => setPurpose('OWNER')}
              role="button"
              tabIndex={0}
            >
              <div style={{ fontSize: '1.75rem', marginBottom: '0.35rem' }}>🔑</div>
              <span className="role-title">Attach my car</span>
              <span className="role-desc">Vehicle Owner: Attach your vehicle to the fleet and earn weekly payouts</span>
            </div>

            <div
              className={`role-option-card ${purpose === 'DRIVER' ? 'active' : ''}`}
              onClick={() => setPurpose('DRIVER')}
              role="button"
              tabIndex={0}
            >
              <div style={{ fontSize: '1.75rem', marginBottom: '0.35rem' }}>🧑‍✈️</div>
              <span className="role-title">Drive with GoCars</span>
              <span className="role-desc">Chauffeur: Join the verified driver partner network for daily assignments</span>
            </div>
          </div>
        </div>

        {/* Onboarding Purpose Explainer Notice */}
        <div style={{
          backgroundColor: 'var(--color-bg-secondary, #f8fafc)',
          borderLeft: '4px solid var(--color-primary, #3b82f6)',
          padding: '0.75rem 1rem',
          borderRadius: '0.375rem',
          marginBottom: '1.5rem',
          fontSize: '0.875rem',
          color: 'var(--color-text-secondary, #475569)',
        }}>
          {purpose === 'CUSTOMER' && (
            <span><strong>Customer Account:</strong> Basic profile required now. Driving licence verification is only required if you choose <strong>SELF_DRIVE</strong> rentals.</span>
          )}
          {purpose === 'OWNER' && (
            <span><strong>Vehicle Owner:</strong> Account details required now. You'll register individual vehicles and their RC/insurance documents on the owner dashboard.</span>
          )}
          {purpose === 'DRIVER' && (
            <span><strong>Driver Partner:</strong> Licence credentials required upfront for platform verification before you can claim trips.</span>
          )}
        </div>

        <form onSubmit={handleSubmit} className="auth-form" noValidate>
          {/* Personal Info */}
          <div className="form-row">
            <div className="form-group">
              <label htmlFor="firstName" className="form-label">First Name *</label>
              <input
                id="firstName"
                type="text"
                value={firstName}
                onChange={(e) => setFirstName(e.target.value)}
                placeholder="Aarav"
                className="form-input"
                required
                disabled={isSubmitting}
              />
            </div>
            <div className="form-group">
              <label htmlFor="lastName" className="form-label">Last Name *</label>
              <input
                id="lastName"
                type="text"
                value={lastName}
                onChange={(e) => setLastName(e.target.value)}
                placeholder="Sharma"
                className="form-input"
                required
                disabled={isSubmitting}
              />
            </div>
          </div>

          <div className="form-row">
            <div className="form-group">
              <label htmlFor="email" className="form-label">Email Address *</label>
              <input
                id="email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="form-input"
                required
                autoComplete="email"
                disabled={isSubmitting}
              />
            </div>
            <div className="form-group">
              <label htmlFor="phone" className="form-label">Phone Number *</label>
              <input
                id="phone"
                type="tel"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+919876543210"
                className="form-input"
                required
                disabled={isSubmitting}
              />
            </div>
          </div>

          {/* Driver Partner Specific Fields */}
          {purpose === 'DRIVER' && (
            <div style={{
              border: '1px solid var(--color-border, #e2e8f0)',
              borderRadius: '0.5rem',
              padding: '1rem',
              marginBottom: '1rem',
              backgroundColor: '#fbfcfd'
            }}>
              <h3 style={{ fontSize: '0.95rem', fontWeight: 600, marginBottom: '0.75rem', color: '#1e293b' }}>
                Driver License & Verification Credentials
              </h3>
              <div className="form-row">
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
              </div>
              <div className="form-group">
                <label htmlFor="experienceYears" className="form-label">Driving Experience (Years) *</label>
                <input
                  id="experienceYears"
                  type="number"
                  min="0"
                  max="50"
                  value={experienceYears}
                  onChange={(e) => setExperienceYears(parseInt(e.target.value, 10) || 0)}
                  className="form-input"
                  required
                  disabled={isSubmitting}
                />
              </div>
            </div>
          )}

          {/* Password Credentials */}
          <div className="form-row">
            <div className="form-group">
              <label htmlFor="password" className="form-label">Password *</label>
              <input
                id="password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="At least 6 characters"
                className="form-input"
                required
                autoComplete="new-password"
                disabled={isSubmitting}
              />
            </div>
            <div className="form-group">
              <label htmlFor="confirmPassword" className="form-label">Confirm Password *</label>
              <input
                id="confirmPassword"
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Confirm password"
                className="form-input"
                required
                autoComplete="new-password"
                disabled={isSubmitting}
              />
            </div>
          </div>

          <Button
            type="submit"
            variant="primary"
            size="lg"
            isLoading={isSubmitting}
            className="btn-full mt-4"
          >
            {purpose === 'CUSTOMER' && 'Register to Rent Cars'}
            {purpose === 'OWNER' && 'Register to Attach Cars'}
            {purpose === 'DRIVER' && 'Register as Driver Partner'}
          </Button>
        </form>

        <div className="auth-footer">
          <p>
            Already have an account?{' '}
            <Link to="/login" className="auth-link">Sign In to GoCars</Link>
          </p>
        </div>
      </div>
    </div>
  );
};

export default RegisterPage;
