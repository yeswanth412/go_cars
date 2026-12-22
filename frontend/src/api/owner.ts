import { apiClient } from './client';
import type { CarImage } from '../types/cars';
import type {
  CarImageDeleteResponse,
  OwnerCar,
  OwnerCarCreateData,
  OwnerCarDeleteResponse,
  OwnerCarListResponse,
  OwnerCarUpdateData,
  OwnerProfile,
  OwnerProfileCreateData,
  OwnerProfileUpdateData,
  CarMaintenanceBlock,
  CarMaintenanceBlockCreateData,
  OwnerCarDocument,
  OwnerCarDocumentCreateData,
  OwnerTripSummary,
} from '../types/owner';
import type { PayoutItem, PartnerPendingPayable } from '../types/payouts';
import type { BookingDetail } from '../types/bookings';

/**
 * Fetch all vehicles owned by the authenticated owner.
 */
export async function getOwnerCars(): Promise<OwnerCarListResponse> {
  const response = await apiClient.get<OwnerCarListResponse>('/api/v1/owner/cars');
  return response.data;
}

/**
 * Register a new vehicle under the authenticated owner.
 */
export async function createOwnerCar(data: OwnerCarCreateData): Promise<OwnerCar> {
  const response = await apiClient.post<OwnerCar>('/api/v1/owner/cars', data);
  return response.data;
}

/**
 * Fetch single vehicle details for an owner car.
 */
export async function getOwnerCarById(carId: string): Promise<OwnerCar> {
  const response = await apiClient.get<OwnerCar>(`/api/v1/owner/cars/${encodeURIComponent(carId)}`);
  return response.data;
}

/**
 * Update approved fields of an owned vehicle listing.
 */
export async function updateOwnerCar(carId: string, data: OwnerCarUpdateData): Promise<OwnerCar> {
  const response = await apiClient.patch<OwnerCar>(`/api/v1/owner/cars/${encodeURIComponent(carId)}`, data);
  return response.data;
}

/**
 * Safely delete or deactivate an owned vehicle listing.
 */
export async function deleteOwnerCar(carId: string): Promise<OwnerCarDeleteResponse> {
  const response = await apiClient.delete<OwnerCarDeleteResponse>(`/api/v1/owner/cars/${encodeURIComponent(carId)}`);
  return response.data;
}

/**
 * Submit an owner vehicle for admin verification and approval.
 */
export async function submitOwnerCar(carId: string): Promise<OwnerCar> {
  const response = await apiClient.post<OwnerCar>(`/api/v1/owner/cars/${encodeURIComponent(carId)}/submit`);
  return response.data;
}

/**
 * Toggle owner vehicle availability.
 */
export async function setOwnerCarAvailability(carId: string, isAvailable: boolean): Promise<OwnerCar> {
  const response = await apiClient.patch<OwnerCar>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/availability`,
    { is_available: isAvailable }
  );
  return response.data;
}

/**
 * Fetch owner onboarding and banking profile.
 */
export async function getOwnerProfile(): Promise<OwnerProfile> {
  const response = await apiClient.get<OwnerProfile>('/api/v1/owner/profile');
  return response.data;
}

/**
 * Create owner onboarding profile.
 */
export async function createOwnerProfile(data: OwnerProfileCreateData): Promise<OwnerProfile> {
  const response = await apiClient.post<OwnerProfile>('/api/v1/owner/profile', data);
  return response.data;
}

/**
 * Update owner onboarding profile.
 */
export async function updateOwnerProfile(data: OwnerProfileUpdateData): Promise<OwnerProfile> {
  const response = await apiClient.put<OwnerProfile>('/api/v1/owner/profile', data);
  return response.data;
}

/**
 * Submit owner profile for admin verification.
 */
export async function submitOwnerProfile(): Promise<OwnerProfile> {
  const response = await apiClient.post<OwnerProfile>('/api/v1/owner/profile/submit');
  return response.data;
}

/**
 * List maintenance blocks for an owner vehicle.
 */
export async function getCarMaintenanceBlocks(carId: string): Promise<CarMaintenanceBlock[]> {
  const response = await apiClient.get<CarMaintenanceBlock[]>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/maintenance`
  );
  return response.data;
}

/**
 * Schedule a maintenance block for an owner vehicle.
 */
