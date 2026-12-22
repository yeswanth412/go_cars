import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import type { DispatchOffer } from '../src/types/dispatch';
import type {
  TripHandoffCreateData,
  TripTelemetryCreateData,
  TripReturnCreateData,
} from '../src/types/trips';
import type { DriverEarningsSummaryResponse } from '../src/types/earnings';

describe('Driver Dispatch and Operational Lifecycle Contracts', () => {
  it('validates dispatch offer acceptance window and expiration check', () => {
    const validOffer: DispatchOffer = {
      id: 'off-101',
      booking_id: 'bk-501',
      driver_id: 88,
      status: 'PENDING',
      expires_at: new Date(Date.now() + 10 * 60 * 1000).toISOString(), // 10 minutes in future
      created_at: new Date().toISOString(),
      booking_type: 'DRIVER_ONLY',
      pickup_location: 'Gachibowli Financial District',
      dropoff_location: 'Rajiv Gandhi International Airport (RGIA)',
      driver_charge: '1500.00',
    };

    const isExpired = new Date(validOffer.expires_at).getTime() < Date.now();
    assert.equal(isExpired, false, 'Offer within 10 minutes must not be expired');
    assert.equal(validOffer.status, 'PENDING');
    assert.equal(validOffer.driver_charge, '1500.00');
  });

  it('validates pre-trip vehicle handoff inspection requirements', () => {
    const handoffData: TripHandoffCreateData = {
      start_odometer: 48520,
      start_fuel_percentage: 95,
      existing_damage: 'Minor stone chip on windshield passenger side',
      inspection_checklist: {
        lights: true,
        brakes: true,
        clean_interior: true,
        spare_tire: true,
        documents: true,
      },
      photos: ['https://storage.gocars.com/handoff/car1_front.jpg'],
      customer_acknowledged: true,
    };

    assert.ok(handoffData.start_odometer >= 0);
    assert.ok(handoffData.start_fuel_percentage >= 0 && handoffData.start_fuel_percentage <= 100);
    assert.equal(handoffData.customer_acknowledged, true);
    assert.equal(handoffData.inspection_checklist?.brakes, true);
  });

  it('validates in-trip telemetry payload serialization and event typing', () => {
    const telemetryData: TripTelemetryCreateData = {
      current_odometer: 48580,
      latitude: 17.4399,
      longitude: 78.3845,
      event_type: 'TRAFFIC_DELAY',
      notes: 'ORR expressway bottleneck near toll plaza',
    };

    assert.equal(telemetryData.event_type, 'TRAFFIC_DELAY');
    assert.ok(telemetryData.latitude! >= -90 && telemetryData.latitude! <= 90);
    assert.ok(telemetryData.longitude! >= -180 && telemetryData.longitude! <= 180);
    assert.ok(telemetryData.current_odometer! > 48520);
  });

  it('validates post-trip return inspection and condition checks', () => {
    const returnData: TripReturnCreateData = {
      end_odometer: 48650, // 130 km driven
      end_fuel_percentage: 85,
      return_condition: 'GOOD',
      new_damage_observations: 'None. Vehicle returned in spotless condition.',
      new_damage_charge: 0,
      customer_acknowledged: true,
    };

    assert.ok(returnData.end_odometer > 48520);
    assert.equal(returnData.return_condition, 'GOOD');
    assert.equal(returnData.new_damage_charge, 0);
  });

  it('verifies driver cash-collection and net entitlement reconciliation', () => {
    const driverEarnings: DriverEarningsSummaryResponse = {
      total_bookings: 3,
      total_driver_charges: '4500.00',
      total_cash_collected: '1000.00', // Cash collected directly from customer
      net_driver_entitlement: '3500.00', // Remaining payable by platform
      settled_amount: '2000.00',
      remaining_payable_amount: '1500.00',
      items: [
        {
          booking_id: 'bk-301',
          booking_type: 'DRIVER_ONLY',
          driver_charge_gross: '1500.00',
          cash_collected_by_driver: '1000.00',
          net_driver_entitlement: '500.00',
          settled_amount: '500.00',
          remaining_payable: '0.00',
          settlement_status: 'SETTLED',
          booking_status: 'COMPLETED',
          created_at: '2026-11-14T00:00:00Z',
        },
        {
          booking_id: 'bk-302',
          booking_type: 'WITH_DRIVER',
          driver_charge_gross: '3000.00',
          cash_collected_by_driver: '0.00',
          net_driver_entitlement: '3000.00',
          settled_amount: '1500.00',
          remaining_payable: '1500.00',
          settlement_status: 'PENDING_SETTLEMENT',
          booking_status: 'COMPLETED',
          created_at: '2026-11-15T00:00:00Z',
        },
      ],
    };

    const gross = parseFloat(driverEarnings.total_driver_charges);
    const cash = parseFloat(driverEarnings.total_cash_collected);
    const net = parseFloat(driverEarnings.net_driver_entitlement);
    const settled = parseFloat(driverEarnings.settled_amount);
    const remaining = parseFloat(driverEarnings.remaining_payable_amount);

    assert.equal(gross - cash, net, 'Gross minus cash collected must equal platform net entitlement');
    assert.equal(settled + remaining, net, 'Settled plus remaining must equal net entitlement');
  });
});
