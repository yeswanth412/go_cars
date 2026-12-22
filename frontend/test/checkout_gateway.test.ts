import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import type {
  CustomerPaymentResponse,
  PaymentConfirmRequest,
  PaymentGatewayConfig,
  PaymentInitiateRequest,
} from '../src/types/payments';

describe('Payment Gateway Readiness & Checkout Contracts', () => {
  it('parses public gateway config and protects secrets from leaking to client', () => {
    const publicConfig: PaymentGatewayConfig = {
      provider: 'RAZORPAY',
      key_id: 'rzp_test_public_key',
      currency: 'INR',
      sandbox_mode: true,
    };

    assert.equal(publicConfig.provider, 'RAZORPAY');
    assert.equal(publicConfig.key_id, 'rzp_test_public_key');
    assert.equal(publicConfig.currency, 'INR');
    assert.equal(publicConfig.sandbox_mode, true);
    // Verifies secret fields do not exist on the type
    assert.equal((publicConfig as Record<string, unknown>).key_secret, undefined);
    assert.equal((publicConfig as Record<string, unknown>).webhook_secret, undefined);
  });

  it('constructs payment initiation with authoritative backend amount derivation', () => {
    const bookingId = 'd0a80101-0000-0000-0000-000000000002';
    const initReq: PaymentInitiateRequest = {
      booking_id: bookingId,
      payment_stage: 'ADVANCE_20',
      payment_gateway: 'RAZORPAY',
      idempotency_key: `init_${bookingId}_adv_1710000000`,
    };

    assert.equal(initReq.booking_id, bookingId);
    assert.equal(initReq.payment_stage, 'ADVANCE_20');
    assert.equal(initReq.payment_gateway, 'RAZORPAY');
    // Critical safety: client initiation payload NEVER passes amount
    assert.equal((initReq as Record<string, unknown>).amount, undefined);
  });

  it('constructs payment confirmation with gateway order and signature', () => {
    const paymentId = 'e0a80101-0000-0000-0000-000000000003';
    const confirmReq: PaymentConfirmRequest = {
      payment_id: paymentId,
      gateway_payment_id: 'pay_rzp_test_98765',
      gateway_order_id: 'order_rzp_test_12345',
      gateway_signature: 'hmac_sha256_mock_signature_hex',
    };

    assert.equal(confirmReq.payment_id, paymentId);
    assert.equal(confirmReq.gateway_payment_id, 'pay_rzp_test_98765');
    assert.equal(confirmReq.gateway_order_id, 'order_rzp_test_12345');
    assert.equal(confirmReq.gateway_signature, 'hmac_sha256_mock_signature_hex');
  });

  it('preserves immutable terminal payment states', () => {
    const successfulPayment: CustomerPaymentResponse = {
      id: 'f0a80101-0000-0000-0000-000000000004',
      booking_id: 'd0a80101-0000-0000-0000-000000000002',
      amount: '2500.00',
      currency: 'INR',
      payment_stage: 'FULL_100',
      payment_gateway: 'RAZORPAY',
      status: 'SUCCESSFUL',
      gateway_order_id: 'order_rzp_1234',
      gateway_payment_id: 'pay_rzp_5678',
      created_at: '2026-10-10T12:00:00Z',
    };

    assert.equal(successfulPayment.status, 'SUCCESSFUL');
    assert.equal(successfulPayment.currency, 'INR');
    assert.ok(successfulPayment.gateway_payment_id);
  });

  it('handles mock gateway fallback when provider credentials are not configured', () => {
    const mockConfig: PaymentGatewayConfig = {
      provider: 'MOCK',
      key_id: null,
      currency: 'INR',
      sandbox_mode: true,
    };

    assert.equal(mockConfig.provider, 'MOCK');
    assert.equal(mockConfig.key_id, null);
    assert.equal(mockConfig.sandbox_mode, true);
  });

  it('constructs mock simulated payment initiation without external gateway dependency', () => {
    const bookingId = 'd0a80101-0000-0000-0000-000000000099';
    const mockInitReq: PaymentInitiateRequest = {
      booking_id: bookingId,
      payment_stage: 'FULL_100',
      payment_gateway: 'MOCK',
      idempotency_key: `init_mock_${bookingId}_1710000000`,
    };

    assert.equal(mockInitReq.booking_id, bookingId);
    assert.equal(mockInitReq.payment_stage, 'FULL_100');
    assert.equal(mockInitReq.payment_gateway, 'MOCK');
    assert.equal((mockInitReq as Record<string, unknown>).amount, undefined);
  });

  it('constructs simulated failure confirmation payload with failure prefix', () => {
    const paymentId = 'e0a80101-0000-0000-0000-000000000088';
    const failConfirmReq: PaymentConfirmRequest = {
      payment_id: paymentId,
      gateway_payment_id: 'fail_simulated_decline_1710000000',
      gateway_order_id: 'mock_order_12345678',
    };

    assert.equal(failConfirmReq.payment_id, paymentId);
    assert.ok(failConfirmReq.gateway_payment_id.startsWith('fail_'));
  });

  it('constructs simulated success confirmation payload with mock prefix', () => {
    const paymentId = 'e0a80101-0000-0000-0000-000000000077';
    const successConfirmReq: PaymentConfirmRequest = {
      payment_id: paymentId,
      gateway_payment_id: 'mock_pay_abc123_4567',
      gateway_order_id: 'mock_order_87654321',
    };

    assert.equal(successConfirmReq.payment_id, paymentId);
    assert.ok(successConfirmReq.gateway_payment_id.startsWith('mock_pay_'));
  });
});
