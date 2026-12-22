import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { changePassword, resendVerificationEmail } from '../api/auth';
import { getCustomerProfile, updateCustomerProfile } from '../api/customer';
import type { CustomerProfile } from '../types/customer';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import {
  ShieldCheckIcon,
  AlertCircleIcon,
  PhoneIcon,
  CheckCircleIcon,
} from '../components/common/Icons';

export const CustomerProfilePage: React.FC = () => {
  const { user } = useAuth();
  const [profile, setProfile] = useState<CustomerProfile | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [saving, setSaving] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Form states
  const [firstName, setFirstName] = useState<string>('');
  const [lastName, setLastName] = useState<string>('');
  const [phone, setPhone] = useState<string>('');
  const [emergencyContactName, setEmergencyContactName] = useState<string>('');
  const [emergencyContactPhone, setEmergencyContactPhone] = useState<string>('');

  // Security: Email verification & Change Password
  const [currentPassword, setCurrentPassword] = useState<string>('');
  const [newPassword, setNewPassword] = useState<string>('');
  const [confirmNewPassword, setConfirmNewPassword] = useState<string>('');
  const [securityMsg, setSecurityMsg] = useState<string | null>(null);
  const [securityErr, setSecurityErr] = useState<string | null>(null);
  const [changingPw, setChangingPw] = useState<boolean>(false);
  const [resendingVerify, setResendingVerify] = useState<boolean>(false);

  useEffect(() => {
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const data = await getCustomerProfile();
        setProfile(data);
        setFirstName(data.first_name || '');
        setLastName(data.last_name || '');
        setPhone(data.phone || '');
        setEmergencyContactName(data.emergency_contact_name || '');
        setEmergencyContactPhone(data.emergency_contact_phone || '');
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load profile.');
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const updated = await updateCustomerProfile({
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        phone: phone.trim(),
        emergency_contact_name: emergencyContactName.trim() || undefined,
        emergency_contact_phone: emergencyContactPhone.trim() || undefined,
      });
      setProfile(updated);
      setSuccessMsg('Profile and emergency contact information saved successfully!');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update profile.');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="container" style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
        <LoadingSpinner size="lg" text="Loading your profile..." />
      </div>
    );
  }

  const isVerified = profile?.onboarding_status?.is_verified ?? user?.onboarding_status?.is_verified ?? false;

  return (
    <div className="container" style={{ padding: '2rem 1rem', maxWidth: '800px' }}>
      <div style={{ marginBottom: '2rem' }}>
        <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>
          Customer Profile & Safety
        </h1>
        <p style={{ color: 'var(--text-muted)', marginTop: '0.35rem' }}>
          Manage your personal information, emergency contacts, and driving license verification status.
        </p>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
      {successMsg && (
        <div
          className="alert alert-success"
          style={{
            marginBottom: '1.5rem',
            padding: '1rem',
            borderRadius: 'var(--radius-sm)',
            display: 'flex',
            alignItems: 'center',
            gap: '0.5rem',
          }}
        >
          <CheckCircleIcon size={18} color="#16a34a" />
          <span>{successMsg}</span>
        </div>
      )}

      {/* Verification Status Banner */}
      <div
        className="card"
        style={{
          padding: '1.5rem',
          marginBottom: '2rem',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '1rem',
          backgroundColor: isVerified ? 'rgba(22, 163, 74, 0.05)' : 'rgba(245, 158, 11, 0.05)',
          border: `1px solid ${isVerified ? 'rgba(22, 163, 74, 0.2)' : 'rgba(245, 158, 11, 0.2)'}`,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
          {isVerified ? (
            <ShieldCheckIcon size={32} color="#16a34a" />
          ) : (
            <AlertCircleIcon size={32} color="#d97706" />
          )}
          <div>
            <h3 style={{ margin: 0, fontSize: '1.1rem', color: 'var(--text-main)' }}>
              {isVerified ? 'Driving License KYC Verified' : 'Driving License Verification Required'}
            </h3>
            <span style={{ fontSize: '0.875rem', color: 'var(--text-muted)' }}>
              {isVerified
                ? 'Your driving license is approved for all self-drive vehicle rentals across India.'
                : 'Upload your driving license to rent and drive vehicles independently.'}
            </span>
          </div>
        </div>
        <Link
          to="/customer/verification"
          className={`btn btn-sm ${isVerified ? 'btn-outline' : 'btn-primary'}`}
        >
          {isVerified ? 'View License Details' : 'Complete Verification'}
        </Link>
      </div>

      {/* Profile Form */}
      <div className="card" style={{ padding: '1.75rem' }}>
        <form onSubmit={handleSubmit}>
          <h2 style={{ fontSize: '1.25rem', fontWeight: 700, marginBottom: '1.25rem', color: 'var(--text-main)' }}>
            Personal Details
          </h2>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
            <div className="form-group">
              <label className="form-label" htmlFor="first-name">First Name</label>
              <input
                id="first-name"
                type="text"
                className="form-input"
                value={firstName}
                onChange={(e) => setFirstName(e.target.value)}
                required
              />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="last-name">Last Name</label>
              <input
                id="last-name"
                type="text"
                className="form-input"
                value={lastName}
                onChange={(e) => setLastName(e.target.value)}
                required
              />
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '2rem' }}>
            <div className="form-group">
              <label className="form-label" htmlFor="email-addr">Email Address (Immutable)</label>
              <input
                id="email-addr"
                type="email"
                className="form-input"
                value={profile?.email || ''}
                disabled
                style={{ backgroundColor: 'var(--bg-secondary)', cursor: 'not-allowed' }}
              />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="primary-phone">Primary Phone Number</label>
              <input
                id="primary-phone"
                type="tel"
                className="form-input"
                placeholder="+91 98765 43210"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />
            </div>
          </div>

          <hr style={{ border: 'none', borderTop: '1px solid var(--border-color)', margin: '1.5rem 0' }} />

          <div style={{ marginBottom: '1.5rem' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.35rem' }}>
              <PhoneIcon size={18} color="var(--primary)" />
              <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0, color: 'var(--text-main)' }}>
                Emergency Contact Details
              </h2>
            </div>
            <p style={{ fontSize: '0.875rem', color: 'var(--text-muted)', margin: 0 }}>
              Designate a trusted contact to notify in the rare event of a roadside incident or safety alert.
            </p>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '2rem' }}>
            <div className="form-group">
              <label className="form-label" htmlFor="emergency-name">Contact Full Name</label>
              <input
                id="emergency-name"
                type="text"
                className="form-input"
                placeholder="e.g. Priya Sharma (Spouse)"
                value={emergencyContactName}
                onChange={(e) => setEmergencyContactName(e.target.value)}
              />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="emergency-phone">Emergency Phone Number</label>
              <input
                id="emergency-phone"
                type="tel"
                className="form-input"
                placeholder="+91 91234 56789"
                value={emergencyContactPhone}
                onChange={(e) => setEmergencyContactPhone(e.target.value)}
              />
            </div>
          </div>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '1rem' }}>
            <Button type="submit" variant="primary" isLoading={saving}>
              Save Profile Changes
            </Button>
          </div>
        </form>
      </div>

      {/* Email Verification & Password Security Section */}
      <div className="card" style={{ padding: '2rem', marginTop: '1.5rem' }}>
        <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: '0 0 0.75rem', color: 'var(--text-main)' }}>
          Account Security &amp; Email Verification
        </h2>

        {securityErr && <ErrorAlert message={securityErr} onClose={() => setSecurityErr(null)} />}
        {securityMsg && (
          <div className="alert alert-success" style={{ marginBottom: '1rem' }}>
            <span>✓ {securityMsg}</span>
          </div>
        )}

        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '0.75rem',
            padding: '0.85rem 1rem',
            backgroundColor: '#f8fafc',
            borderRadius: 'var(--radius-sm)',
            border: '1px solid var(--border-color)',
            marginBottom: '1.5rem',
          }}
        >
          <div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', fontWeight: 600 }}>
              Primary Email ({user?.email || profile?.email})
            </div>
            <div style={{ fontWeight: 700, color: user?.email_verified ? 'var(--success)' : '#b45309' }}>
              {user?.email_verified ? '✓ Verified via SMTP Email' : '⏳ Pending Email Verification'}
            </div>
          </div>
          {!user?.email_verified && (user?.email || profile?.email) && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={resendingVerify}
              onClick={async () => {
                setResendingVerify(true);
                setSecurityErr(null);
                setSecurityMsg(null);
                try {
                  const res = await resendVerificationEmail(user?.email || profile?.email || '');
                  setSecurityMsg(res.message);
                } catch (err) {
                  setSecurityErr(err instanceof Error ? err.message : 'Failed to resend verification email.');
                } finally {
                  setResendingVerify(false);
                }
              }}
            >
              {resendingVerify ? 'Sending...' : 'Resend Verification Email'}
            </Button>
          )}
        </div>

        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setSecurityErr(null);
            setSecurityMsg(null);
            if (!currentPassword || newPassword.length < 6) {
              setSecurityErr('Enter your current password and a new password of at least 6 characters.');
              return;
            }
            if (newPassword !== confirmNewPassword) {
              setSecurityErr('New passwords do not match.');
              return;
            }
            setChangingPw(true);
            try {
              const res = await changePassword(currentPassword, newPassword);
              setSecurityMsg(res.message);
              setCurrentPassword('');
              setNewPassword('');
              setConfirmNewPassword('');
            } catch (err) {
              setSecurityErr(err instanceof Error ? err.message : 'Failed to change password.');
            } finally {
              setChangingPw(false);
            }
          }}
        >
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', marginBottom: '1.25rem' }}>
            <div className="form-group">
              <label className="form-label" htmlFor="sec-cur-pw">Current Password</label>
              <input
                id="sec-cur-pw"
                type="password"
                className="form-input"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
              />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="sec-new-pw">New Password</label>
              <input
                id="sec-new-pw"
                type="password"
                className="form-input"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="sec-conf-pw">Confirm New Password</label>
              <input
                id="sec-conf-pw"
                type="password"
                className="form-input"
                value={confirmNewPassword}
                onChange={(e) => setConfirmNewPassword(e.target.value)}
              />
            </div>
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <Button type="submit" variant="primary" size="md" isLoading={changingPw}>
              Change Password
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default CustomerProfilePage;
