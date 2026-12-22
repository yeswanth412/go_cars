export type BookingType = 'SELF_DRIVE' | 'WITH_DRIVER' | 'DRIVER_ONLY';

export interface PricingAddonCatalogItem {
  code: string;
  label: string;
  daily_rate: string;
  description: string;
}

export interface PricingAddonItem {
  code: string;
  label: string;
  daily_rate: string;
  billable_days: number;
  total_amount: string;
}

export interface PricingBreakdown {
  hourly_rate: string;
  daily_rate: string;
  weekly_rate?: string | null;
  driver_hourly_rate: string;
  driver_daily_rate: string;
  platform_fee_percentage: string;
  tax_percentage?: string;
  included_km_per_day?: number;
  included_km_per_hour?: number;
  extra_km_rate?: string;
  pricing_tier_source?: string;
  vehicle_category?: string | null;
}

export interface PricingQuoteRequest {
  car_id?: string;
  booking_type: BookingType;
  start_time: string;
  end_time: string;
  add_ons?: string[];
  payment_option?: 'FULL_100' | 'ADVANCE_20';
}

export interface PricingQuoteResponse {
  car_id?: string | null;
  vehicle_category?: string | null;
  pricing_tier_source?: string;
  booking_type: BookingType;
  start_time: string;
  end_time: string;
  billable_hours: number;
  full_days: number;
  remainder_hours: number;
  vehicle_rate_subtotal?: string;
  multi_day_discount_amount?: string;
  add_ons_amount?: string;
  selected_add_ons?: PricingAddonItem[];
  base_rental_amount: string;
  driver_charge: string;
  platform_service_fee?: string;
  tax_amount?: string;
  tax_percentage?: string;
  platform_fee: string;
  security_deposit_amount: string;
  promotional_discount: string;
  customer_obligation_amount: string;
  advance_payable_amount?: string;
  remaining_payable_amount?: string;
  included_km?: number;
  extra_km_rate?: string;
  currency: string;
  payment_option: string;
  is_available: boolean;
  quote_disclaimer: string;
  breakdown?: PricingBreakdown;
}