import React, { Suspense, useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { getHealth } from '../api/client';
import { useAuth } from '../context/AuthContext';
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
  const navigate = useNavigate();
  const { isAuthenticated } = useAuth();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [isLoadingHealth, setIsLoadingHealth] = useState<boolean>(true);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [entranceCompleted, setEntranceCompleted] = useState<boolean>(false);
  const [stayOnShowroom, setStayOnShowroom] = useState<boolean>(() => {
    if (typeof window === 'undefined' || typeof window.sessionStorage === 'undefined') return false;
    return window.sessionStorage.getItem('gocars_intro_seen') === '1';
  });

  const handleEntranceComplete = useCallback(() => {
    setEntranceCompleted(true);
  }, []);

  useEffect(() => {
    if (isAuthenticated || stayOnShowroom || !entranceCompleted) return;
    const timer = window.setTimeout(() => {
      try {
        window.sessionStorage.setItem('gocars_intro_seen', '1');
      } catch {
        // Ignore storage errors
      }
      navigate('/login');
    }, 1200);
    return () => window.clearTimeout(timer);
  }, [isAuthenticated, stayOnShowroom, entranceCompleted, navigate]);

  const handleStayOnShowroom = () => {
    setStayOnShowroom(true);
    try {
      window.sessionStorage.setItem('gocars_intro_seen', '1');
    } catch {
      // Ignore storage errors
    }
  };

  const handleContinueToLogin = () => {
    try {
      window.sessionStorage.setItem('gocars_intro_seen', '1');
    } catch {
      // Ignore storage errors
    }
    navigate(isAuthenticated ? '/customer/dashboard' : '/login');
  };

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
    <div className="landing-page landing-page--fullscreen">
      {/* Step 1: Full-Viewport Real 3D Ferrari Entrance & go_cars Brand Stage */}
      <section className="hero-fullscreen-section" aria-label="go_cars 3D Showroom Entrance">
        <div className="hero-fullscreen-canvas-layer">
          <Suspense
            fallback={
              <div className="hero-3d-fallback" style={{ minHeight: '100dvh', borderRadius: 0 }}>
                <div className="hero-fallback-badge">Preparing go_cars 3D Showroom...</div>
              </div>
            }
          >
            <HeroCarShowcase3D onEntranceComplete={handleEntranceComplete} />
          </Suspense>
        </div>

        {/* Top Cinematic go_cars Brand Overlay */}
        <div className="hero-fullscreen-top-overlay">
          <span className="hero-tagline hero-tagline--dark">
            <ShieldCheckIcon size={14} color="#fda4af" />
            <span>
              {entranceCompleted
                ? !isAuthenticated && !stayOnShowroom
                  ? 'Showroom Complete — Launching Email Login...'
                  : 'GoCars Interactive Showroom Ready'
                : 'Launching go_cars 3D Showroom...'}
            </span>
          </span>
          <h1 className="gocars-brand-headline" data-testid="gocars-brand-title">
            <span className="gocars-word-go">go_</span>
            <span className="gocars-word-cars">cars</span>
          </h1>
          <p className="hero-fullscreen-subtitle">
            Rent a car. Drive yourself. Or travel with a driver.
          </p>
          {!isAuthenticated && !stayOnShowroom && (
            <button
              type="button"
              onClick={handleStayOnShowroom}
              style={{
                marginTop: '0.6rem',
                pointerEvents: 'auto',
                background: 'rgba(15, 23, 42, 0.65)',
                border: '1px solid rgba(255, 255, 255, 0.28)',
                color: '#e2e8f0',
                borderRadius: '999px',
                padding: '0.25rem 0.75rem',
                fontSize: '0.72rem',
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              Stay on Showroom
            </button>
          )}
        </div>

        {/* Bottom Floating CTAs */}
        <div className="hero-fullscreen-bottom-overlay">
          <div className="hero-cta-group hero-cta-group--centered">
            <Link to="/cars" className="btn btn-primary btn-lg">
              <span>Explore Fleet</span>
              <ArrowRightIcon size={16} />
            </Link>
            <Link
              to="/drivers"
              className="btn btn-outline btn-lg"
              style={{ color: '#ffffff', borderColor: 'rgba(255,255,255,0.4)', backgroundColor: 'rgba(15, 23, 42, 0.55)' }}
            >
              Hire Chauffeur
            </Link>
            <button
              type="button"
              onClick={handleContinueToLogin}
              className="btn btn-secondary btn-lg"
            >
              {isAuthenticated ? 'Open Dashboard' : 'Continue to Login'}
            </button>
          </div>
          <a href="#products" className="hero-scroll-hint">
            Scroll for Mobility Products ↓
          </a>
        </div>
      </section>

      {/* Below-the-fold Overview & Gateway Health */}
      <div className="landing-below-fold">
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

        {/* Three Distinct Booking Products */}
        <section className="features-section" id="products">
          <div className="section-header">
            <h2>Three Tailored Mobility Products</h2>
            <p>Choose the exact mobility solution designed for your journey with complete pricing transparency.</p>
          </div>
          <div className="features-grid">
            <div className="feature-card">
              <div className="feature-icon" aria-hidden="true" style={{ color: 'var(--primary)' }}>
                <SteeringWheelIcon size={32} />
              </div>
              <h3>1. Self-Drive Rental</h3>
              <p>
                <strong>You drive.</strong> Select a sanitized vehicle from our curated fleet. Zero chauffeur allowances, transparent security deposits, and full vehicle inspection checklists.
              </p>
              <div style={{ marginTop: 'auto', paddingTop: '1.25rem' }}>
                <Link to="/cars?bookingType=SELF_DRIVE" className="btn btn-outline btn-sm">
                  <span>Browse Self-Drive</span>
                  <span aria-hidden="true">→</span>
                </Link>
              </div>
            </div>

            <div className="feature-card">
              <div className="feature-icon" aria-hidden="true" style={{ color: 'var(--primary)' }}>
                <CarIcon size={32} />
              </div>
              <h3>2. Car + Chauffeur</h3>
              <p>
                <strong>Vehicle & driver included.</strong> Pick your favorite vehicle and travel in relaxed comfort with an authorized, background-checked GoCars chauffeur.
              </p>
              <div style={{ marginTop: 'auto', paddingTop: '1.25rem' }}>
                <Link to="/cars?bookingType=WITH_DRIVER" className="btn btn-outline btn-sm">
                  <span>Book Car + Driver</span>
                  <span aria-hidden="true">→</span>
                </Link>
              </div>
            </div>

            <div className="feature-card">
              <div className="feature-icon" aria-hidden="true" style={{ color: 'var(--primary)' }}>
                <DriverIcon size={32} />
              </div>
              <h3>3. Chauffeur Only</h3>
              <p>
                <strong>No vehicle supplied.</strong> Hire an experienced, verified professional driver for your personal vehicle. Zero car rental costs and zero security deposit.
              </p>
              <div style={{ marginTop: 'auto', paddingTop: '1.25rem' }}>
                <Link to="/drivers?bookingType=DRIVER_ONLY" className="btn btn-outline btn-sm">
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
    </div>
  );
};

export default LandingPage;
