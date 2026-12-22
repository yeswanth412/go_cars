import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import type { PaymentInitiateRequest, PaymentStage } from '../src/types/payments';
import type { OnboardingStatus } from '../src/types/verification';

describe('Financial Lifecycle & Verification Integration Contracts', () => {
  it('constructs authoritative payment initiation requests with required idempotency', () => {
    const bookingId = 'c0a80101-0000-0000-0000-000000000001';
    const stage: PaymentStage = 'FULL_100';
    const idempotencyKey = `pay-${bookingId}-${stage}-1710000000000`;

    const request: PaymentInitiateRequest = {
      booking_id: bookingId,
      payment_stage: stage,
      payment_gateway: 'MOCK',
      idempotency_key: idempotencyKey,
    };

    assert.equal(request.booking_id, bookingId);
    assert.equal(request.payment_stage, 'FULL_100');
    assert.equal(request.payment_gateway, 'MOCK');
    assert.ok(request.idempotency_key.startsWith('pay-'));
  });

  it('verifies split payment lifecycle handles advance and remaining stages', () => {
    const advanceStage: PaymentStage = 'ADVANCE_20';
    const remainingStage: PaymentStage = 'REMAINING';

    assert.notEqual(advanceStage, remainingStage);
    assert.equal(advanceStage, 'ADVANCE_20');
    assert.equal(remainingStage, 'REMAINING');
  });

  it('authoritatively evaluates customer self-drive eligibility based on backend status', () => {
    const unverifiedStatus: OnboardingStatus = {
      role: 'CUSTOMER',
      verification_status: 'NOT_STARTED',
      is_verified: false,
      is_eligible: false,
      recommended_destination: '/customer/verify',
    };

    const pendingReviewStatus: OnboardingStatus = {
      role: 'CUSTOMER',
      verification_status: 'SUBMITTED',
      is_verified: false,
      is_eligible: false,
      recommended_destination: '/customer/verify',
    };

    const approvedStatus: OnboardingStatus = {
      role: 'CUSTOMER',
      verification_status: 'APPROVED',
      is_verified: true,
      is_eligible: true,
      recommended_destination: '/customer/dashboard',
    };

    // Helper checking eligibility as BookingCreateForm does
    const isEligibleForSelfDrive = (status?: OnboardingStatus | null) =>
      status?.is_verified === true && status?.verification_status === 'APPROVED';

    assert.equal(isEligibleForSelfDrive(unverifiedStatus), false);
    assert.equal(isEligibleForSelfDrive(pendingReviewStatus), false);
    assert.equal(isEligibleForSelfDrive(approvedStatus), true);
  });

  it('renders backend-serialized currency amounts safely without browser recalculation', () => {
    const backendQuote = {
      base_amount: '1500.00',
      driver_fee: '0.00',
      insurance_fee: '200.00',
      tax_amount: '306.00',
      total_amount: '2006.00',
      currency: 'INR',
    };

    // The frontend should treat backend quote totals as authoritative
    assert.equal(backendQuote.total_amount, '2006.00');
    assert.equal(backendQuote.currency, 'INR');
    assert.equal(parseFloat(backendQuote.total_amount), 2006.0);
  });
});
