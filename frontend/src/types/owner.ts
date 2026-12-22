import type { CarImage } from './cars';

export interface OwnerCar {
  id: string;
  owner_id: number;
  make: string;
  model: string;
  year: number;
  license_plate: string;
  vin?: string | null;
  color?: string | null;
  seating_capacity: number;
  fuel_type: string;
  transmission: string;
  location_city: string;
  is_active: boolean;
  is_available: boolean;
  verification_status?: string;
  rejection_reason?: string | null;
  created_at: string;
  updated_at: string;
  primary_image_url?: string | null;
  images?: CarImage[];
}

export interface OwnerCarCreateData {
  make: string;
  model: string;
  year: number;
  license_plate: string;
  vin?: string | null;
  color?: string | null;
  seating_capacity: number;
  fuel_type: string;
  transmission: string;
  location_city: string;
}

export interface OwnerCarListResponse {
  items: OwnerCar[];
  total: number;
}

export interface OwnerCarUpdateData {
  make?: string;
  model?: string;
  year?: number;
  license_plate?: string;
  vin?: string | null;
  color?: string | null;
  seating_capacity?: number;
  fuel_type?: string;
  transmission?: string;
  location_city?: string;
  is_available?: boolean;
  is_active?: boolean;
}

export interface OwnerCarDeleteResponse {
  car_id: string;
  status: 'DELETED' | 'DEACTIVATED' | string;
  message: string;
}

export interface CarImageDeleteResponse {
  car_id: string;
  image_id: string;
  status: string;
  message: string;
}

export interface OwnerProfile {
  id: string;
  user_id: number;
  business_name?: string | null;
  business_type: string;
  contact_email?: string | null;
  contact_phone?: string | null;
  address_line1?: string | null;
  address_line2?: string | null;
  city?: string | null;
  state?: string | null;
  postal_code?: string | null;
  pan_number?: string | null;
  gst_number?: string | null;
  id_proof_doc_id?: string | null;
  address_proof_doc_id?: string | null;
  verification_status: string;
  rejection_reason?: string | null;
  is_verified: boolean;
  verified_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface OwnerProfileCreateData {
  business_name?: string;
  business_type?: 'INDIVIDUAL' | 'COMPANY' | 'FLEET_OPERATOR' | string;
  contact_email?: string;
  contact_phone?: string;
  address_line1?: string;
  address_line2?: string;
  city?: string;
  state?: string;
  postal_code?: string;
  pan_number?: string;
  gst_number?: string;
  id_proof_doc_id?: string;
  address_proof_doc_id?: string;
}

export interface OwnerProfileUpdateData extends OwnerProfileCreateData {}

export interface CarMaintenanceBlock {
  id: string;
  car_id: string;
  start_time: string;
  end_time: string;
  reason: string;
  status: string;
  created_by_user_id: number;
  created_at: string;
}

export interface CarMaintenanceBlockCreateData {
  start_time: string;
  end_time: string;
  reason: string;
}

export interface OwnerCarDocument {
  id: string;
  car_id: string;
  doc_type: string;
  document_id: string;
  document_number?: string | null;
  expiry_date?: string | null;
  verification_status: string;
  rejection_reason?: string | null;
  verified_at?: string | null;
  created_at: string;
}

export interface OwnerCarDocumentCreateData {
  doc_type: string;
  document_id: string;
  document_number?: string | null;
  expiry_date?: string | null;
}

export interface OwnerTripSummary {
  booking_id: string;
  car_id: string;
  car_make_model: string;
  license_plate: string;
  customer_name: string;
  booking_type: string;
  status: string;
  start_time: string;
  end_time: string;
  total_amount: string;
  owner_earnings: string;
  currency: string;
}
