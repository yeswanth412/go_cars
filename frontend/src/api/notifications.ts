import { apiClient } from './client';
import type { NotificationItem, NotificationListResponse } from '../types/notifications';

export async function getMyNotifications(limit = 50, offset = 0): Promise<NotificationListResponse> {
  const response = await apiClient.get<NotificationListResponse>('/api/v1/notifications/me', {
    params: { limit, offset },
  });
  return response.data;
}

export async function getAdminNotifications(params?: {
  status_filter?: string;
  event_type?: string;
  channel?: string;
  limit?: number;
  offset?: number;
}): Promise<NotificationListResponse> {
  const response = await apiClient.get<NotificationListResponse>('/api/v1/admin/notifications', {
    params,
  });
  return response.data;
}

export async function retryAdminNotification(notificationId: string): Promise<NotificationItem> {
  const response = await apiClient.post<NotificationItem>(
    `/api/v1/admin/notifications/${encodeURIComponent(notificationId)}/retry`
  );
  return response.data;
}
