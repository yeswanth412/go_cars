import React, { useState } from 'react';
import { Outlet, Link, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import Button from '../components/common/Button';
import {
  CarIcon,
  MenuIcon,
  XIcon,
  UserIcon,
  LogOutIcon,
  ChevronDownIcon,
  ShieldCheckIcon,
} from '../components/common/Icons';

export const MainLayout: React.FC = () => {
  const { user, isAuthenticated, logout, switchRole } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileMenuOpen, setMobileMenuOpen] = useState<boolean>(false);

  const handleLogout = () => {
    logout();
    setMobileMenuOpen(false);
    navigate('/', { replace: true });
  };

  const availableRoles =
    user?.allowed_roles && user.allowed_roles.length > 0
      ? user.allowed_roles
      : user?.role === 'ADMIN'
      ? ['ADMIN', 'CUSTOMER', 'OWNER', 'DRIVER']
      : [user?.role || 'CUSTOMER'];

  const handleRoleSwitch = async (e: React.ChangeEvent<HTMLSelectElement>) => {
    const newRole = e.target.value;
    if (newRole === user?.role) return;
    try {
      const updated = await switchRole(newRole);
      setMobileMenuOpen(false);
      const dest =
        updated.onboarding_status?.recommended_destination ||
        (newRole === 'ADMIN'
          ? '/admin/dashboard'
          : newRole === 'OWNER' || newRole === 'CAR_OWNER'
          ? '/owner/dashboard'
          : newRole === 'DRIVER'
          ? '/driver/dashboard'
          : '/customer/dashboard');
      navigate(dest);
    } catch {
      // Handled in context
    }
  };

  const isActive = (path: string) => {
    if (path === '/' && location.pathname === '/') return true;
    if (path !== '/' && location.pathname.startsWith(path)) return true;
    return false;
  };

  const isImmersiveLanding = location.pathname === '/';

  return (
    <div className={`app-container${isImmersiveLanding ? ' app-container--immersive' : ''}`}>
      <header className={`navbar${isImmersiveLanding ? ' navbar--immersive' : ''}`}>
        <div className="navbar-container">
          <Link
            to="/"
            className="navbar-brand"
            onClick={() => setMobileMenuOpen(false)}
            aria-label="GoCars Homepage"
          >
            <div className="brand-badge" aria-hidden="true">
              <CarIcon size={20} color="#ffffff" />
            </div>
            <span className="brand-text">
              Go<span className="brand-highlight">Cars</span>
            </span>
          </Link>

          {/* Desktop Navigation */}
          <nav className="navbar-nav desktop-nav" aria-label="Main navigation">
            <Link to="/" className={`nav-link ${isActive('/') && location.pathname === '/' ? 'active' : ''}`}>
              Home
            </Link>
            <Link to="/cars" className={`nav-link ${isActive('/cars') ? 'active' : ''}`}>
              Browse Fleet
            </Link>
            <Link to="/drivers" className={`nav-link ${isActive('/drivers') ? 'active' : ''}`}>
              Chauffeurs
            </Link>

            {/* Role: Customer */}
            {isAuthenticated && user?.role === 'CUSTOMER' && (
              <>
                <Link to="/customer/dashboard" className={`nav-link ${isActive('/customer/dashboard') ? 'active' : ''}`}>
                  Dashboard
                </Link>
                <Link to="/bookings" className={`nav-link ${isActive('/bookings') ? 'active' : ''}`}>
                  My Bookings
                </Link>
                <Link to="/customer/verification" className={`nav-link ${isActive('/customer/verification') ? 'active' : ''}`}>
                  KYC
                </Link>
                <Link to="/customer/profile" className={`nav-link ${isActive('/customer/profile') ? 'active' : ''}`}>
                  Profile
                </Link>
                <Link to="/customer/support" className={`nav-link ${isActive('/customer/support') ? 'active' : ''}`}>
                  Support
                </Link>
                <Link to="/notifications" className={`nav-link ${isActive('/notifications') ? 'active' : ''}`}>
                  Alerts
                </Link>
              </>
            )}

            {/* Role: Owner */}
            {isAuthenticated && (user?.role === 'OWNER' || user?.role === 'CAR_OWNER') && (
              <>
                <Link to="/owner/dashboard" className={`nav-link ${isActive('/owner/dashboard') ? 'active' : ''}`}>
                  Dashboard
                </Link>
                <Link to="/owner/cars" className={`nav-link ${isActive('/owner/cars') ? 'active' : ''}`}>
                  Fleet
                </Link>
                <Link to="/owner/earnings" className={`nav-link ${isActive('/owner/earnings') ? 'active' : ''}`}>
                  Earnings
                </Link>
                <Link to="/notifications" className={`nav-link ${isActive('/notifications') ? 'active' : ''}`}>
                  Alerts
                </Link>
              </>
            )}

            {/* Role: Driver */}
            {isAuthenticated && user?.role === 'DRIVER' && (
              <>
                <Link to="/driver/dashboard" className={`nav-link ${isActive('/driver/dashboard') ? 'active' : ''}`}>
                  Driver Console
                </Link>
                <Link to="/driver/profile" className={`nav-link ${isActive('/driver/profile') ? 'active' : ''}`}>
                  License Profile
                </Link>
                <Link to="/driver/earnings" className={`nav-link ${isActive('/driver/earnings') ? 'active' : ''}`}>
                  Earnings
                </Link>
                <Link to="/notifications" className={`nav-link ${isActive('/notifications') ? 'active' : ''}`}>
                  Alerts
                </Link>
              </>
            )}

            {/* Role: Admin */}
            {isAuthenticated && user?.role === 'ADMIN' && (
              <>
                <Link to="/admin/dashboard" className={`nav-link ${isActive('/admin/dashboard') ? 'active' : ''}`}>
                  Admin
                </Link>
                <Link to="/admin/owners" className={`nav-link ${isActive('/admin/owners') ? 'active' : ''}`}>
                  Owners
                </Link>
                <Link to="/admin/drivers" className={`nav-link ${isActive('/admin/drivers') ? 'active' : ''}`}>
                  Drivers
                </Link>
                <Link to="/admin/cars" className={`nav-link ${isActive('/admin/cars') ? 'active' : ''}`}>
                  Cars
                </Link>
                <Link to="/admin/customers" className={`nav-link ${isActive('/admin/customers') ? 'active' : ''}`}>
                  Customers
                </Link>
                <Link to="/admin/bookings" className={`nav-link ${isActive('/admin/bookings') ? 'active' : ''}`}>
                  Bookings
                </Link>
                <Link to="/admin/settlements" className={`nav-link ${isActive('/admin/settlements') ? 'active' : ''}`}>
                  Settlements
                </Link>
                <Link to="/admin/payouts" className={`nav-link ${isActive('/admin/payouts') ? 'active' : ''}`}>
                  Payouts
                </Link>
                <Link to="/admin/operations" className={`nav-link ${isActive('/admin/operations') ? 'active' : ''}`}>
                  Ops
                </Link>
                <Link to="/admin/support" className={`nav-link ${isActive('/admin/support') ? 'active' : ''}`}>
                  Support
                </Link>
              </>
            )}
          </nav>

          {/* Desktop Actions & Role Switcher */}
          <div className="navbar-actions desktop-actions">
            {isAuthenticated && user ? (
              <div className="navbar-user-menu">
                <div className="user-profile-pill">
                  <div className="user-avatar" aria-hidden="true">
                    <UserIcon size={14} />
                  </div>
                  <span className="user-name">{user.first_name || user.email.split('@')[0]}</span>

                  {availableRoles.length > 1 ? (
                    <div className="role-switcher-wrapper">
                      <select
                        value={user.role}
                        onChange={handleRoleSwitch}
                        className="role-switcher-select"
                        title="Switch active user role"
                        aria-label="Switch active user role"
                      >
                        {availableRoles.map((r) => (
                          <option key={r} value={r}>
                            Role: {r}
                          </option>
                        ))}
                      </select>
                      <span className="role-switcher-arrow" aria-hidden="true">
                        <ChevronDownIcon size={12} />
                      </span>
                    </div>
                  ) : (
                    <span className={`user-role-badge role-${user.role.toLowerCase()}`}>
                      {user.role}
                    </span>
                  )}
                </div>

                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleLogout}
                  title="Sign out of GoCars"
                  aria-label="Sign out"
                >
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                    <LogOutIcon size={14} />
                    <span>Sign Out</span>
                  </span>
                </Button>
              </div>
            ) : (
              <div className="navbar-auth-buttons">
                <Link to="/login" className="btn btn-outline btn-sm">
                  Sign In
                </Link>
                <Link to="/register" className="btn btn-primary btn-sm">
                  Register
                </Link>
              </div>
            )}
          </div>

          {/* Mobile Menu Toggle Button */}
          <button
            type="button"
            className="mobile-menu-toggle"
            onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
            aria-expanded={mobileMenuOpen}
            aria-label={mobileMenuOpen ? 'Close navigation menu' : 'Open navigation menu'}
          >
            {mobileMenuOpen ? <XIcon size={22} /> : <MenuIcon size={22} />}
          </button>
        </div>

        {/* Mobile Navigation Drawer */}
        {mobileMenuOpen && (
          <div className="mobile-nav-drawer" role="dialog" aria-modal="true" aria-label="Mobile Navigation">
            <nav className="mobile-nav-links">
              <Link to="/" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                Home
              </Link>
              <Link to="/cars" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                Browse Fleet
              </Link>
              <Link to="/drivers" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                Chauffeurs
              </Link>

              {isAuthenticated && user?.role === 'CUSTOMER' && (
                <>
                  <Link to="/customer/dashboard" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Dashboard
                  </Link>
                  <Link to="/bookings" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    My Bookings
                  </Link>
                  <Link to="/customer/verification" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Driving KYC
                  </Link>
                  <Link to="/customer/profile" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Profile
                  </Link>
                  <Link to="/customer/support" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Support
                  </Link>
                  <Link to="/notifications" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Notifications
                  </Link>
                </>
              )}

              {isAuthenticated && (user?.role === 'OWNER' || user?.role === 'CAR_OWNER') && (
                <>
                  <Link to="/owner/dashboard" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Dashboard
                  </Link>
                  <Link to="/owner/cars" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Fleet Management
                  </Link>
                  <Link to="/owner/earnings" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Earnings
                  </Link>
                  <Link to="/notifications" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Notifications
                  </Link>
                </>
              )}

              {isAuthenticated && user?.role === 'DRIVER' && (
                <>
                  <Link to="/driver/dashboard" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Driver Console
                  </Link>
                  <Link to="/driver/profile" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Chauffeur Profile
                  </Link>
                  <Link to="/driver/earnings" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Earnings
                  </Link>
                  <Link to="/notifications" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Notifications
                  </Link>
                </>
              )}

              {isAuthenticated && user?.role === 'ADMIN' && (
                <>
                  <Link to="/admin/dashboard" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Admin Console
                  </Link>
                  <Link to="/admin/owners" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Owner Verifications
                  </Link>
                  <Link to="/admin/drivers" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Driver Verifications
                  </Link>
                  <Link to="/admin/cars" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Car Approvals
                  </Link>
                  <Link to="/admin/customers" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Customers & KYC
                  </Link>
                  <Link to="/admin/bookings" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Bookings & Dispatch
                  </Link>
                  <Link to="/admin/settlements" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    GL Settlements
                  </Link>
                  <Link to="/admin/payouts" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Disbursements
                  </Link>
                  <Link to="/admin/operations" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Ops, Payments & Alerts
                  </Link>
                  <Link to="/admin/support" className="mobile-nav-link" onClick={() => setMobileMenuOpen(false)}>
                    Support Triage
                  </Link>
                </>
              )}
            </nav>

            <div className="mobile-nav-footer">
              {isAuthenticated && user ? (
                <div className="mobile-user-actions">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.75rem' }}>
                    <span style={{ fontWeight: 600, fontSize: '0.9rem', color: 'var(--text-main)' }}>
                      {user.first_name} ({user.role})
                    </span>
                    {availableRoles.length > 1 && (
                      <select
                        value={user.role}
                        onChange={handleRoleSwitch}
                        className="role-switcher-select"
                        style={{ padding: '0.35rem 0.6rem', fontSize: '0.8rem' }}
                      >
                        {availableRoles.map((r) => (
                          <option key={r} value={r}>
                            Switch: {r}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                  <Button variant="outline" size="sm" onClick={handleLogout} style={{ width: '100%' }}>
                    Sign Out
                  </Button>
                </div>
              ) : (
                <div style={{ display: 'flex', gap: '0.5rem', width: '100%' }}>
                  <Link
                    to="/login"
                    className="btn btn-outline btn-sm"
                    style={{ flex: 1, textAlign: 'center' }}
                    onClick={() => setMobileMenuOpen(false)}
                  >
                    Sign In
                  </Link>
                  <Link
                    to="/register"
                    className="btn btn-primary btn-sm"
                    style={{ flex: 1, textAlign: 'center' }}
                    onClick={() => setMobileMenuOpen(false)}
                  >
                    Register
                  </Link>
                </div>
              )}
            </div>
          </div>
        )}
      </header>

      <main className="main-content">
        <Outlet />
      </main>

      <footer className="footer">
        <div className="footer-container">
          <div className="footer-brand">
            <div className="brand-title">
              <div className="brand-badge" aria-hidden="true">
                <CarIcon size={18} color="#ffffff" />
              </div>
              <span>Go<span className="brand-highlight">Cars</span> Mobility</span>
            </div>
            <p className="footer-description">
              India's premier self-drive and verified chauffeur platform. Transparent quotes, verified fleet, zero hidden fees, and immutable double-entry security.
            </p>
            <div className="footer-trust-badge">
              <ShieldCheckIcon size={16} color="var(--primary)" />
              <span>Double-Entry Financial Ledger Protection</span>
            </div>
          </div>

          <div className="footer-links">
            <div className="footer-col">
              <h4>Mobility Products</h4>
              <Link to="/cars">Self-Drive Fleet</Link>
              <Link to="/cars">Car + Chauffeur</Link>
              <Link to="/drivers">Executive Chauffeurs</Link>
            </div>
            <div className="footer-col">
              <h4>Partner Network</h4>
              <Link to="/register">Register as Car Owner</Link>
              <Link to="/register">Onboard as Chauffeur</Link>
              <Link to="/cars">Operational Coverage</Link>
            </div>
            <div className="footer-col">
              <h4>Account & Support</h4>
              {isAuthenticated ? (
                <>
                  <Link to="/bookings">My Bookings</Link>
                  <Link to="/customer/support">Support Center</Link>
                  <button onClick={handleLogout} className="footer-link-btn">
                    Sign Out
                  </button>
                </>
              ) : (
                <>
                  <Link to="/login">Sign In</Link>
                  <Link to="/register">Create Account</Link>
                </>
              )}
            </div>
          </div>
        </div>

        <div className="footer-bottom">
          <p>© {new Date().getFullYear()} GoCars Technologies Pvt. Ltd. All rights reserved.</p>
        </div>
      </footer>
    </div>
  );
};

export default MainLayout;
