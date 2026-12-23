import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import { getApiBaseUrl } from '../utils/imageUrl';
import { generateRequestId } from '../utils/requestId';
import type { HealthResponse } from '../types';

const API_BASE_URL = getApiBaseUrl();

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
    Accept: 'application/json',
  },
  timeout: 10000,
});

// Request interceptor: Attach request ID and auth token if available
apiClient.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => {
    if (!config.headers['X-Request-ID']) {
      config.headers['X-Request-ID'] = generateRequestId();
    }

    const token = localStorage.getItem('gocars_token');
    if (token && !config.headers['Authorization']) {
      config.headers['Authorization'] = `Bearer ${token}`;
    }

    return config;
  },
  (error: AxiosError) => Promise.reject(error)
);

export class ApiError extends Error {
  status?: number;
  errorCode?: string;
  response?: AxiosError['response'];
  details?: any;

  constructor(
    message: string,
    status?: number,
    errorCode?: string,
    response?: AxiosError['response'],
    details?: any
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.errorCode = errorCode;
    this.response = response;
    this.details = details;
  }
}

// Response interceptor: Extract message from backend error responses
apiClient.interceptors.response.use(
  (response) => response,
  (error: AxiosError<{ message?: string; detail?: any; details?: any; error_code?: string }>) => {
    let errorMsg =
      error.response?.data?.message ||
      (typeof error.response?.data?.detail === 'string' ? error.response?.data?.detail : '') ||
      '';

    if (!errorMsg && Array.isArray(error.response?.data?.details)) {
      errorMsg = (error.response.data.details as Array<{ loc?: string[]; msg?: string }>)
        .map((d) => `${d.loc ? d.loc.filter((l) => l !== 'body').join('.') + ': ' : ''}${d.msg}`)
        .join('; ');
    } else if (!errorMsg && Array.isArray(error.response?.data?.detail)) {
      errorMsg = (error.response.data.detail as Array<{ loc?: string[]; msg?: string }>)
        .map((d) => `${d.loc ? d.loc.filter((l) => l !== 'body').join('.') + ': ' : ''}${d.msg}`)
        .join('; ');
    }

    if (!errorMsg) {
      errorMsg = error.message || 'An unexpected network error occurred';
    }

    const status = error.response?.status;
    if (status === 401) {
      // Clear token on 401 authentication failure
      localStorage.removeItem('gocars_token');
    }

    return Promise.reject(
      new ApiError(
        errorMsg,
        status,
        error.response?.data?.error_code,
        error.response,
        error.response?.data?.details || error.response?.data?.detail
      )
    );
  }
);

// Health check API
export async function getHealth(): Promise<HealthResponse> {
  const response = await apiClient.get<HealthResponse>('/health');
  return response.data;
}

export default apiClient;
