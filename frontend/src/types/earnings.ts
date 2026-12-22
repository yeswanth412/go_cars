export interface OwnerBookingEarningsItem {
  booking_id: string;
  booking_type: string;
  car_id?: string | null;
  car_name?: string | null;
  gross_rental_amount: string;
  platform_deduction: string;
  net_owner_entitlement: string;
  settled_amount: string;
  remaining_payable: string;
  settlement_status: string; // "SETTLED" | "PENDING_SETTLEMENT" | "NOT_ELIGIBLE"
  booking_status: string;
  created_at: string;
}

export interface OwnerEarningsSummaryResponse {
  total_bookings: number;
  gross_rental_earnings: string;
  platform_deductions: string;
  net_owner_entitlement: string;
  settled_amount: string;
  remaining_payable_amount: string;
  items: OwnerBookingEarningsItem[];
}

export interface DriverBookingEarningsItem {
  booking_id: string;
  booking_type: string;
  driver_charge_gross: string;
  cash_collected_by_driver: string;
  net_driver_entitlement: string;
  settled_amount: string;
  remaining_payable: string;
  settlement_status: string; // "SETTLED" | "PENDING_SETTLEMENT" | "NOT_ELIGIBLE"
  booking_status: string;
  created_at: string;
}

export interface DriverEarningsSummaryResponse {
  total_bookings: number;
  total_driver_charges: string;
  total_cash_collected: string;
  net_driver_entitlement: string;
  settled_amount: string;
  remaining_payable_amount: string;
  items: DriverBookingEarningsItem[];
}

export interface UnsettledBookingItem {
  booking_id: string;
  booking_type: string;
  customer_id: number;
  owner_id?: number | null;
  driver_id?: number | null;
  trip_status: string;
  payment_stage: string;
  start_time: string;
  end_time: string;
  total_paid: string;
  owner_entitlement: string;
  driver_entitlement: string;
  platform_fee: string;
  is_eligible: boolean;
  eligibility_reason?: string | null;
}

export interface BookingSettlementBreakdown {
  booking_id: string;
  booking_type: string;
  booking_status: string;
  payment_stage: string;
  currency: string;
  customer_obligation_amount: string;
  gross_amount_paid: string;
  amount_collected_by_gocars: string;
  amount_collected_by_driver: string;
  security_deposit_amount: string;
  promotional_discount: string;
  amount_refunded: string;
  net_paid: string;
  base_rental_amount: string;
  driver_charge: string;
  platform_fee: string;
  owner_id?: number | null;
  owner_entitlement: string;
  driver_id?: number | null;
  driver_entitlement: string;
  platform_fee_entitlement: string;
  driver_cash_collected: string;
  direct_commission_accrued: string;
  net_owner_payable: string;
  net_driver_payable: string;
  platform_commission_to_recognize: string;
  customer_hold_released: string;
  is_settled: boolean;
  settlement_transaction_id?: string | null;
  settled_at?: string | null;
  is_eligible: boolean;
  ineligibility_reason?: string | null;
  policy_note: string;
}

export interface AdminPostSettlementResponse {
  booking_id: string;
  financial_transaction_id: string;
  reference_id: string;
  status: string;
  customer_hold_debited: string;
  owner_payable_recorded: string;
  driver_payable_recorded: string;
  platform_revenue_recorded: string;
  promotional_subsidy_debited: string;
  created_at: string;
}
