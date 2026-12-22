import type { BookingDetail } from './bookings';

export type TripActionResponse = BookingDetail;

export interface TripHandoffCreateData {
  start_odometer: number;
  start_fuel_percentage: number;
  existing_damage?: string;
  inspection_checklist?: Record<string, boolean>;
  photos?: string[];
  customer_acknowledged?: boolean;
}

export interface TripHandoffResponse {
  id: string;
  booking_id: string;
  car_id: string;
  start_odometer: number | string;
  start_fuel_percentage: number | string;
  existing_damage?: string | null;
  inspection_checklist: Record<string, any>;
  photos: string[];
  customer_acknowledged: boolean;
  responsible_user_id: number;
  created_at: string;
}

export interface TripTelemetryCreateData {
  current_odometer?: number;
  latitude?: number;
  longitude?: number;
  event_type?: string;
  notes?: string;
}

export interface TripTelemetryResponse {
  id: string;
  booking_id: string;
  recorded_by_user_id: number;
  current_odometer?: number | string | null;
  latitude?: number | string | null;
  longitude?: number | string | null;
  event_type: string;
  notes?: string | null;
  recorded_at: string;
}

export interface TripReturnCreateData {
  end_odometer: number;
  end_fuel_percentage: number;
  return_condition?: string;
  new_damage_observations?: string;
  new_damage_charge?: number;
  photos?: string[];
  customer_acknowledged?: boolean;
}

export interface TripDamageReviewRequest {
  decision: 'APPROVED' | 'REJECTED';
  approved_damage_charge: number;
  review_notes?: string;
}

export interface TripReturnResponse {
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
