import { apiClient } from './client';
import type {
  AdminDriverDecisionResponse,
  AdminDriverRejectRequest,
  AdminDriverReviewItem,
  AdminPendingDriversResponse,
} from '../types/admin';
import type { AdminCarReviewItem, CustomerVerification } from '../types/verification';
import type { PayoutRun, PayoutRunCreateRequest, PayoutReconciliationResponse } from '../types/payouts';
import type {
  SupportTicket,
  SupportTicketListResponse,
  AdminSupportTicketUpdateData,
  SupportMessage,
} from '../types/customer';
import type { DispatchOffer, AdminDispatchCreateRequest, AdminDriverAssignRequest } from '../types/dispatch';
import type { BookingDetail } from '../types/bookings';

/**
 * List pending driver applications for administrator review.
 */
export async function getPendingDrivers(limit = 20, offset = 0): Promise<AdminPendingDriversResponse> {
  const response = await apiClient.get<AdminPendingDriversResponse>('/api/v1/admin/drivers/pending', {
    params: { limit, offset },
  });
  return response.data;
}

/**
 * Retrieve review details for a specific driver application.
 */
export async function getDriverReview(driverId: string): Promise<AdminDriverReviewItem> {
  const response = await apiClient.get<AdminDriverReviewItem>(`/api/v1/admin/drivers/${encodeURIComponent(driverId)}`);
  return response.data;
}

/**
 * Approve driver verification application.
 */
export async function verifyDriver(driverId: string): Promise<AdminDriverDecisionResponse> {
  const response = await apiClient.post<AdminDriverDecisionResponse>(
    `/api/v1/admin/drivers/${encodeURIComponent(driverId)}/verify`
  );
  return response.data;
}

/**
 * Reject driver verification application with an optional reason.
 */
export async function rejectDriver(
  driverId: string,
  data?: AdminDriverRejectRequest
): Promise<AdminDriverDecisionResponse> {
  const response = await apiClient.post<AdminDriverDecisionResponse>(
    `/api/v1/admin/drivers/${encodeURIComponent(driverId)}/reject`,
    data || {}
  );
  return response.data;
}

/**
 * List pending owner vehicle listing applications for administrator review.
 */
export async function getPendingCars(): Promise<AdminCarReviewItem[]> {
  const response = await apiClient.get<AdminCarReviewItem[]>('/api/v1/admin/cars/pending');
  return response.data;
}

/**
 * Approve owner vehicle listing and activate public availability.
 */
export async function approveCar(carId: string): Promise<AdminCarReviewItem> {
  const response = await apiClient.post<AdminCarReviewItem>(
    `/api/v1/admin/cars/${encodeURIComponent(carId)}/approve`
  );
  return response.data;
}

/**
 * Reject owner vehicle listing application with a reason.
 */
export async function rejectCar(carId: string, reason?: string): Promise<AdminCarReviewItem> {
  const response = await apiClient.post<AdminCarReviewItem>(
    `/api/v1/admin/cars/${encodeURIComponent(carId)}/reject`,
    { reason }
  );
  return response.data;
}

/**
 * List pending customer driving license verification applications.
 */
export async function getPendingCustomers(): Promise<CustomerVerification[]> {
  const response = await apiClient.get<CustomerVerification[]>('/api/v1/admin/customers/pending');
  return response.data;
}

/**
 * Approve customer driving license verification application.
 */
export async function approveCustomer(customerId: number): Promise<CustomerVerification> {
  const response = await apiClient.post<CustomerVerification>(
    `/api/v1/admin/customers/${customerId}/approve`
  );
  return response.data;
}

/**
 * Reject customer driving license verification application.
 */
export async function rejectCustomer(customerId: number, reason?: string): Promise<CustomerVerification> {
  const response = await apiClient.post<CustomerVerification>(
    `/api/v1/admin/customers/${customerId}/reject`,
    { reason }
  );
  return response.data;
}

/**
 * List completed bookings awaiting financial settlement.
 */
export async function getUnsettledBookings(limit = 50, offset = 0): Promise<import('../types/earnings').UnsettledBookingItem[]> {
  const response = await apiClient.get<import('../types/earnings').UnsettledBookingItem[]>('/api/v1/admin/settlements/unsettled', {
    params: { limit, offset },
  });
  return response.data;
}

/**
 * Preview settlement calculations for a booking without committing database changes.
 */
export async function previewBookingSettlement(bookingId: string): Promise<import('../types/earnings').BookingSettlementBreakdown> {
  const response = await apiClient.get<import('../types/earnings').BookingSettlementBreakdown>(
    `/api/v1/admin/settlements/preview/${encodeURIComponent(bookingId)}`
  );
  return response.data;
}

/**
 * Atomically post a booking's internal settlement obligation to the General Ledger.
 */
export async function postBookingSettlement(bookingId: string): Promise<import('../types/earnings').AdminPostSettlementResponse> {
  const response = await apiClient.post<import('../types/earnings').AdminPostSettlementResponse>(
    `/api/v1/admin/settlements/bookings/${encodeURIComponent(bookingId)}/post`
  );
  return response.data;
}

