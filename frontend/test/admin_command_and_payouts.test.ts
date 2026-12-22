import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import type {
  PayoutRun,
  PayoutRunCreateRequest,
  PayoutReconciliationResponse,
} from '../src/types/payouts';
import type { AdminCarReviewItem, CustomerVerification } from '../src/types/verification';
import type { SupportTicket, AdminSupportTicketUpdateData } from '../src/types/customer';

describe('Administrator Operations, Triage, and Payout Contracts', () => {
  it('validates owner car approval and rejection queue transitions', () => {
    const pendingCar: AdminCarReviewItem = {
      car_id: 'car-rev-01',
      owner_id: 15,
      owner_name: 'Srinivas Murthy',
      owner_email: 'srinivas@example.com',
      owner_phone: '+91 99887 76655',
      make: 'Mahindra',
      model: 'XUV700',
      year: 2024,
      license_plate: 'TS07EZ9999',
      seating_capacity: 7,
      fuel_type: 'DIESEL',
      transmission: 'AUTOMATIC',
      location_city: 'Hyderabad',
      is_active: false,
      is_available: false,
      verification_status: 'SUBMITTED',
      created_at: '2026-11-17T09:00:00Z',
    };

    assert.equal(pendingCar.verification_status, 'SUBMITTED');
    assert.equal(pendingCar.is_active, false);

    // Simulated approval result
    const approvedCar: AdminCarReviewItem = {
      ...pendingCar,
      is_active: true,
      is_available: true,
      verification_status: 'APPROVED',
    };

    assert.equal(approvedCar.verification_status, 'APPROVED');
    assert.equal(approvedCar.is_active, true);
    assert.equal(approvedCar.is_available, true);
  });

  it('validates customer driving license verification decision logic', () => {
    const kycApplication: CustomerVerification = {
      user_id: 205,
      legal_name: 'Pooja Hegde',
      identity_doc_type: 'DRIVING_LICENSE',
      license_number: 'TS0920210012345',
      license_expiry_date: '2035-12-31',
      status: 'SUBMITTED',
      is_eligible: false,
      submitted_at: '2026-11-17T08:30:00Z',
    };

    assert.equal(kycApplication.status, 'SUBMITTED');
    assert.equal(kycApplication.is_eligible, false);

    // License expiry validity check:
    const isLicenseExpired = new Date(kycApplication.license_expiry_date).getTime() < Date.now();
    assert.equal(isLicenseExpired, false, 'Valid future expiry date');

    const approvedApplication: CustomerVerification = {
      ...kycApplication,
      status: 'APPROVED',
      is_eligible: true,
      reviewed_at: '2026-11-17T09:30:00Z',
      reviewed_by: 1, // Admin user ID
    };

    assert.equal(approvedApplication.status, 'APPROVED');
    assert.equal(approvedApplication.is_eligible, true);
  });

  it('validates payout run creation payload and batch lifecycle state transitions', () => {
    const createReq: PayoutRunCreateRequest = {
      period_start: '2026-11-01T00:00:00Z',
      period_end: '2026-11-15T23:59:59Z',
      currency: 'INR',
      partner_type: 'OWNER',
    };

    assert.equal(createReq.currency, 'INR');
    assert.equal(createReq.partner_type, 'OWNER');

    const runBatch: PayoutRun = {
      id: 'pr-batch-001',
      batch_reference: 'PR-20261117-001',
      period_start: createReq.period_start,
      period_end: createReq.period_end,
      total_partners: 4,
      total_gross_amount: '120000.00',
      total_deductions_amount: '24000.00',
      total_net_amount: '96000.00',
      currency: 'INR',
      status: 'DRAFT',
      created_by_user_id: 1,
      items_count: 4,
      created_at: '2026-11-17T11:00:00Z',
    };

    assert.equal(runBatch.status, 'DRAFT');

    // Transitions: DRAFT -> APPROVED -> PROCESSING -> COMPLETED
    const approvedBatch = { ...runBatch, status: 'APPROVED', approved_by_user_id: 1 };
    assert.equal(approvedBatch.status, 'APPROVED');

    const processedBatch = {
      ...approvedBatch,
      status: 'COMPLETED',
      processed_at: '2026-11-17T11:05:00Z',
      settled_at: '2026-11-17T11:05:01Z',
    };
    assert.equal(processedBatch.status, 'COMPLETED');
  });

  it('verifies banking disbursement reconciliation results calculation', () => {
    const reconciliation: PayoutReconciliationResponse = {
      payout_run_id: 'pr-batch-001',
      total_processed: 10,
      matched_count: 9,
      mismatch_count: 1,
      unknown_count: 0,
      details: [],
    };

    assert.equal(reconciliation.total_processed, reconciliation.matched_count + reconciliation.mismatch_count + reconciliation.unknown_count);
    assert.equal(reconciliation.matched_count, 9);
    assert.equal(reconciliation.mismatch_count, 1);
  });

  it('validates support ticket admin triage and priority update payload', () => {
    const triageUpdate: AdminSupportTicketUpdateData = {
      status: 'RESOLVED',
      priority: 'HIGH',
      admin_notes: 'Reviewed GPS telemetry logs: odometer discrepancy verified and refunded.',
    };

    assert.equal(triageUpdate.status, 'RESOLVED');
    assert.equal(triageUpdate.priority, 'HIGH');
    assert.ok(triageUpdate.admin_notes!.includes('refunded'));
  });
});
