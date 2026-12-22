export type PaymentStage = 'ADVANCE_20' | 'FULL_100' | 'REMAINING' | 'SECURITY_DEPOSIT' | 'POST_TRIP';

export type PaymentGateway = 'MOCK' | 'RAZORPAY' | 'STRIPE';

export type PaymentMethodType =
  | 'DEMO_CARD'
  | 'DEMO_UPI'
  | 'DEMO_WALLET'
  | 'CARD'
  | 'UPI'
  | 'NETBANKING';

export type DemoPaymentOutcomeType = 'SUCCESS' | 'FAILED' | 'CANCELLED' | 'PENDING';

export type PaymentStatus = 'PENDING' | 'SUCCESSFUL' | 'FAILED' | 'CANCELLED';

export interface PaymentInitiateRequest {
  booking_id: string;
  payment_stage: PaymentStage;
  payment_gateway: PaymentGateway;
  payment_method?: PaymentMethodType;
  idempotency_key: string;
}

export interface PaymentConfirmRequest {
  payment_id: string;
  gateway_payment_id: string;
  gateway_order_id?: string | null;
  gateway_signature?: string | null;
}

export interface DemoPaymentOutcomeRequest {
  outcome: DemoPaymentOutcomeType;
  payment_method?: PaymentMethodType;
  failure_reason?: string;
  idempotency_key?: string;
}

export interface PaymentGatewayConfig {
  provider: string;
  key_id?: string | null;
  currency: string;
  sandbox_mode: boolean;
}

export interface CustomerPaymentResponse {
  id: string;
  booking_id: string;
  amount: string;
  currency: string;
  payment_stage: PaymentStage;
  payment_gateway: PaymentGateway;
  payment_method?: string | null;
  status: PaymentStatus;
  failure_reason?: string | null;
  gateway_order_id?: string | null;
  gateway_payment_id?: string | null;
  created_at: string;
  updated_at?: string | null;
}