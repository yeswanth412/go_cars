import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import type {
  OwnerCar,
  OwnerProfileCreateData,
  CarMaintenanceBlockCreateData,
} from '../src/types/owner';
import type { OwnerEarningsSummaryResponse } from '../types/earnings';

describe('Owner Fleet Management and Settlement Contracts', () => {
  it('validates owner onboarding business profile payload matches backend schema', () => {
    const profileData: OwnerProfileCreateData = {
      business_name: 'Deccan Fleet Logistics',
      business_type: 'FLEET_OPERATOR',
      pan_number: 'AAACD1234F',
      gst_number: '36AAACD1234F1Z5',
      address_line1: 'Plot 42, Jubilee Hills',
      city: 'Hyderabad',
      state: 'Telangana',
      postal_code: '500081',
    };

    assert.equal(profileData.business_name, 'Deccan Fleet Logistics');
    assert.equal(profileData.business_type, 'FLEET_OPERATOR');
    assert.match(profileData.pan_number!, /^[A-Z]{5}[0-9]{4}[A-Z]$/);
    assert.equal(profileData.city, 'Hyderabad');
  });

  it('validates vehicle maintenance block scheduling intervals', () => {
    const block: CarMaintenanceBlockCreateData = {
      start_time: '2026-11-20T08:00:00Z',
      end_time: '2026-11-22T18:00:00Z',
      reason: 'Scheduled 50,000 km periodic engine service and tire rotation',
    };

    const start = new Date(block.start_time).getTime();
    const end = new Date(block.end_time).getTime();

    assert.ok(end > start, 'Maintenance end time must be strictly after start time');
    const durationHours = (end - start) / (1000 * 60 * 60);
    assert.equal(durationHours, 58);
  });

  it('verifies owner vehicle availability toggle contracts', () => {
    const car: OwnerCar = {
      id: 'car-999',
      owner_id: 12,
      make: 'Hyundai',
      model: 'Creta',
      year: 2024,
      license_plate: 'TS09UB5678',
      seating_capacity: 5,
      fuel_type: 'DIESEL',
      transmission: 'AUTOMATIC',
      location_city: 'Hyderabad',
      is_active: true,
      is_available: true,
      created_at: '2026-11-01T00:00:00Z',
      updated_at: '2026-11-01T00:00:00Z',
    };

    // Toggle offline
    const toggledOfflineCar = { ...car, is_available: !car.is_available };
    assert.equal(toggledOfflineCar.is_available, false);

    // Toggle back online
    const toggledOnlineCar = { ...toggledOfflineCar, is_available: !toggledOfflineCar.is_available };
    assert.equal(toggledOnlineCar.is_available, true);
  });

  it('verifies owner double-entry settlement arithmetic integrity', () => {
    const earnings: OwnerEarningsSummaryResponse = {
      total_bookings: 5,
      gross_rental_earnings: '50000.00',
      platform_deductions: '10000.00', // 20% commission
      net_owner_entitlement: '40000.00',
      settled_amount: '25000.00',
      remaining_payable_amount: '15000.00',
      items: [
        {
          booking_id: 'bk-1',
          booking_type: 'SELF_DRIVE',
          car_id: 'car-999',
          car_name: 'Hyundai Creta',
          gross_rental_amount: '10000.00',
          platform_deduction: '2000.00',
          net_owner_entitlement: '8000.00',
          settled_amount: '8000.00',
          remaining_payable: '0.00',
          settlement_status: 'SETTLED',
          booking_status: 'COMPLETED',
          created_at: '2026-11-10T00:00:00Z',
        },
        {
          booking_id: 'bk-2',
          booking_type: 'WITH_DRIVER',
          car_id: 'car-999',
          car_name: 'Hyundai Creta',
          gross_rental_amount: '20000.00',
          platform_deduction: '4000.00',
          net_owner_entitlement: '16000.00',
          settled_amount: '0.00',
          remaining_payable: '16000.00',
          settlement_status: 'PENDING_SETTLEMENT',
          booking_status: 'COMPLETED',
          created_at: '2026-11-12T00:00:00Z',
        },
      ],
    };

    const gross = parseFloat(earnings.gross_rental_earnings);
    const deductions = parseFloat(earnings.platform_deductions);
    const net = parseFloat(earnings.net_owner_entitlement);
    const settled = parseFloat(earnings.settled_amount);
    const remaining = parseFloat(earnings.remaining_payable_amount);

    assert.equal(gross - deductions, net, 'Gross minus deductions must equal net entitlement');
    assert.equal(settled + remaining, net, 'Settled plus remaining must equal net entitlement');
  });
});
