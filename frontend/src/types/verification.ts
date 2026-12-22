export interface OnboardingStatus {
  role: string;
  verification_status: 'NOT_STARTED' | 'IN_PROGRESS' | 'SUBMITTED' | 'APPROVED' | 'REJECTED' | 'EXPIRED' | string;
  is_verified: boolean;
  is_eligible: boolean;
  recommended_destination: string;
  rejection_reason?: string | null;
  submitted_at?: string | null;
  reviewed_at?: string | null;
  details?: Record<string, any>;
}

export interface CustomerVerification {
  user_id: number;
  legal_name: string;
  identity_doc_type: string;
  license_number: string;
  license_expiry_date: string;
  status: 'SUBMITTED' | 'APPROVED' | 'REJECTED' | 'EXPIRED' | string;
  is_eligible: boolean;
  rejection_reason?: string | null;
  document_id?: string | null;
  submitted_at: string;
  reviewed_at?: string | null;
  reviewed_by?: number | null;
}

export interface CustomerVerificationSubmitData {
  legal_name: string;
  identity_doc_type: string;
  license_number: string;
  license_expiry_date: string;
  document_id?: string | null;
}

export interface AdminCarReviewItem {
  car_id: string;
  owner_id: number;
  owner_name: string;
  owner_email: string;
  owner_phone: string;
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
  verification_status: string;
  rejection_reason?: string | null;
  created_at: string;
}

export interface DocumentUploadResponse {
  id: string;
  user_id: number;
  doc_type: string;
  original_filename: string;
  content_type: string;
  file_size_bytes: number;
  status: string;
  created_at: string;
}

export interface StorageConfigStatus {
  is_enabled: boolean;
  provider: string;
  max_file_size_mb: number;
  allowed_types: string[];
}