export async function createCarMaintenanceBlock(
  carId: string,
  data: CarMaintenanceBlockCreateData
): Promise<CarMaintenanceBlock> {
  const response = await apiClient.post<CarMaintenanceBlock>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/maintenance`,
    data
  );
  return response.data;
}

/**
 * Delete a maintenance block.
 */
export async function deleteCarMaintenanceBlock(carId: string, blockId: string): Promise<CarMaintenanceBlock> {
  const response = await apiClient.delete<CarMaintenanceBlock>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/maintenance/${encodeURIComponent(blockId)}`
  );
  return response.data;
}

/**
 * List documents for an owner vehicle.
 */
export async function getOwnerCarDocuments(carId: string): Promise<OwnerCarDocument[]> {
  const response = await apiClient.get<OwnerCarDocument[]>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/documents`
  );
  return response.data;
}

/**
 * Upload/register a document for an owner vehicle.
 */
export async function uploadOwnerCarDocument(
  carId: string,
  data: OwnerCarDocumentCreateData
): Promise<OwnerCarDocument> {
  const response = await apiClient.post<OwnerCarDocument>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/documents`,
    data
  );
  return response.data;
}

/**
 * Delete a document from an owner vehicle.
 */
export async function deleteOwnerCarDocument(carId: string, docId: string): Promise<void> {
  await apiClient.delete(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/documents/${encodeURIComponent(docId)}`
  );
}

/**
 * Fetch aggregated earnings and booking settlement breakdown for authenticated owner.
 */
export async function getOwnerEarnings(): Promise<import('../types/earnings').OwnerEarningsSummaryResponse> {
  const response = await apiClient.get<import('../types/earnings').OwnerEarningsSummaryResponse>('/api/v1/owner/earnings');
  return response.data;
}

/**
 * Fetch disbursed and pending payout items for authenticated owner.
 */
export async function getOwnerPayouts(): Promise<PayoutItem[]> {
  const response = await apiClient.get<PayoutItem[]>('/api/v1/owner/payouts');
  return response.data;
}

/**
 * Fetch pending payable balance for authenticated owner.
 */
export async function getOwnerPendingPayable(): Promise<PartnerPendingPayable> {
  const response = await apiClient.get<PartnerPendingPayable>('/api/v1/owner/payouts/pending');
  return response.data;
}

/**
 * Fetch single payout item for authenticated owner.
 */
export async function getOwnerPayoutItem(itemId: string): Promise<PayoutItem> {
  const response = await apiClient.get<PayoutItem>(`/api/v1/owner/payouts/${encodeURIComponent(itemId)}`);
  return response.data;
}

/**
 * Fetch active trips for vehicles owned by the authenticated owner.
 */
export async function getOwnerActiveTrips(): Promise<OwnerTripSummary[]> {
  const response = await apiClient.get<OwnerTripSummary[]>('/api/v1/owner/trips/active');
  return response.data;
}

/**
 * Fetch completed trips for vehicles owned by the authenticated owner.
 */
export async function getOwnerCompletedTrips(): Promise<OwnerTripSummary[]> {
  const response = await apiClient.get<OwnerTripSummary[]>('/api/v1/owner/trips/completed');
  return response.data;
}

/**
 * Fetch bookings for a specific vehicle owned by the authenticated owner.
 */
export async function getOwnerCarBookings(carId: string): Promise<BookingDetail[]> {
  const response = await apiClient.get<BookingDetail[]>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/bookings`
  );
  return response.data;
}

/**
 * Upload one or more photos for a vehicle owned by the authenticated owner.
 */
export async function uploadOwnerCarImages(carId: string, files: File[]): Promise<CarImage[]> {
  const formData = new FormData();
  for (const file of files) {
    formData.append('files', file);
  }
  const response = await apiClient.post<CarImage[]>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/images`,
    formData,
    {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    }
  );
  return response.data;
}

/**
 * Retrieve all photos for an owned vehicle.
 */
export async function getOwnerCarImages(carId: string): Promise<CarImage[]> {
  const response = await apiClient.get<CarImage[]>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/images`
  );
  return response.data;
}

/**
 * Designate an image as the primary cover photo for the vehicle.
 */
export async function setPrimaryOwnerCarImage(carId: string, imageId: string): Promise<CarImage> {
  const response = await apiClient.put<CarImage>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/images/${encodeURIComponent(imageId)}/primary`
  );
  return response.data;
}

/**
 * Delete a vehicle photo from database and storage.
 */
export async function deleteOwnerCarImage(carId: string, imageId: string): Promise<CarImageDeleteResponse> {
  const response = await apiClient.delete<CarImageDeleteResponse>(
    `/api/v1/owner/cars/${encodeURIComponent(carId)}/images/${encodeURIComponent(imageId)}`
  );
  return response.data;
}
