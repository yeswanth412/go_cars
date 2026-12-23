import type { OnboardingStatus } from './verification';

export interface User {
  id: number;
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  role: 'CUSTOMER' | 'OWNER' | 'CAR_OWNER' | 'DRIVER' | 'ADMIN' | string;
  is_active: boolean;
  email_verified?: boolean;
  allowed_roles?: string[];
  onboarding_status?: OnboardingStatus | null;
}

export interface LoginCredentials {
  email: string;
  password: string;
}

export interface RegisterData {
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  password: string;
  role?: string;
  license_number?: string;
  license_expiry_date?: string;
  experience_years?: number;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface GenericAuthMessage {
  status: string;
  message: string;
}

export interface DevEmailItem {
  id: string;
  recipient_email: string;
  sender_email: string;
  purpose: string;
  subject: string;
  text_body: string;
  html_body: string;
  delivery_mode: string;
  status: string;
  provider_message_id?: string | null;
  error_message?: string | null;
  created_at: string;
}

export interface AuthContextType {
  user: User | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  login: (credentials: LoginCredentials) => Promise<User>;
  loginWithOtp: (email: string, otp: string, role?: string) => Promise<User>;
  loginWithEmailLink: (token: string) => Promise<User>;
  register: (data: RegisterData) => Promise<User>;
  switchRole: (role: string) => Promise<User>;
  logout: () => void;
  refreshUser: () => Promise<User | null>;
}
