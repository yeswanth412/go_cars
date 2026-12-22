import type { OnboardingStatus } from './verification';

export interface CustomerProfile {
  id: number;
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  emergency_contact_name?: string | null;
  emergency_contact_phone?: string | null;
  role: string;
  is_active: boolean;
  is_verified: boolean;
  onboarding_status?: OnboardingStatus | null;
}

export interface CustomerProfileUpdateData {
  first_name?: string;
  last_name?: string;
  phone?: string;
  emergency_contact_name?: string;
  emergency_contact_phone?: string;
}

export interface CustomerDriverItem {
  id: string;
  user_id: number;
  first_name: string;
  last_name: string;
  experience_years: number;
  rating: number | string;
  is_available: boolean;
}

export interface CustomerDriverListResponse {
  items: CustomerDriverItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface TripHandoffSummary {
  id: string;
  booking_id: string;
  car_id: string;
  start_odometer: number | string;
  start_fuel_percentage: number | string;
  existing_damage?: string | null;
  inspection_checklist: Record<string, any>;
  customer_acknowledged: boolean;
  created_at: string;
}

export interface TripTelemetryPing {
  id: string;
  booking_id: string;
  current_odometer?: number | string | null;
  latitude?: number | string | null;
  longitude?: number | string | null;
  event_type: string;
  notes?: string | null;
  recorded_at: string;
}

export interface TripReturnSummary {
  id: string;
  booking_id: string;
  car_id: string;
  end_odometer: number | string;
  end_fuel_percentage: number | string;
  return_condition: string;
  new_damage_observations?: string | null;
  claimed_damage_charge?: number | string;
  damage_review_status?: string;
  reviewed_by_user_id?: number | null;
  reviewed_at?: string | null;
  review_notes?: string | null;
  finalized_at?: string | null;
  excess_mileage_charge: number | string;
  late_return_charge: number | string;
  new_damage_charge: number | string;
  total_additional_charges?: number | string;
  created_at: string;
}

export interface CustomerTripDetail {
  booking_id: string;
  status: string;
  booking_type: string;
  start_time: string;
  end_time: string;
  pickup_location: string;
  dropoff_location: string;
  handoff?: TripHandoffSummary | null;
  latest_telemetry?: TripTelemetryPing | null;
  telemetry_history: TripTelemetryPing[];
  trip_return?: TripReturnSummary | null;
}

export interface SupportMessage {
  id: string;
  ticket_id: string;
  sender_user_id: number;
  sender_name: string;
  sender_role: string;
  message: string;
  created_at: string;
}

export interface SupportTicket {
  id: string;
  user_id: number;
  booking_id?: string | null;
  subject: string;
  description: string;
  category: string;
  status: 'OPEN' | 'IN_PROGRESS' | 'RESOLVED' | 'CLOSED' | string;
  priority: 'LOW' | 'NORMAL' | 'HIGH' | 'URGENT' | string;
  admin_notes?: string | null;
  resolved_at?: string | null;
  resolved_by_user_id?: number | null;
  created_at: string;
  updated_at: string;
  messages: SupportMessage[];
}

export interface SupportTicketCreateData {
  booking_id?: string | null;
  subject: string;
  description: string;
  category?: string;
  priority?: string;
}

export interface SupportMessageCreateData {
  message: string;
}

export interface SupportTicketListResponse {
  items: SupportTicket[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminSupportTicketUpdateData {
  status?: string;
  priority?: string;
  admin_notes?: string;
}
