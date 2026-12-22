export interface NotificationItem {
  id: string;
  user_id: number;
  event_type: string;
  channel: 'EMAIL' | 'SMS' | string;
  recipient: string;
  subject: string | null;
  message: string;
  status: 'PENDING' | 'SENT' | 'FAILED' | string;
  provider_name: string | null;
  provider_message_id: string | null;
  retry_count: number;
  last_error: string | null;
  idempotency_key: string;
  created_at: string;
  sent_at: string | null;
}

export interface NotificationListResponse {
  items: NotificationItem[];
  total: number;
  limit: number;
  offset: number;
}
