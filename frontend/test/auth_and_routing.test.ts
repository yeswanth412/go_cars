import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

// Helper for simulating destination calculation as used in LoginPage / AuthContext
function getRecommendedDestination(role: string, onboardingDest?: string | null): string {
  if (onboardingDest) return onboardingDest;
  const normalizedRole = role === 'CAR_OWNER' ? 'OWNER' : role;
  switch (normalizedRole) {
    case 'ADMIN':
      return '/admin/drivers';
    case 'OWNER':
      return '/owner/cars';
    case 'DRIVER':
      return '/driver/profile';
    default:
      return '/cars';
  }
}

// Helper simulating ProtectedRoute authorization logic
function isRouteAllowed(userRole: string | null, allowedRoles?: string[]): boolean {
  if (!userRole) return false;
  if (userRole === 'ADMIN') return true;
  if (!allowedRoles || allowedRoles.length === 0) return true;

  const effectiveRole = userRole === 'CAR_OWNER' ? 'OWNER' : userRole;
  const effectiveAllowed = allowedRoles.map((r) => (r === 'CAR_OWNER' ? 'OWNER' : r));
  return effectiveAllowed.includes(effectiveRole);
}

// Helper simulating role switching authorization
function canSwitchRole(currentRole: string, allowedRoles: string[], targetRole: string): boolean {
  if (currentRole === 'ADMIN') return true;
  return allowedRoles.includes(targetRole);
}

describe('Authentication and Role-Based Routing', () => {
  it('routes users to correct destination based on active role', () => {
    assert.strictEqual(getRecommendedDestination('ADMIN'), '/admin/drivers');
    assert.strictEqual(getRecommendedDestination('OWNER'), '/owner/cars');
    assert.strictEqual(getRecommendedDestination('CAR_OWNER'), '/owner/cars');
    assert.strictEqual(getRecommendedDestination('DRIVER'), '/driver/profile');
    assert.strictEqual(getRecommendedDestination('CUSTOMER'), '/cars');
  });

  it('respects authoritative onboarding recommended destination when present', () => {
    assert.strictEqual(
      getRecommendedDestination('CUSTOMER', '/customer/verification'),
      '/customer/verification'
    );
    assert.strictEqual(
      getRecommendedDestination('DRIVER', '/driver/profile'),
      '/driver/profile'
    );
  });

  it('allows access to protected routes only for authorized roles', () => {
    // Customer accessing customer route
    assert.strictEqual(isRouteAllowed('CUSTOMER', ['CUSTOMER']), true);

    // Customer accessing owner fleet -> blocked
    assert.strictEqual(isRouteAllowed('CUSTOMER', ['OWNER']), false);

    // Legacy CAR_OWNER accessing OWNER fleet -> normalized and permitted
    assert.strictEqual(isRouteAllowed('CAR_OWNER', ['OWNER']), true);

    // Admin has global bypass across all protected routes
    assert.strictEqual(isRouteAllowed('ADMIN', ['OWNER']), true);
    assert.strictEqual(isRouteAllowed('ADMIN', ['DRIVER']), true);
    assert.strictEqual(isRouteAllowed('ADMIN', ['CUSTOMER']), true);

    // Unauthenticated / null user is always blocked
    assert.strictEqual(isRouteAllowed(null, ['CUSTOMER']), false);
  });

  it('authorizes role switching only when target role is within allowed roles', () => {
    // Plain customer cannot switch to DRIVER or ADMIN
    assert.strictEqual(canSwitchRole('CUSTOMER', ['CUSTOMER'], 'DRIVER'), false);
    assert.strictEqual(canSwitchRole('CUSTOMER', ['CUSTOMER'], 'ADMIN'), false);

    // Verified driver can switch between CUSTOMER and DRIVER
    assert.strictEqual(canSwitchRole('DRIVER', ['CUSTOMER', 'DRIVER'], 'CUSTOMER'), true);
    assert.strictEqual(canSwitchRole('CUSTOMER', ['CUSTOMER', 'DRIVER'], 'DRIVER'), true);

    // Owner can switch between CUSTOMER and OWNER
    assert.strictEqual(canSwitchRole('OWNER', ['CUSTOMER', 'OWNER'], 'CUSTOMER'), true);

    // Admin can switch to any role
    assert.strictEqual(canSwitchRole('ADMIN', ['ADMIN'], 'OWNER'), true);
    assert.strictEqual(canSwitchRole('ADMIN', ['ADMIN'], 'DRIVER'), true);
    assert.strictEqual(canSwitchRole('ADMIN', ['ADMIN'], 'CUSTOMER'), true);
  });
});
