export interface DispatchCarSummary {
  id: string;
  make: string;
  model: string;
  year: number;
  license_plate?: string | null;
  location_city?: string | null;
}

export interface DispatchOffer {
  id: string;
  booking_id: string;
  driver_id: number;
  status: 'PENDING' | 'ACCEPTED' | 'REJECTED' | 'EXPIRED' | string;
  expires_at: string;
  response_at?: string | null;
  created_at: string;
  booking_type?: string | null;
  start_time?: string | null;
  end_time?: string | null;
  pickup_location?: string | null;
  dropoff_location?: string | null;
  driver_charge?: string | null;
  car?: DispatchCarSummary | null;
}

export interface AdminDispatchCreateRequest {
  driver_ids?: number[];
  timeout_minutes?: number;
}

export interface AdminDriverAssignRequest {
  driver_id: number;
}

export interface AdminDriverReassignRequest {
  new_driver_id: number;
  reason: string;
}