/**
 * List all payout runs across partners.
 */
export async function getPayoutRuns(): Promise<PayoutRun[]> {
  const response = await apiClient.get<PayoutRun[]>('/api/v1/admin/payouts/runs');
  return response.data;
}

/**
 * Retrieve single payout run with items.
 */
export async function getPayoutRun(payoutRunId: string): Promise<PayoutRun> {
  const response = await apiClient.get<PayoutRun>(`/api/v1/admin/payouts/runs/${encodeURIComponent(payoutRunId)}`);
  return response.data;
}

/**
 * Create a new payout run aggregating eligible partner settlements.
 */
export async function createPayoutRun(data: PayoutRunCreateRequest): Promise<PayoutRun> {
  const response = await apiClient.post<PayoutRun>('/api/v1/admin/payouts/runs', data);
  return response.data;
}

/**
 * Approve a draft payout run for disbursement.
 */
export async function approvePayoutRun(payoutRunId: string): Promise<PayoutRun> {
  const response = await apiClient.post<PayoutRun>(
    `/api/v1/admin/payouts/runs/${encodeURIComponent(payoutRunId)}/approve`
  );
  return response.data;
}

/**
 * Execute banking disbursement simulation for an approved payout run.
 */
export async function processPayoutRun(payoutRunId: string): Promise<PayoutRun> {
  const response = await apiClient.post<PayoutRun>(
    `/api/v1/admin/payouts/runs/${encodeURIComponent(payoutRunId)}/process`
  );
  return response.data;
}

/**
 * Reconcile banking responses against payout run items and post ledger entries.
 */
export async function reconcilePayoutRun(
  payoutRunId: string,
  confirmations: Array<{ banking_reference: string; status: string; amount: string }> = []
): Promise<PayoutReconciliationResponse> {
  const response = await apiClient.post<PayoutReconciliationResponse>(
    `/api/v1/admin/payouts/runs/${encodeURIComponent(payoutRunId)}/reconcile`,
    { confirmations }
  );
  return response.data;
}

/**
 * List support tickets for admin triage.
 */
export async function getAdminSupportTickets(
  statusFilter?: string,
  categoryFilter?: string,
  limit = 50,
  offset = 0
): Promise<SupportTicketListResponse> {
  const response = await apiClient.get<SupportTicketListResponse>('/api/v1/admin/support-tickets', {
    params: {
      status_filter: statusFilter,
      category_filter: categoryFilter,
      limit,
      offset,
    },
  });
  return response.data;
}

/**
 * Retrieve support ticket details with message thread for admin.
 */
export async function getAdminSupportTicket(ticketId: string): Promise<SupportTicket> {
  const response = await apiClient.get<SupportTicket>(
    `/api/v1/admin/support-tickets/${encodeURIComponent(ticketId)}`
  );
  return response.data;
}

/**
 * Update support ticket status, priority, or admin notes.
 */
export async function updateAdminSupportTicket(
  ticketId: string,
  data: AdminSupportTicketUpdateData
): Promise<SupportTicket> {
  const response = await apiClient.patch<SupportTicket>(
    `/api/v1/admin/support-tickets/${encodeURIComponent(ticketId)}`,
    data
  );
  return response.data;
}

/**
 * Add an admin reply to a support ticket.
 */
export async function addAdminSupportMessage(
  ticketId: string,
  message: string
): Promise<SupportMessage> {
  const response = await apiClient.post<SupportMessage>(
    `/api/v1/admin/support-tickets/${encodeURIComponent(ticketId)}/messages`,
    { message }
  );
  return response.data;
}

/**
 * Broadcast dispatch offers for a booking.
 */
export async function dispatchBooking(
  bookingId: string,
  data?: AdminDispatchCreateRequest
): Promise<DispatchOffer[]> {
  const response = await apiClient.post<DispatchOffer[]>(
    `/api/v1/admin/bookings/${encodeURIComponent(bookingId)}/dispatch`,
    data || {}
  );
  return response.data;
}

/**
 * Directly assign a driver to a booking.
 */
export async function assignDriverToBooking(
  bookingId: string,
  data: AdminDriverAssignRequest
): Promise<BookingDetail> {
  const response = await apiClient.post<BookingDetail>(
    `/api/v1/admin/bookings/${encodeURIComponent(bookingId)}/assign-driver`,
    data
  );
  return response.data;
}

// --- Owner Onboarding & Verification ---

export interface AdminOwnerReviewItem {
  owner_id: number;
  name: string;
  email: string;
  phone: string;
  profile_id: string;
  business_name?: string | null;
  business_type: string;
  city?: string | null;
  state?: string | null;
  pan_number?: string | null;
  gst_number?: string | null;
  verification_status: string;
  is_verified: boolean;
  is_active: boolean;
  id_proof_doc_id?: string | null;
  address_proof_doc_id?: string | null;
  total_cars: number;
  submitted_at?: string | null;
  rejection_reason?: string | null;
}

