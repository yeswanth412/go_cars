import { apiClient } from './client';
import type {
  CarAvailabilityResponse,
  CarDetail,
  CarFilterParams,
  CarImage,
  CarListResponse,
} from '../types/cars';

/**
 * Fetch active car catalog listings with optional filters and pagination.
 */
export async function getCars(params?: CarFilterParams): Promise<CarListResponse> {
  const queryParams = new URLSearchParams();

  if (params?.location_city?.trim()) {
    queryParams.append('location_city', params.location_city.trim());
  }
  if (params?.category?.trim()) {
    queryParams.append('category', params.category.trim());
  }
  if (params?.fuel_type?.trim()) {
    queryParams.append('fuel_type', params.fuel_type.trim());
  }
  if (params?.transmission?.trim()) {
    queryParams.append('transmission', params.transmission.trim());
  }
  if (params?.seating_capacity) {
    queryParams.append('seating_capacity', params.seating_capacity.toString());
  }
  if (params?.make?.trim()) {
    queryParams.append('make', params.make.trim());
  }
  if (params?.max_daily_rate !== undefined && params.max_daily_rate > 0) {
    queryParams.append('max_daily_rate', params.max_daily_rate.toString());
  }
  if (params?.limit !== undefined) {
    queryParams.append('limit', params.limit.toString());
  }
  if (params?.offset !== undefined) {
    queryParams.append('offset', params.offset.toString());
  }

  const queryString = queryParams.toString();
  const url = queryString ? `/api/v1/cars?${queryString}` : '/api/v1/cars';
  const response = await apiClient.get<CarListResponse>(url);
  return response.data;
}

/**
 * Fetch detailed customer-safe information for a specific vehicle.
 */
export async function getCarById(carId: string): Promise<CarDetail> {
  const response = await apiClient.get<CarDetail>(`/api/v1/cars/${encodeURIComponent(carId)}`);
  return response.data;
}

/**
 * Query vehicle availability for a specific requested interval [startTime, endTime).
 */
export async function checkCarAvailability(
  carId: string,
  startTime: string,
  endTime: string
): Promise<CarAvailabilityResponse> {
  const params = new URLSearchParams({
    start_time: startTime,
    end_time: endTime,
  });

  const response = await apiClient.get<CarAvailabilityResponse>(
    `/api/v1/cars/${encodeURIComponent(carId)}/availability?${params.toString()}`
  );
  return response.data;
}

/**
 * Fetch public image gallery for an active vehicle.
 */
export async function getCarImages(carId: string): Promise<CarImage[]> {
  const response = await apiClient.get<CarImage[]>(`/api/v1/cars/${encodeURIComponent(carId)}/images`);
  return response.data;
}

