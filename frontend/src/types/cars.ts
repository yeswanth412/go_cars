export interface CarImage {
  id: string;
  car_id: string;
  image_url: string;
  is_primary: boolean;
  display_order: number;
  created_at: string;
}

export interface CarPricingPreview {
  category: string;
  tier_source: string;
  hourly_rate: string;
  daily_rate: string;
  weekly_rate?: string | null;
  driver_hourly_rate: string;
  driver_daily_rate: string;
  security_deposit: string;
  platform_fee_percentage: string;
  tax_percentage: string;
  included_km_per_day: number;
  included_km_per_hour: number;
  extra_km_rate: string;
}

export interface CarListItem {
  id: string;
  make: string;
  model: string;
  year: number;
  category?: string;
  color?: string | null;
  seating_capacity: number;
  fuel_type: string;
  transmission: string;
  location_city: string;
  is_available: boolean;
  primary_image_url?: string | null;
  pricing_preview?: CarPricingPreview | null;
}

export interface CarDetail {
  id: string;
  make: string;
  model: string;
  year: number;
  category?: string;
  color?: string | null;
  seating_capacity: number;
  fuel_type: string;
  transmission: string;
  location_city: string;
  is_available: boolean;
  created_at: string;
  primary_image_url?: string | null;
  images?: CarImage[];
  pricing_preview?: CarPricingPreview | null;
}

export interface CarListResponse {
  items: CarListItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface CarAvailabilityResponse {
  car_id: string;
  start_time: string;
  end_time: string;
  is_available: boolean;
  message?: string | null;
}

export interface CarFilterParams {
  location_city?: string;
  category?: string;
  fuel_type?: string;
  transmission?: string;
  seating_capacity?: number;
  make?: string;
  max_daily_rate?: number;
  limit?: number;
  offset?: number;
}