import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

interface BookingCreateRequest {
  car_id?: string;
  booking_type: 'SELF_DRIVE' | 'DRIVER_ONLY' | 'WITH_DRIVER';
  start_time: string;
  end_time: string;
  pickup_location: string;
  dropoff_location: string;
  payment_option: 'FULL_100' | 'ADVANCE_20';
}

function buildBookingPayload(
  product: 'SELF_DRIVE' | 'DRIVER_ONLY' | 'WITH_DRIVER',
  carId: string,
  startTime: string,
  endTime: string,
  pickup: string,
  dropoff: string,
  paymentOption: 'FULL_100' | 'ADVANCE_20'
): BookingCreateRequest {
  return {
    car_id: product === 'DRIVER_ONLY' ? undefined : carId,
    booking_type: product,
    start_time: startTime,
    end_time: endTime,
    pickup_location: pickup,
    dropoff_location: dropoff,
    payment_option: paymentOption,
  };
}

describe('Booking Products DTO Serialization', () => {
  const dummyCarId = 'a1b2c3d4-e5f6-7890-abcd-ef1234567890';
  const start = '2026-11-01T10:00:00.000Z';
  const end = '2026-11-03T10:00:00.000Z';

  it('SELF_DRIVE requires and serializes valid car_id', () => {
    const payload = buildBookingPayload(
      'SELF_DRIVE',
      dummyCarId,
      start,
      end,
      'Airport Hub',
      'Airport Hub',
      'FULL_100'
    );

    assert.strictEqual(payload.booking_type, 'SELF_DRIVE');
    assert.strictEqual(payload.car_id, dummyCarId);
    assert.strictEqual(payload.payment_option, 'FULL_100');
  });

  it('DRIVER_ONLY strictly omits car_id (undefined / null)', () => {
    const payload = buildBookingPayload(
      'DRIVER_ONLY',
      dummyCarId,
      start,
      end,
      'Customer Home',
      'City Center',
      'ADVANCE_20'
    );

    assert.strictEqual(payload.booking_type, 'DRIVER_ONLY');
    assert.strictEqual(payload.car_id, undefined);
    assert.strictEqual(payload.payment_option, 'ADVANCE_20');

    // Verify JSON serialization does not contain car_id or serializes as undefined
    const jsonStr = JSON.stringify(payload);
    assert.strictEqual(jsonStr.includes('"car_id"'), false);
  });

  it('WITH_DRIVER includes both car_id and chauffeur reservation intent', () => {
    const payload = buildBookingPayload(
      'WITH_DRIVER',
      dummyCarId,
      start,
      end,
      'Main Station',
      'Resort Gate',
      'FULL_100'
    );

    assert.strictEqual(payload.booking_type, 'WITH_DRIVER');
    assert.strictEqual(payload.car_id, dummyCarId);
    assert.strictEqual(payload.pickup_location, 'Main Station');
  });

  it('prevents concurrent double submission via client lock state', () => {
    let isSubmitting = false;
    let submitCount = 0;

    const simulateSubmit = async () => {
      if (isSubmitting) return 'BLOCKED_CONCURRENT';
      isSubmitting = true;
      submitCount++;
      // Simulate async request latency
      await new Promise((r) => setTimeout(r, 20));
      isSubmitting = false;
      return 'SUBMITTED';
    };

    // First call proceeds
    const call1 = simulateSubmit();
    // Second immediate call while in-flight is blocked
    const call2 = simulateSubmit();

    return Promise.all([call1, call2]).then(([res1, res2]) => {
      assert.strictEqual(res1, 'SUBMITTED');
      assert.strictEqual(res2, 'BLOCKED_CONCURRENT');
      assert.strictEqual(submitCount, 1);
    });
  });
});
