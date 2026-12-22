import { apiClient } from './client';
import type {
  CustomerPaymentResponse,
  DemoPaymentOutcomeRequest,
  PaymentConfirmRequest,
  PaymentGatewayConfig,
  PaymentInitiateRequest,
} from '../types/payments';

/**
 * Fetch public payment gateway configuration for client checkout.
 * Safe public data only; never exposes server secrets or webhook keys.
 */
export async function getPaymentConfig(): Promise<PaymentGatewayConfig> {
  const response = await apiClient.get<PaymentGatewayConfig>('/api/v1/payments/config');
  return response.data;
}

/**
 * Initiate an online payment intent against an authorized booking.
 * Authoritative amount is derived strictly server-side from booking state.
 */
export async function initiatePayment(
  payload: PaymentInitiateRequest
): Promise<CustomerPaymentResponse> {
  const response = await apiClient.post<CustomerPaymentResponse>(
    '/api/v1/payments/initiate',
    payload
  );
  return response.data;
}

/**
 * Confirm captured gateway payment and verify capture with double-entry GL ledger posting.
 */
export async function confirmPayment(
  payload: PaymentConfirmRequest
): Promise<CustomerPaymentResponse> {
  const response = await apiClient.post<CustomerPaymentResponse>(
    '/api/v1/payments/confirm',
    payload
  );
  return response.data;
}

/**
 * Process explicit demo outcome simulation (SUCCESS | FAILED | CANCELLED | PENDING)
 * for a pending MOCK gateway payment intent.
 */
export async function simulateDemoPaymentOutcome(
  paymentId: string,
  payload: DemoPaymentOutcomeRequest
): Promise<CustomerPaymentResponse> {
  const response = await apiClient.post<CustomerPaymentResponse>(
    `/api/v1/payments/${encodeURIComponent(paymentId)}/demo-outcome`,
    payload
  );
  return response.data;
}

/**
 * Retrieve single payment transaction details by ID.
 */
export async function getPaymentDetail(paymentId: string): Promise<CustomerPaymentResponse> {
  const response = await apiClient.get<CustomerPaymentResponse>(
    `/api/v1/payments/${encodeURIComponent(paymentId)}`
  );
  return response.data;
}

/**
 * Retrieve all payment transactions for a specific booking.
 */
export async function getBookingPayments(bookingId: string): Promise<CustomerPaymentResponse[]> {
  const response = await apiClient.get<CustomerPaymentResponse[]>(
    `/api/v1/payments/booking/${encodeURIComponent(bookingId)}`
  );
  return response.data;
}