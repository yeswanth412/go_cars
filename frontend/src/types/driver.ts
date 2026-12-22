export interface DriverProfile {
  id: string;
  user_id: number;
  license_number: string;
  license_expiry_date: string;
  experience_years: number;
  rating: number;
  is_available: boolean;
  is_verified: boolean;
  created_at: string;
  updated_at: string;
}

export interface DriverProfileCreateData {
  license_number: string;
  license_expiry_date: string;
  experience_years: number;
}

export interface DriverAvailabilityUpdateData {
  is_available: boolean;
}

export interface DriverBookingCarSummary {
  id: string;
  make: string;
  model: string;
  year: number;
  license_plate?: string | null;
  color?: string | null;
  transmission: string;
  fuel_type: string;
}

export interface DriverAvailableBookingItem {
  id: string;
  booking_type: 'DRIVER_ONLY' | 'WITH_DRIVER';
  status: string;
  start_time: string;
  end_time: string;
  pickup_location: string;
  dropoff_location: string;
  driver_charge: string;
  car?: DriverBookingCarSummary | null;
}

export interface DriverAvailableBookingsResponse {
  items: DriverAvailableBookingItem[];
  total: number;
  limit: number;
  offset: number;
}

