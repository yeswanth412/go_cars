import type { PricingQuoteResponse } from './pricing';

export interface BookingCarSummary {
  id: string;
  make: string;
  model: string;
  year: number;
  color: string | null;
  transmission: string;
  fuel_type: string;
  location_city: string;
}

export type BookingStatusType =
  | 'PENDING'
  | 'AWAITING_PAYMENT'
  | 'CONFIRMED'
  | 'IN_PROGRESS'
  | 'COMPLETED'
  | 'CANCELLED';

export type PaymentStageType =
  | 'UNPAID'
  | 'PARTIALLY_PAID'
  | 'FULLY_PAID'
  | 'PARTIALLY_REFUNDED'
  | 'REFUNDED';

export interface BookingListItem {
  id: string;
  car_id?: string | null;
  driver_id?: number | null;
  car?: BookingCarSummary | null;
  booking_type: string;
  status: BookingStatusType;
  start_time: string;
  end_time: string;
  pickup_location: string;
  dropoff_location: string;
  payment_stage: PaymentStageType;
  customer_obligation_amount: string;
  amount_paid: string;
  amount_due: string;
  amount_refunded: string;
  net_paid: string;
  tax_amount?: string;
  security_deposit_amount: string;
  deposit_status?: string;
  security_deposit_held_amount?: string;
  security_deposit_captured_amount?: string;
  security_deposit_released_amount?: string;
  created_at: string;
}

export interface BookingListResponse {
  items: BookingListItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface BookingCreateRequest {
  car_id?: string;
  booking_type: 'SELF_DRIVE' | 'WITH_DRIVER' | 'DRIVER_ONLY';
  start_time: string;
  end_time: string;
  pickup_location?: string;
  dropoff_location?: string;
  payment_option?: 'FULL_100' | 'ADVANCE_20';
  add_ons?: string[];
  preferred_driver_id?: number | null;
}

export interface BookingDetail extends BookingListItem {
  payment_option: string;
  base_rental_amount?: string;
  driver_charge?: string;
  platform_fee?: string;
  promotional_discount?: string;
  pricing_snapshot?: PricingQuoteResponse | null;
  cancellation_fee?: string;
  refund_amount?: string;
  cancellation_reason: string | null;
  cancelled_at: string | null;
  updated_at: string;
}

export interface BookingCancelResponse {
  booking_id: string;
  status: string;
  cancelled_at: string;
  cancellation_reason: string | null;
  cancellation_fee?: string;
  refund_amount?: string;
  message: string;
}

export interface CustomerRefundResponse {
  id: string;
  booking_id: string;
  amount: string;
  currency: string;
  reason: string;
  status: string;
  created_at: string;
}
