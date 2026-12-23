import apiClient from './client';
import type {
  AuthResponse,
  DevEmailItem,
  GenericAuthMessage,
  LoginCredentials,
  RegisterData,
  User,
} from '../types/auth';

export async function login(credentials: LoginCredentials): Promise<AuthResponse> {
  const response = await apiClient.post<AuthResponse>('/api/v1/auth/login', credentials);
  return response.data;
}

export async function register(data: RegisterData): Promise<AuthResponse> {
  const response = await apiClient.post<AuthResponse>('/api/v1/auth/register', data);
  return response.data;
}

export async function getCurrentUser(): Promise<User> {
  const response = await apiClient.get<User>('/api/v1/auth/me');
  return response.data;
}

export async function switchRole(role: string): Promise<AuthResponse> {
  const response = await apiClient.post<AuthResponse>('/api/v1/auth/switch-role', { role });
  return response.data;
}

export async function verifyEmailToken(token: string): Promise<GenericAuthMessage> {
  const response = await apiClient.post<GenericAuthMessage>('/api/v1/auth/verify-email', { token });
  return response.data;
}

export async function resendVerificationEmail(email: string): Promise<GenericAuthMessage> {
  const response = await apiClient.post<GenericAuthMessage>('/api/v1/auth/resend-verification', { email });
  return response.data;
}

export async function forgotPassword(email: string): Promise<GenericAuthMessage> {
  const response = await apiClient.post<GenericAuthMessage>('/api/v1/auth/forgot-password', { email });
  return response.data;
}

export async function resetPassword(token: string, newPassword: string): Promise<GenericAuthMessage> {
  const response = await apiClient.post<GenericAuthMessage>('/api/v1/auth/reset-password', {
    token,
    new_password: newPassword,
  });
  return response.data;
}

export async function changePassword(
  currentPassword: string,
  newPassword: string
): Promise<GenericAuthMessage> {
  const response = await apiClient.post<GenericAuthMessage>('/api/v1/auth/change-password', {
    current_password: currentPassword,
    new_password: newPassword,
  });
  return response.data;
}

export async function requestEmailOtp(email: string, role?: string): Promise<GenericAuthMessage> {
  const response = await apiClient.post<GenericAuthMessage>('/api/v1/auth/otp/request', {
    email,
    role: role || undefined,
  });
  return response.data;
}

export async function verifyEmailOtp(
  email: string,
  otp: string,
  role?: string
): Promise<AuthResponse> {
  const response = await apiClient.post<AuthResponse>('/api/v1/auth/otp/verify', {
    email,
    otp,
    role: role || undefined,
  });
  return response.data;
}

export async function getDevEmails(recipient?: string): Promise<DevEmailItem[]> {
  const q = recipient?.trim() ? `?recipient=${encodeURIComponent(recipient.trim())}` : '';
  const response = await apiClient.get<DevEmailItem[]>(`/api/v1/auth/dev-emails${q}`);
  return response.data;
}

export async function requestEmailAccessLink(email: string): Promise<GenericAuthMessage> {
  const response = await apiClient.post<GenericAuthMessage>('/api/v1/auth/email-link/request', {
    email,
  });
  return response.data;
}

export async function verifyEmailAccessLink(token: string): Promise<AuthResponse> {
  const response = await apiClient.post<AuthResponse>('/api/v1/auth/email-link/verify', {
    token,
  });
  return response.data;
}
