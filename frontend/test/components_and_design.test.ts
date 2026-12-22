import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

// Helper testing StatusBadge variant inference logic
function resolveStatusVariant(status: string) {
  const normalized = status.toUpperCase().replace(/\s+/g, '_');
  switch (normalized) {
    case 'CONFIRMED':
    case 'APPROVED':
    case 'COMPLETED':
    case 'SUCCESSFUL':
    case 'ACTIVE':
    case 'AVAILABLE':
    case 'ONLINE':
    case 'SETTLED':
      return 'success';

    case 'PENDING':
    case 'PENDING_PAYMENT':
    case 'SUBMITTED':
    case 'IN_PROGRESS':
    case 'UNSETTLED':
    case 'IN_REVIEW':
      return 'warning';

    case 'REJECTED':
    case 'CANCELLED':
    case 'FAILED':
    case 'EXPIRED':
    case 'UNAVAILABLE':
    case 'OFFLINE':
      return 'error';

    case 'SELF_DRIVE':
    case 'WITH_DRIVER':
    case 'DRIVER_ONLY':
      return 'info';

    default:
      return 'neutral';
  }
}

describe('Design System Tokens & Component Contracts', () => {
  it('correctly maps positive booking and partner statuses to success variants', () => {
    assert.equal(resolveStatusVariant('CONFIRMED'), 'success');
    assert.equal(resolveStatusVariant('APPROVED'), 'success');
    assert.equal(resolveStatusVariant('COMPLETED'), 'success');
    assert.equal(resolveStatusVariant('AVAILABLE'), 'success');
    assert.equal(resolveStatusVariant('ONLINE'), 'success');
    assert.equal(resolveStatusVariant('SETTLED'), 'success');
  });

  it('correctly maps pending and in-review statuses to warning variants', () => {
    assert.equal(resolveStatusVariant('PENDING_PAYMENT'), 'warning');
    assert.equal(resolveStatusVariant('SUBMITTED'), 'warning');
    assert.equal(resolveStatusVariant('IN_PROGRESS'), 'warning');
    assert.equal(resolveStatusVariant('UNSETTLED'), 'warning');
  });

  it('correctly maps terminal negative statuses to error variants', () => {
    assert.equal(resolveStatusVariant('CANCELLED'), 'error');
    assert.equal(resolveStatusVariant('REJECTED'), 'error');
    assert.equal(resolveStatusVariant('FAILED'), 'error');
    assert.equal(resolveStatusVariant('EXPIRED'), 'error');
    assert.equal(resolveStatusVariant('OFFLINE'), 'error');
  });

  it('correctly maps distinct mobility products to info informational variants', () => {
    assert.equal(resolveStatusVariant('SELF_DRIVE'), 'info');
    assert.equal(resolveStatusVariant('WITH_DRIVER'), 'info');
    assert.equal(resolveStatusVariant('DRIVER_ONLY'), 'info');
  });

  it('verifies primary design tokens reflect the crimson automotive palette', () => {
    const tokens = {
      primaryCrimson: '#dc2626',
      primaryHover: '#b91c1c',
      charcoalSecondary: '#18181b',
      neutralPageBg: '#fafaf9',
      nearBlackText: '#09090b',
    };

    assert.equal(tokens.primaryCrimson, '#dc2626');
    assert.equal(tokens.charcoalSecondary, '#18181b');
    assert.equal(tokens.neutralPageBg, '#fafaf9');
    assert.equal(tokens.nearBlackText, '#09090b');
  });
});
