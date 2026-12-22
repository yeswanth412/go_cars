export interface AdminDriverReviewItem {
  profile_id: string;
  user_id: number;
  full_name: string;
  email: string;
  phone: string;
  license_number: string;
  license_expiry_date: string;
  experience_years: number;
  rating: string | number;
  is_available: boolean;
  is_verified: boolean;
  is_license_expired: boolean;
  created_at: string;
  updated_at: string;
}

export interface AdminPendingDriversResponse {
  items: AdminDriverReviewItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminDriverRejectRequest {
  reason?: string;
}

export interface AdminDriverDecisionResponse {
  profile_id: string;
  user_id: number;
  is_verified: boolean;
  is_available: boolean;
  message: string;
}
