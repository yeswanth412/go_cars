import { apiClient } from './client';
import type { BookingDetail } from '../types/bookings';
import type {
  TripDamageReviewRequest,
  TripHandoffCreateData,
  TripHandoffResponse,
  TripTelemetryCreateData,
  TripTelemetryResponse,
  TripReturnCreateData,
  TripReturnResponse,
} from '../types/trips';

/**
 * Start an operational trip for a CONFIRMED, fully paid booking.
 * Actor must be customer for SELF_DRIVE or assigned driver for WITH_DRIVER.
 */
export async function startTrip(bookingId: string): Promise<BookingDetail> {
  const response = await apiClient.post<BookingDetail>(
    `/api/v1/trips/${encodeURIComponent(bookingId)}/start`
  );
  return response.data;
}

/**
 * Complete an IN_PROGRESS trip.
 * Actor must be customer for SELF_DRIVE or assigned driver for WITH_DRIVER.
 */
export async function completeTrip(bookingId: string): Promise<BookingDetail> {
  const response = await apiClient.post<BookingDetail>(
    `/api/v1/trips/${encodeURIComponent(bookingId)}/complete`
  );
  return response.data;
}

/**
 * Submit pre-trip vehicle handoff inspection.
 */
export async function submitTripHandoff(
  bookingId: string,
  data: TripHandoffCreateData
): Promise<TripHandoffResponse> {
  const response = await apiClient.post<TripHandoffResponse>(
    `/api/v1/trips/${encodeURIComponent(bookingId)}/handoff`,
    data
  );
  return response.data;
}

/**
 * Retrieve pre-trip vehicle handoff inspection.
 */
export async function getTripHandoff(bookingId: string): Promise<TripHandoffResponse> {
  const response = await apiClient.get<TripHandoffResponse>(
    `/api/v1/trips/${encodeURIComponent(bookingId)}/handoff`
  );
  return response.data;
}

/**
 * Send an active trip telemetry ping (location, odometer, event).
 */
export async function submitTripTelemetry(
  bookingId: string,
  data: TripTelemetryCreateData
): Promise<TripTelemetryResponse> {
  const response = await apiClient.post<TripTelemetryResponse>(
    `/api/v1/trips/${encodeURIComponent(bookingId)}/telemetry`,
    data
  );
  return response.data;
}

/**
 * Retrieve telemetry history for a trip.
 */
export async function getTripTelemetry(bookingId: string): Promise<TripTelemetryResponse[]> {
  const response = await apiClient.get<TripTelemetryResponse[]>(
    `/api/v1/trips/${encodeURIComponent(bookingId)}/telemetry`
  );
  return response.data;
}

/**
 * Submit post-trip return inspection and condition check.
 */
export async function submitTripReturn(
  bookingId: string,
  data: TripReturnCreateData
): Promise<TripReturnResponse> {
  const response = await apiClient.post<TripReturnResponse>(
    `/api/v1/trips/${encodeURIComponent(bookingId)}/return`,
    data
  );
  return response.data;
}

/**
 * Retrieve post-trip return inspection.
 */
export async function getTripReturn(bookingId: string): Promise<TripReturnResponse> {
  const response = await apiClient.get<TripReturnResponse>(
    `/api/v1/trips/${encodeURIComponent(bookingId)}/return`
  );
  return response.data;
}

/**
 * Admin: list return inspections awaiting or having completed damage review.
 */
export async function getAdminDamageReviews(reviewStatus?: string): Promise<TripReturnResponse[]> {
  const response = await apiClient.get<TripReturnResponse[]>(
    '/api/v1/admin/trips/damage-reviews',
    { params: reviewStatus ? { review_status: reviewStatus } : undefined }
  );
  return response.data;
}

/**
 * Admin: approve or reject claimed post-trip damage before completion.
 */
export async function reviewTripDamage(
  bookingId: string,
  data: TripDamageReviewRequest
): Promise<TripReturnResponse> {
  const response = await apiClient.post<TripReturnResponse>(
    `/api/v1/admin/trips/${encodeURIComponent(bookingId)}/damage-review`,
    data
  );
  return response.data;
}
