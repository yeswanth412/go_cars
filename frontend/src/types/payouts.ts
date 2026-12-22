export interface PayoutItem {
  id: string;
  payout_run_id: string;
  partner_id: number;
  partner_type: 'OWNER' | 'DRIVER' | string;
  settlement_id?: string | null;
  gross_amount: string;
  deductions_amount: string;
  net_amount: string;
  currency: string;
  status: 'INITIATED' | 'PROCESSING' | 'DISBURSED' | 'FAILED' | 'RECONCILED' | string;
  bank_account_mask?: string | null;
  bank_ifsc_code?: string | null;
  banking_reference?: string | null;
  reconciliation_status: string;
  failure_reason?: string | null;
  disbursed_at?: string | null;
  created_at: string;
}

export interface PayoutRun {
  id: string;
  batch_reference: string;
  period_start: string;
  period_end: string;
  total_partners: number;
  total_gross_amount: string;
  total_deductions_amount: string;
  total_net_amount: string;
  currency: string;
  status: 'DRAFT' | 'APPROVED' | 'PROCESSING' | 'COMPLETED' | 'FAILED' | string;
  created_by_user_id: number;
  approved_by_user_id?: number | null;
  processed_at?: string | null;
  settled_at?: string | null;
  failure_reason?: string | null;
  items_count: number;
  items?: PayoutItem[] | null;
  created_at: string;
}

export interface PayoutRunCreateRequest {
  period_start: string;
  period_end: string;
  currency?: string;
  partner_type?: 'OWNER' | 'DRIVER';
  settlement_ids?: string[];
}

export interface PayoutReconciliationResponse {
  payout_run_id: string;
  total_processed: number;
  matched_count: number;
  mismatch_count: number;
  unknown_count: number;
  details: Array<Record<string, unknown>>;
}

export interface PartnerPendingPayable {
  partner_id: number;
  partner_type: string;
  pending_amount: string;
  currency: string;
  eligible_settlements_count: number;
}
