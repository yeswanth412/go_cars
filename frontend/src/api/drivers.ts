import { apiClient } from './client';
import type {
  DriverProfile,
  DriverProfileCreateData,
  DriverAvailabilityUpdateData,
  DriverAvailableBookingsResponse,
} from '../types/driver';
import type { BookingDetail } from '../types/bookings';
import type { DispatchOffer } from '../types/dispatch';
import type { PayoutItem, PartnerPendingPayable } from '../types/payouts';

/**
 * Get authenticated driver profile.
 */
export async function getDriverProfileMe(): Promise<DriverProfile> {
  const response = await apiClient.get<DriverProfile>('/api/v1/drivers/me');
  return response.data;
}

/**
 * Submit driver onboarding profile.
 */
export async function createDriverProfile(data: DriverProfileCreateData): Promise<DriverProfile> {
  const response = await apiClient.post<DriverProfile>('/api/v1/drivers/profile', data);
  return response.data;
}

/**
 * Update authenticated driver availability status.
 */
export async function updateDriverAvailability(data: DriverAvailabilityUpdateData): Promise<DriverProfile> {
  const response = await apiClient.patch<DriverProfile>('/api/v1/drivers/me/availability', data);
  return response.data;
}

/**
 * Discover bookings awaiting driver assignment.
 */
export async function getAvailableBookings(limit = 20, offset = 0): Promise<DriverAvailableBookingsResponse> {
  const response = await apiClient.get<DriverAvailableBookingsResponse>('/api/v1/drivers/me/bookings/available', {
    params: { limit, offset },
  });
  return response.data;
}

/**
 * Securely claim an available booking.
 */
export async function claimBooking(bookingId: string): Promise<BookingDetail> {
  const response = await apiClient.post<BookingDetail>(
    `/api/v1/drivers/me/bookings/${encodeURIComponent(bookingId)}/claim`
  );
  return response.data;
}

/**
 * List all bookings assigned to the authenticated driver.
 */
export async function getAssignedBookings(): Promise<BookingDetail[]> {
  const response = await apiClient.get<BookingDetail[]>('/api/v1/drivers/me/bookings/assigned');
  return response.data;
}

/**
 * Fetch aggregated earnings and booking settlement history for authenticated driver.
 */
export async function getDriverEarnings(): Promise<import('../types/earnings').DriverEarningsSummaryResponse> {
  const response = await apiClient.get<import('../types/earnings').DriverEarningsSummaryResponse>('/api/v1/drivers/me/earnings');
  return response.data;
}

/**
 * List dispatch offers sent to the authenticated driver.
 */
export async function getDriverOffers(): Promise<DispatchOffer[]> {
  const response = await apiClient.get<DispatchOffer[]>('/api/v1/drivers/me/offers');
  return response.data;
}

/**
 * Accept a dispatch offer.
 */
export async function acceptDriverOffer(offerId: string): Promise<BookingDetail> {
  const response = await apiClient.post<BookingDetail>(
    `/api/v1/drivers/offers/${encodeURIComponent(offerId)}/accept`
  );
  return response.data;
}

/**
 * Reject a dispatch offer.
 */
export async function rejectDriverOffer(offerId: string): Promise<DispatchOffer> {
  const response = await apiClient.post<DispatchOffer>(
    `/api/v1/drivers/offers/${encodeURIComponent(offerId)}/reject`
  );
  return response.data;
}

/**
 * List trips assigned to the authenticated driver.
 */
export async function getDriverTrips(): Promise<BookingDetail[]> {
  const response = await apiClient.get<BookingDetail[]>('/api/v1/drivers/trips');
  return response.data;
}

/**
 * Get trip detail for an assigned booking.
 */
export async function getDriverTrip(bookingId: string): Promise<BookingDetail> {
  const response = await apiClient.get<BookingDetail>(
    `/api/v1/drivers/trips/${encodeURIComponent(bookingId)}`
  );
  return response.data;
}

/**
 * Fetch disbursed and pending payout items for authenticated driver.
 */
export async function getDriverPayouts(): Promise<PayoutItem[]> {
  const response = await apiClient.get<PayoutItem[]>('/api/v1/drivers/payouts');
  return response.data;
}

/**
 * Fetch pending payable balance for authenticated driver.
 */
export async function getDriverPendingPayable(): Promise<PartnerPendingPayable> {
  const response = await apiClient.get<PartnerPendingPayable>('/api/v1/drivers/payouts/pending');
  return response.data;
}

/**
 * Fetch single payout item for authenticated driver.
 */
export async function getDriverPayoutItem(itemId: string): Promise<PayoutItem> {
  const response = await apiClient.get<PayoutItem>(`/api/v1/drivers/payouts/${encodeURIComponent(itemId)}`);
  return response.data;
}
