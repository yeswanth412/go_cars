import React, { Suspense, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getHealth } from '../api/client';
import { getApiBaseUrl } from '../utils/imageUrl';
import type { HealthResponse } from '../types';
import Button from '../components/common/Button';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import {
  CarIcon,
  SteeringWheelIcon,
  DriverIcon,
  ShieldCheckIcon,
  ArrowRightIcon,
  CheckCircleIcon,
  AlertCircleIcon,
} from '../components/common/Icons';

const HeroCarShowcase3D = React.lazy(() => import('../components/landing/HeroCarShowcase3D'));

export const LandingPage: React.FC = () => {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [isLoadingHealth, setIsLoadingHealth] = useState<boolean>(true);
  const [healthError, setHealthError] = useState<string | null>(null);

  const checkApiHealth = async () => {
    setIsLoadingHealth(true);
    setHealthError(null);
    try {
      const data = await getHealth();
      setHealth(data);
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Unable to connect to GoCars API';
      setHealthError(message);
      setHealth(null);
    } finally {
      setIsLoadingHealth(false);
    }
  };

  useEffect(() => {
    checkApiHealth();
  }, []);

  return (
    <div className="landing-page">
      {/* API Connectivity Bar */}
      <section className="health-banner-section">
        <div className="health-banner">
          <div className="health-status-info">
            <span className="health-label">System Gateway:</span>
            {isLoadingHealth && (
              <span className="status-badge status-badge-warning status-badge-sm">
                <LoadingSpinner size="sm" />
                <span>Checking API Gateway...</span>
              </span>
            )}
            {!isLoadingHealth && health && (
              <span className="status-badge status-badge-success status-badge-sm">
                <CheckCircleIcon size={12} />
                <span>API Gateway Active — {health.message}</span>
              </span>
            )}
            {!isLoadingHealth && healthError && (
              <span className="status-badge status-badge-error status-badge-sm">
                <AlertCircleIcon size={12} />
                <span>API Disconnected</span>
              </span>
            )}
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={checkApiHealth}
            isLoading={isLoadingHealth}
          >
            Check Connection
          </Button>
        </div>
        {healthError && (
          <div className="health-error-container" style={{ marginTop: '0.75rem' }}>
            <ErrorAlert
              message={`Backend Service Unavailable: ${healthError}. Ensure the FastAPI server is reachable at ${getApiBaseUrl()}.`}
              onRetry={checkApiHealth}
            />
          </div>
        )}
      </section>

      {/* Hero Section with Cinematic 3D Car Entrance */}
      <section className="hero-section">
        <div className="hero-split-grid">
          <div className="hero-content">
            <span className="hero-tagline">
              <ShieldCheckIcon size={14} color="var(--primary)" />
              <span>Premium Verified Mobility Platform</span>
            </span>
            <h1 className="hero-title">
              Rent a car.<br />
              Drive yourself.<br />
              Or travel with a driver.
            </h1>
            <p className="hero-subtitle">
              Curated vehicle rentals and background-verified chauffeur services across top Indian cities. Dynamic category pricing, double-entry financial protection, and SMTP + OTP security.
            </p>
            <div className="hero-cta-group">
              <Link to="/cars" className="btn btn-primary btn-lg">
                <span>Explore Fleet</span>
                <ArrowRightIcon size={16} />
              </Link>
              <Link to="/drivers" className="btn btn-outline btn-lg" style={{ color: '#ffffff', borderColor: 'rgba(255,255,255,0.35)' }}>
                Hire Chauffeur
              </Link>
              <Link to="/login" className="btn btn-secondary btn-lg">
                Sign In
              </Link>
            </div>
          </div>

          <div className="hero-3d-column">
            <Suspense
              fallback={
                <div className="hero-3d-fallback">
                  <div className="hero-fallback-badge">Preparing 3D Showroom...</div>
                </div>
              }
            >
              <HeroCarShowcase3D />
            </Suspense>
          </div>
        </div>
      </section>

      {/* Three Distinct Booking Products */}
      <section className="features-section" id="products">
        <div className="section-header">
          <h2>Three Tailored Mobility Products</h2>
          <p>Choose the exact mobility solution designed for your journey with complete pricing transparency.</p>
        </div>
        <div className="features-grid">
          {/* Product 1: Self Drive */}
          <div className="feature-card">
            <div className="feature-icon" aria-hidden="true" style={{ color: 'var(--primary)' }}>
              <SteeringWheelIcon size={32} />
            </div>
            <h3>1. Self-Drive Rental</h3>
            <p>
              <strong>You drive.</strong> Select a sanitized vehicle from our curated fleet. Zero chauffeur allowances, transparent security deposits, and full vehicle inspection checklists.
            </p>
            <div style={{ marginTop: 'auto', paddingTop: '1.25rem' }}>
              <Link to="/cars" className="btn btn-outline btn-sm">
                <span>Browse Self-Drive</span>
                <span aria-hidden="true">→</span>
              </Link>
            </div>
          </div>

          {/* Product 2: With Driver */}
          <div className="feature-card">
            <div className="feature-icon" aria-hidden="true" style={{ color: 'var(--primary)' }}>
              <CarIcon size={32} />
            </div>
            <h3>2. Car + Chauffeur</h3>
            <p>
              <strong>Vehicle & driver included.</strong> Pick your favorite vehicle and travel in relaxed comfort with an authorized, background-checked GoCars chauffeur.
            </p>
            <div style={{ marginTop: 'auto', paddingTop: '1.25rem' }}>
              <Link to="/cars" className="btn btn-outline btn-sm">
                <span>Book Car + Driver</span>
                <span aria-hidden="true">→</span>
              </Link>
            </div>
          </div>

          {/* Product 3: Driver Only */}
          <div className="feature-card">
            <div className="feature-icon" aria-hidden="true" style={{ color: 'var(--primary)' }}>
              <DriverIcon size={32} />
            </div>
            <h3>3. Chauffeur Only</h3>
            <p>
              <strong>No vehicle supplied.</strong> Hire an experienced, verified professional driver for your personal vehicle. Zero car rental costs and zero security deposit.
            </p>
            <div style={{ marginTop: 'auto', paddingTop: '1.25rem' }}>
              <Link to="/drivers" className="btn btn-outline btn-sm">
                <span>Browse Chauffeurs</span>
                <span aria-hidden="true">→</span>
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Value Propositions */}
      <section className="features-section" id="how-it-works">
        <div className="section-header">
          <h2>Engineered for Trust & Reliability</h2>
          <p>Modern mobility built with institutional financial security and strict operational standards.</p>
        </div>
        <div className="features-grid">
          <div className="feature-card">
            <div className="feature-icon" aria-hidden="true" style={{ color: 'var(--primary)' }}>
              <CarIcon size={28} />
            </div>
            <h3>Verified Modern Fleet</h3>
            <p>
              Every vehicle undergoes strict registration checks, fitness verification, and scheduled sanitization before listing.
            </p>
          </div>
          <div className="feature-card">
            <div className="feature-icon" aria-hidden="true" style={{ color: 'var(--primary)' }}>
              <DriverIcon size={28} />
            </div>
            <h3>Licensed Chauffeur Network</h3>
            <p>
              Professional drivers with verified commercial licenses, criminal background checks, and logged trip executions.
            </p>
          </div>
          <div className="feature-card">
            <div className="feature-icon" aria-hidden="true" style={{ color: 'var(--primary)' }}>
              <ShieldCheckIcon size={28} />
            </div>
            <h3>Double-Entry Financial Ledger</h3>
            <p>
              Complete transparency with double-entry journal records, isolated security deposit liability accounts, and verifiable settlements.
            </p>
          </div>
        </div>
      </section>
    </div>
  );
};

export default LandingPage;
