import { apiClient } from './client';
import type {
  BookingCancelResponse,
  BookingCreateRequest,
  BookingDetail,
  BookingListResponse,
  CustomerRefundResponse,
} from '../types/bookings';

/**
 * Authoritatively create a new booking for the authenticated customer.
 * Server derives pricing snapshot under row-level car lock.
 */
export async function createBooking(payload: BookingCreateRequest): Promise<BookingDetail> {
  const response = await apiClient.post<BookingDetail>('/api/v1/bookings', payload);
  return response.data;
}

/**
 * Fetch paginated bookings belonging to the currently authenticated customer.
 */
export async function getMyBookings(
  limit: number = 20,
  offset: number = 0
): Promise<BookingListResponse> {
  const response = await apiClient.get<BookingListResponse>(
    `/api/v1/bookings/me?limit=${limit}&offset=${offset}`
  );
  return response.data;
}

/**
 * Retrieve customer-safe details for a specific booking.
 */
export async function getBookingById(bookingId: string): Promise<BookingDetail> {
  const response = await apiClient.get<BookingDetail>(
    `/api/v1/bookings/${encodeURIComponent(bookingId)}`
  );
  return response.data;
}

/**
 * Technical cancellation of a booking prior to trip start.
 */
export async function cancelBooking(
  bookingId: string,
  reason?: string
): Promise<BookingCancelResponse> {
  const response = await apiClient.post<BookingCancelResponse>(
    `/api/v1/bookings/${encodeURIComponent(bookingId)}/cancel`,
    { reason: reason || undefined }
  );
  return response.data;
}

/**
 * Trigger mock customer refund processing against a cancelled booking's eligible balance.
 */
export async function requestBookingRefund(
  bookingId: string,
  amount: string,
  reason: string,
  idempotencyKey: string
): Promise<CustomerRefundResponse> {
  const response = await apiClient.post<CustomerRefundResponse>('/api/v1/refunds', {
    booking_id: bookingId,
    amount,
    reason,
    idempotency_key: idempotencyKey,
  });
  return response.data;
}

/**
 * Retrieve persisted refund records for a booking (Customer owner or Admin).
 */
export async function getBookingRefunds(
  bookingId: string
): Promise<CustomerRefundResponse[]> {
  const response = await apiClient.get<CustomerRefundResponse[]>(
    `/api/v1/refunds/booking/${encodeURIComponent(bookingId)}`
  );
  return response.data;
}
