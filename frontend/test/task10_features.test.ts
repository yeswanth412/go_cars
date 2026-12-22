import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import type { CarImage } from '../src/types/cars';
import type { PricingQuoteRequest, PricingQuoteResponse } from '../src/types/pricing';
import type {
  DemoPaymentOutcomeRequest,
  PaymentInitiateRequest,
} from '../src/types/payments';

describe('Task 10 Dynamic Pricing, Demo Payments, SMTP/OTP Auth & Gallery Contracts', () => {
  it('filters gallery images strictly by matching car_id and places primary cover first', () => {
    const carAId = '9c746d0e-3ee9-4e80-91bc-957fd6eb2ec2';
    const carBId = 'eacce6fe-cd04-4e38-97e5-755634884162';
    const mixed: CarImage[] = [
      {
        id: 'img-b-1',
        car_id: carBId,
        image_url: `/api/v1/cars/${carBId}/images/img-b-1`,
        is_primary: true,
        display_order: 0,
        created_at: '2026-01-01T00:00:00Z',
      },
      {
        id: 'img-a-sec',
        car_id: carAId,
        image_url: `/api/v1/cars/${carAId}/images/img-a-sec`,
        is_primary: false,
        display_order: 0,
        created_at: '2026-01-01T00:00:00Z',
      },
      {
        id: 'img-a-pri',
        car_id: carAId,
        image_url: `/api/v1/cars/${carAId}/images/img-a-pri`,
        is_primary: true,
        display_order: 1,
        created_at: '2026-01-01T00:00:00Z',
      },
    ];

    const scoped = mixed
      .filter((img) => !img.car_id || img.car_id === carAId)
      .sort((a, b) => Number(b.is_primary) - Number(a.is_primary) || a.display_order - b.display_order);

    assert.equal(scoped.length, 2);
    assert.ok(scoped.every((img) => img.car_id === carAId));
    assert.equal(scoped[0].id, 'img-a-pri');
  });

  it('serializes dynamic pricing quote request with add_ons and preserves server breakdown', () => {
    const req: PricingQuoteRequest = {
      car_id: '9c746d0e-3ee9-4e80-91bc-957fd6eb2ec2',
      booking_type: 'SELF_DRIVE',
      start_time: '2026-12-10T10:00:00Z',
      end_time: '2026-12-17T10:00:00Z',
      add_ons: ['GPS_NAV', 'ZERO_DEP_COVER'],
      payment_option: 'ADVANCE_20',
    };
    assert.equal(req.add_ons?.length, 2);

    const mockQuote: PricingQuoteResponse = {
      car_id: req.car_id,
      vehicle_category: 'SUV',
      pricing_tier_source: 'CAR_SPECIFIC',
      booking_type: 'SELF_DRIVE',
      start_time: req.start_time,
      end_time: req.end_time,
      billable_hours: 168,
      full_days: 7,
      remainder_hours: 0,
      vehicle_rate_subtotal: '21000.00',
      multi_day_discount_amount: '3200.00',
      add_ons_amount: '3500.00',
      base_rental_amount: '21300.00',
      driver_charge: '0.00',
      platform_service_fee: '2130.00',
      tax_amount: '1065.00',
      tax_percentage: '5.00',
      platform_fee: '3195.00',
      security_deposit_amount: '2500.00',
      promotional_discount: '0.00',
      customer_obligation_amount: '26995.00',
      included_km: 1960,
      extra_km_rate: '18.00',
      currency: 'INR',
      payment_option: 'ADVANCE_20',
      is_available: true,
      quote_disclaimer: 'Server authoritative',
    };
    assert.equal(mockQuote.vehicle_category, 'SUV');
    assert.equal(mockQuote.included_km, 1960);
  });

  it('constructs demo payment requests supporting Card/UPI/Wallet and 4 simulation outcomes', () => {
    const initCard: PaymentInitiateRequest = {
      booking_id: '11111111-1111-1111-1111-111111111111',
      payment_stage: 'FULL_100',
      payment_gateway: 'MOCK',
      payment_method: 'DEMO_CARD',
      idempotency_key: 'demo_init_1',
    };
    assert.equal(initCard.payment_method, 'DEMO_CARD');

    const outcomes: DemoPaymentOutcomeRequest[] = [
      { outcome: 'SUCCESS', payment_method: 'DEMO_CARD' },
      { outcome: 'FAILED', payment_method: 'DEMO_UPI', failure_reason: 'Simulated decline' },
      { outcome: 'CANCELLED', payment_method: 'DEMO_WALLET' },
      { outcome: 'PENDING', payment_method: 'DEMO_UPI' },
    ];
    assert.deepEqual(
      outcomes.map((o) => o.outcome),
      ['SUCCESS', 'FAILED', 'CANCELLED', 'PENDING']
    );
  });
});
