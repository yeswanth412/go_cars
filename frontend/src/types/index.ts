export interface HealthResponse {
  status: string;
  message: string;
}

export interface ApiError {
  success: boolean;
  error_code: string;
  message: string;
  details?: unknown;
  request_id?: string;
}

export * from './pricing';
export * from './payments';
export * from './trips';
