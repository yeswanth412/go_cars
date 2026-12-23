import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import {
  PURPOSE_OPTIONS,
  buildPurposeDestination,
  createDefaultBookingIntent,
  getMinDateTimeLocal,
  getPurposeMeta,
  isLocalDateTimeInPast,
  isValidCustomerPurpose,
} from '../src/utils/bookingIntent.ts';

describe('3D Launch -> Purpose Selection -> SMTP Login Routing Contracts', () => {
  it('defines all three customer reasons with exactly three tailored input fields each', () => {
    assert.equal(PURPOSE_OPTIONS.length, 3);
    assert.deepEqual(
      PURPOSE_OPTIONS.map((o) => o.id),
      ['SELF_DRIVE', 'WITH_DRIVER', 'DRIVER_ONLY']
    );
    for (const option of PURPOSE_OPTIONS) {
      assert.equal(option.fieldLabels.length, 3);
      assert.ok(option.label.length > 0);
    }
  });

  it('validates customer purposes and returns accurate metadata', () => {
    assert.equal(isValidCustomerPurpose('SELF_DRIVE'), true);
    assert.equal(isValidCustomerPurpose('WITH_DRIVER'), true);
    assert.equal(isValidCustomerPurpose('DRIVER_ONLY'), true);
    assert.equal(isValidCustomerPurpose('ADMIN'), false);
    assert.equal(getPurposeMeta('WITH_DRIVER').label, 'Car with Driver');
    assert.equal(getPurposeMeta('DRIVER_ONLY').label, 'Only Driver');
  });

  it('routes SELF_DRIVE (Car Rentals) to /cars with bookingType, city, and schedule query params', () => {
    const intent = {
      ...createDefaultBookingIntent('SELF_DRIVE'),
      pickupCity: 'Bengaluru',
      startTime: '2027-01-10T10:00',
      endTime: '2027-01-12T10:00',
    };
    const dest = buildPurposeDestination(intent);
    assert.ok(dest.startsWith('/cars?'));
    const qs = new URLSearchParams(dest.split('?')[1]);
    assert.equal(qs.get('bookingType'), 'SELF_DRIVE');
    assert.equal(qs.get('city'), 'Bengaluru');
    assert.equal(qs.get('startTime'), '2027-01-10T10:00');
    assert.equal(qs.get('endTime'), '2027-01-12T10:00');
  });

  it('routes WITH_DRIVER (Car with Driver) to /cars with bookingType=WITH_DRIVER', () => {
    const intent = {
      ...createDefaultBookingIntent('WITH_DRIVER'),
      pickupCity: 'Mumbai',
      startTime: '2027-01-15T09:00',
      endTime: '2027-01-15T18:00',
    };
    const dest = buildPurposeDestination(intent);
    assert.ok(dest.startsWith('/cars?'));
    const qs = new URLSearchParams(dest.split('?')[1]);
    assert.equal(qs.get('bookingType'), 'WITH_DRIVER');
    assert.equal(qs.get('city'), 'Mumbai');
  });

  it('routes DRIVER_ONLY (Only Driver) to /drivers carrying personal car details and pickup schedule', () => {
    const intent = {
      ...createDefaultBookingIntent('DRIVER_ONLY'),
      pickupCity: 'Hyderabad',
      ownVehicleDetails: 'Honda City Automatic',
      startTime: '2027-01-20T08:30',
    };
    const dest = buildPurposeDestination(intent);
    assert.ok(dest.startsWith('/drivers?'));
    const qs = new URLSearchParams(dest.split('?')[1]);
    assert.equal(qs.get('bookingType'), 'DRIVER_ONLY');
    assert.equal(qs.get('city'), 'Hyderabad');
    assert.equal(qs.get('vehicle'), 'Honda City Automatic');
    assert.equal(qs.get('startTime'), '2027-01-20T08:30');
    assert.equal(qs.get('endTime'), null);
  });

  it('rejects past booking dates/times while allowing current minute and future slots', () => {
    const fixedNow = new Date(2026, 11, 23, 17, 50, 30).getTime();
    assert.equal(getMinDateTimeLocal(fixedNow), '2026-12-23T17:50');
    assert.equal(isLocalDateTimeInPast('2026-12-22T17:50', fixedNow), true);
    assert.equal(isLocalDateTimeInPast('2026-12-23T17:49', fixedNow), true);
    assert.equal(isLocalDateTimeInPast('2026-12-23T17:50', fixedNow), false);
    assert.equal(isLocalDateTimeInPast('2026-12-24T10:00', fixedNow), false);
  });
});
