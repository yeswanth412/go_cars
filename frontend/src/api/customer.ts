import { apiClient } from './client';
import type {
  CustomerProfile,
  CustomerProfileUpdateData,
  CustomerDriverListResponse,
  CustomerTripDetail,
  SupportTicket,
  SupportMessage,
  SupportTicketCreateData,
  SupportMessageCreateData,
  SupportTicketListResponse,
} from '../types/customer';
import type {
  CustomerVerification,
  CustomerVerificationSubmitData,
  OnboardingStatus,
} from '../types/verification';
import type { BookingListResponse, BookingDetail } from '../types/bookings';

export async function getCustomerVerification(): Promise<CustomerVerification | null> {
  const response = await apiClient.get<CustomerVerification | null>('/api/v1/customer/verification');
  return response.data;
}

export async function submitCustomerVerification(
  data: CustomerVerificationSubmitData
): Promise<CustomerVerification> {
  const response = await apiClient.post<CustomerVerification>('/api/v1/customer/verification', data);
  return response.data;
}

export async function getCustomerOnboardingStatus(): Promise<OnboardingStatus> {
  const response = await apiClient.get<OnboardingStatus>('/api/v1/customer/onboarding-status');
  return response.data;
}

export async function getCustomerProfile(): Promise<CustomerProfile> {
  const response = await apiClient.get<CustomerProfile>('/api/v1/customer/profile');
  return response.data;
}

export async function updateCustomerProfile(data: CustomerProfileUpdateData): Promise<CustomerProfile> {
  const response = await apiClient.patch<CustomerProfile>('/api/v1/customer/profile', data);
  return response.data;
}

export async function getAvailableDrivers(params?: {
  min_experience_years?: number;
  min_rating?: number;
  start_time?: string;
  end_time?: string;
  limit?: number;
  offset?: number;
}): Promise<CustomerDriverListResponse> {
  const response = await apiClient.get<CustomerDriverListResponse>('/api/v1/customer/drivers', {
    params,
  });
  return response.data;
}

export async function getCustomerBookings(
  status_filter?: string,
  limit = 20,
  offset = 0
): Promise<BookingListResponse> {
  const response = await apiClient.get<BookingListResponse>('/api/v1/customer/bookings', {
    params: {
      status_filter: status_filter || undefined,
      limit,
      offset,
    },
  });
  return response.data;
}

export async function getCustomerBookingDetail(bookingId: string): Promise<BookingDetail> {
  const response = await apiClient.get<BookingDetail>(`/api/v1/customer/bookings/${encodeURIComponent(bookingId)}`);
  return response.data;
}

export async function getCustomerBookingTrip(bookingId: string): Promise<CustomerTripDetail> {
  const response = await apiClient.get<CustomerTripDetail>(
    `/api/v1/customer/bookings/${encodeURIComponent(bookingId)}/trip`
  );
  return response.data;
}

export async function createSupportTicket(data: SupportTicketCreateData): Promise<SupportTicket> {
  const response = await apiClient.post<SupportTicket>('/api/v1/customer/support-tickets', data);
  return response.data;
}

export async function getCustomerSupportTickets(
  status_filter?: string,
  limit = 20,
  offset = 0
): Promise<SupportTicketListResponse> {
  const response = await apiClient.get<SupportTicketListResponse>('/api/v1/customer/support-tickets', {
    params: {
      status_filter: status_filter || undefined,
      limit,
      offset,
    },
  });
  return response.data;
}

export async function getCustomerSupportTicket(ticketId: string): Promise<SupportTicket> {
  const response = await apiClient.get<SupportTicket>(
    `/api/v1/customer/support-tickets/${encodeURIComponent(ticketId)}`
  );
  return response.data;
}

export async function addSupportTicketMessage(
  ticketId: string,
  data: SupportMessageCreateData
): Promise<SupportMessage> {
  const response = await apiClient.post<SupportMessage>(
    `/api/v1/customer/support-tickets/${encodeURIComponent(ticketId)}/messages`,
    data
  );
  return response.data;
}
