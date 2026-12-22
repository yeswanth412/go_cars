import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import type {
  CustomerProfile,
  CustomerProfileUpdateData,
  CustomerDriverItem,
  SupportTicket,
  SupportTicketCreateData,
  TripTelemetryPing,
} from '../src/types/customer';

describe('Customer Journey and Complete Experience Contracts', () => {
  it('serializes customer profile and emergency contact updates correctly', () => {
    const updateData: CustomerProfileUpdateData = {
      first_name: 'Aditi',
      last_name: 'Verma',
      phone: '+91 98765 43210',
      emergency_contact_name: 'Rajesh Verma (Spouse)',
      emergency_contact_phone: '+91 91234 56789',
    };

    assert.equal(updateData.first_name, 'Aditi');
    assert.equal(updateData.emergency_contact_name, 'Rajesh Verma (Spouse)');
    assert.equal(updateData.emergency_contact_phone, '+91 91234 56789');
  });

  it('filters available executive chauffeurs by minimum experience and availability', () => {
    const drivers: CustomerDriverItem[] = [
      {
        id: 'drv-1',
        user_id: 101,
        first_name: 'Ramesh',
        last_name: 'Kumar',
        experience_years: 7,
        rating: 4.9,
        is_available: true,
      },
      {
        id: 'drv-2',
        user_id: 102,
        first_name: 'Suresh',
        last_name: 'Reddy',
        experience_years: 3,
        rating: 4.6,
        is_available: false,
      },
      {
        id: 'drv-3',
        user_id: 103,
        first_name: 'Vikram',
        last_name: 'Singh',
        experience_years: 9,
        rating: 5.0,
        is_available: true,
      },
    ];

    const min5YearsAvailable = drivers.filter(
      (d) => d.is_available && d.experience_years >= 5
    );

    assert.equal(min5YearsAvailable.length, 2);
    assert.equal(min5YearsAvailable[0].first_name, 'Ramesh');
    assert.equal(min5YearsAvailable[1].first_name, 'Vikram');
  });

  it('validates support ticket payload construction with optional booking linkage', () => {
    const ticketWithBooking: SupportTicketCreateData = {
      booking_id: 'bk-550e8400-e29b-41d4-a716-446655440000',
      subject: 'Odometer mismatch on vehicle return',
      category: 'VEHICLE_CONDITION',
      priority: 'HIGH',
      description: 'Trip return odometer was logged 20 km higher than dashboard reading.',
    };

    assert.ok(ticketWithBooking.booking_id);
    assert.equal(ticketWithBooking.category, 'VEHICLE_CONDITION');
    assert.equal(ticketWithBooking.priority, 'HIGH');

    const generalTicket: SupportTicketCreateData = {
      subject: 'Inquiry regarding outstation state permits',
      category: 'GENERAL',
      priority: 'NORMAL',
      description: 'Do self-drive rentals include all-India tourist permits?',
    };

    assert.equal(generalTicket.booking_id, undefined);
    assert.equal(generalTicket.category, 'GENERAL');
  });

  it('validates ticket conversation message threads and roles', () => {
    const ticket: SupportTicket = {
      id: 'tkt-001',
      user_id: 42,
      subject: 'Refund delay',
      category: 'BILLING',
      status: 'IN_PROGRESS',
      priority: 'NORMAL',
      description: 'Security deposit refund not received.',
      created_at: '2026-11-17T10:00:00Z',
      updated_at: '2026-11-17T10:30:00Z',
      messages: [
        {
          id: 'msg-1',
          ticket_id: 'tkt-001',
          sender_user_id: 42,
          sender_name: 'Customer Aditi',
          sender_role: 'CUSTOMER',
          message: 'Can you check status of deposit refund?',
          created_at: '2026-11-17T10:05:00Z',
        },
        {
          id: 'msg-2',
          ticket_id: 'tkt-001',
          sender_user_id: 1,
          sender_name: 'GoCars Staff',
          sender_role: 'ADMIN',
          message: 'The refund has been queued in payout batch PB-20261117-001.',
          created_at: '2026-11-17T10:25:00Z',
        },
      ],
    };

    assert.equal(ticket.messages.length, 2);
    assert.equal(ticket.messages[0].sender_role, 'CUSTOMER');
    assert.equal(ticket.messages[1].sender_role, 'ADMIN');
  });

  it('formats telemetry GPS coordinate pings cleanly for traveler UI', () => {
    const ping: TripTelemetryPing = {
      id: 'ping-1',
      booking_id: 'bk-123',
      current_odometer: '45120.5',
      latitude: '17.385044',
      longitude: '78.486671',
      event_type: 'LOCATION_PING',
      notes: 'Highway toll clearance',
      recorded_at: '2026-11-17T12:00:00Z',
    };

    const latNum = parseFloat(ping.latitude as string);
    const lngNum = parseFloat(ping.longitude as string);
    assert.equal(latNum.toFixed(2), '17.39');
    assert.equal(lngNum.toFixed(2), '78.49');
    assert.equal(ping.event_type, 'LOCATION_PING');
  });
});