export async function getPendingOwners(): Promise<AdminOwnerReviewItem[]> {
  const response = await apiClient.get<AdminOwnerReviewItem[]>('/api/v1/admin/owners/pending');
  return response.data;
}

export async function approveOwner(ownerId: number): Promise<unknown> {
  const response = await apiClient.post(`/api/v1/admin/owners/${ownerId}/approve`);
  return response.data;
}

export async function rejectOwner(ownerId: number, reason?: string): Promise<unknown> {
  const response = await apiClient.post(`/api/v1/admin/owners/${ownerId}/reject`, { reason });
  return response.data;
}

export async function suspendOwner(ownerId: number, reason?: string): Promise<unknown> {
  const response = await apiClient.post(`/api/v1/admin/owners/${ownerId}/suspend`, { reason });
  return response.data;
}

export async function reactivateOwner(ownerId: number): Promise<unknown> {
  const response = await apiClient.post(`/api/v1/admin/owners/${ownerId}/reactivate`);
  return response.data;
}

// --- Admin Bookings, Payments, Refunds, Customer Directory & Operations ---

export interface AdminBookingItem {
  id: string;
  booking_type: string;
  status: string;
  customer_id: number;
  customer_name: string;
  customer_email: string;
  car_id: string | null;
  car_label: string | null;
  driver_id: number | null;
  pickup_location: string;
  dropoff_location: string;
  start_time: string | null;
  end_time: string | null;
  payment_stage: string;
  customer_obligation_amount: string;
  amount_paid: string;
  amount_due: string;
  amount_refunded: string;
  created_at: string | null;
}

export interface AdminPaymentItem {
  id: string;
  booking_id: string;
  user_id: number;
  amount: string;
  currency: string;
  payment_stage: string;
  payment_gateway: string;
  status: string;
  gateway_order_id: string | null;
  gateway_payment_id: string | null;
  created_at: string | null;
}

export interface AdminRefundItem {
  id: string;
  booking_id: string;
  amount: string;
  currency: string;
  reason: string;
  status: string;
  gateway_refund_id: string | null;
  created_at: string | null;
}

export interface AdminCustomerDirectoryItem {
  id: number;
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  is_active: boolean;
  kyc_status: string;
  license_number: string | null;
  bookings_count: number;
  created_at: string | null;
}

export interface AdminSweepResponse {
  status: string;
  expired_payments_count: number;
  discrepancies_audited_count: number;
  auto_repaired_count: number;
  manual_review_count: number;
  error_message: string | null;
}

export interface SystemReadinessResponse {
  status: string;
  database: string;
  db_latency_ms?: number;
  alembic_revision?: string | null;
  environment: string;
  providers?: {
    payment: string;
    banking: string;
    notifications: string;
    storage: string;
  };
}

export async function getAdminBookings(params?: {
  status_filter?: string;
  booking_type?: string;
  limit?: number;
  offset?: number;
}): Promise<{ items: AdminBookingItem[]; total: number; limit: number; offset: number }> {
  const response = await apiClient.get('/api/v1/admin/bookings', { params });
  return response.data;
}

export async function getAdminPayments(params?: {
  status_filter?: string;
  limit?: number;
  offset?: number;
}): Promise<{ items: AdminPaymentItem[]; total: number; limit: number; offset: number }> {
  const response = await apiClient.get('/api/v1/admin/payments', { params });
  return response.data;
}

export async function getAdminRefunds(params?: {
  status_filter?: string;
  limit?: number;
  offset?: number;
}): Promise<{ items: AdminRefundItem[]; total: number; limit: number; offset: number }> {
  const response = await apiClient.get('/api/v1/admin/refunds', { params });
  return response.data;
}

export async function getAdminCustomersDirectory(
  limit = 50,
  offset = 0
): Promise<{ items: AdminCustomerDirectoryItem[]; total: number; limit: number; offset: number }> {
  const response = await apiClient.get('/api/v1/admin/customers/directory', {
    params: { limit, offset },
  });
  return response.data;
}

export async function triggerOperationalSweep(): Promise<AdminSweepResponse> {
  const response = await apiClient.post<AdminSweepResponse>('/api/v1/admin/operations/sweep');
  return response.data;
}

export async function getPaymentReconciliation(): Promise<Array<Record<string, unknown>>> {
  const response = await apiClient.get('/api/v1/payments/reconciliation');
  return Array.isArray(response.data) ? response.data : response.data?.discrepancies || [];
}

export async function reconcilePaymentById(paymentId: string): Promise<Record<string, unknown>> {
  const response = await apiClient.post(`/api/v1/payments/reconcile/${encodeURIComponent(paymentId)}`);
  return response.data;
}

export async function getSystemReadiness(): Promise<SystemReadinessResponse> {
  const response = await apiClient.get<SystemReadinessResponse>('/ready');
  return response.data;
}

export async function retryPayoutRun(payoutRunId: string): Promise<PayoutRun> {
  const response = await apiClient.post<PayoutRun>(
    `/api/v1/admin/payouts/runs/${encodeURIComponent(payoutRunId)}/retry`
  );
  return response.data;
}
