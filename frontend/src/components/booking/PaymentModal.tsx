import React, { useEffect, useRef, useState } from 'react';
import type {
  CustomerPaymentResponse,
  DemoPaymentOutcomeType,
  PaymentGateway,
  PaymentGatewayConfig,
  PaymentMethodType,
  PaymentStage,
} from '../../types/payments';
import {
  getPaymentConfig,
  initiatePayment,
  simulateDemoPaymentOutcome,
} from '../../api/payments';
import { generateIdempotencyKey } from '../../utils/requestId';
import Button from '../common/Button';
import ErrorAlert from '../common/ErrorAlert';

interface PaymentModalProps {
  isOpen: boolean;
  onClose: () => void;
  bookingId: string;
  carMake: string;
  carModel: string;
  customerObligation: string | number;
  amountPaid: string | number;
  amountDue: string | number;
  amountRefunded?: string | number;
  defaultPaymentStage?: PaymentStage;
  onPaymentSuccess: (confirmedPayment: CustomerPaymentResponse) => void;
  onPaymentAttemptUpdated?: () => void;
}

type ModalStep =
  | 'SELECT_STAGE'
  | 'AUTHORIZE_GATEWAY'
  | 'OUTCOME_RESULT';

export const PaymentModal: React.FC<PaymentModalProps> = ({
  isOpen,
  onClose,
  bookingId,
  carMake,
  carModel,
  customerObligation,
  amountPaid,
  amountDue,
  amountRefunded = 0,
  defaultPaymentStage = 'FULL_100',
  onPaymentSuccess,
  onPaymentAttemptUpdated,
}) => {
  const numObligation = typeof customerObligation === 'string' ? parseFloat(customerObligation) : customerObligation;
  const numPaid = typeof amountPaid === 'string' ? parseFloat(amountPaid) : amountPaid;
  const numDue = typeof amountDue === 'string' ? parseFloat(amountDue) : amountDue;
  const numRefunded = typeof amountRefunded === 'string' ? parseFloat(amountRefunded) : amountRefunded;

  const [step, setStep] = useState<ModalStep>('SELECT_STAGE');
  const [stage, setStage] = useState<PaymentStage>(() => {
    if (defaultPaymentStage === 'POST_TRIP') return 'POST_TRIP';
    if (numPaid > 0) return 'REMAINING';
    return defaultPaymentStage;
  });
  const derivedStage: PaymentStage =
    defaultPaymentStage === 'POST_TRIP'
      ? 'POST_TRIP'
      : numPaid > 0
      ? 'REMAINING'
      : defaultPaymentStage;
  const derivedStageRef = useRef<PaymentStage>(derivedStage);
  derivedStageRef.current = derivedStage;
  const [gateway] = useState<PaymentGateway>('MOCK');
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethodType>('DEMO_CARD');
  const [simulatedOutcome, setSimulatedOutcome] = useState<DemoPaymentOutcomeType>('SUCCESS');
  const [customFailureReason, setCustomFailureReason] = useState<string>(
    'Demo bank declined authorization (simulated insufficient limit).'
  );

  // Non-sensitive demo placeholder state (never real credentials, never transmitted)
  const [demoUpiHandle, setDemoUpiHandle] = useState<string>('demo.customer@mockupi');
  const [demoWalletProvider, setDemoWalletProvider] = useState<string>('GoPay Demo Wallet');

  const [pendingPayment, setPendingPayment] = useState<CustomerPaymentResponse | null>(null);
  const [resultPayment, setResultPayment] = useState<CustomerPaymentResponse | null>(null);
  const [gatewayConfig, setGatewayConfig] = useState<PaymentGatewayConfig | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (isOpen) {
      setStep('SELECT_STAGE');
      setStage(derivedStageRef.current);
      setPendingPayment(null);
      setResultPayment(null);
      setError(null);
      getPaymentConfig()
        .then((cfg) => setGatewayConfig(cfg))
        .catch(() => {});
    }
    // Reset wizard only when modal opens or booking changes; background numPaid updates must not wipe AUTHORIZE_GATEWAY / OUTCOME_RESULT.
  }, [isOpen, bookingId]);

  if (!isOpen) return null;

  const formatCurrency = (val: number | string) => {
    const n = typeof val === 'string' ? parseFloat(val) : val;
    return `₹${(isNaN(n) ? 0 : n).toLocaleString('en-IN', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  };

  const formatTimestamp = (iso?: string | null) => {
    if (!iso) return 'Just now';
    try {
      return new Date(iso).toLocaleString('en-IN', {
        dateStyle: 'medium',
        timeStyle: 'short',
      });
    } catch {
      return iso;
    }
  };

  const handleInitiatePayment = async () => {
    setLoading(true);
    setError(null);
    try {
      const idempotencyKey = generateIdempotencyKey('demo_init');
      const res = await initiatePayment({
        booking_id: bookingId,
        payment_stage: stage,
        payment_gateway: gateway,
        payment_method: paymentMethod,
        idempotency_key: idempotencyKey,
      });
      setPendingPayment(res);
      setStep('AUTHORIZE_GATEWAY');
      if (onPaymentAttemptUpdated) onPaymentAttemptUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to initiate demo payment intent.');
    } finally {
      setLoading(false);
    }
  };

  const handleProcessDemoOutcome = async () => {
    if (!pendingPayment) return;
    setLoading(true);
    setError(null);
    try {
      const outcomeIdemKey = generateIdempotencyKey(`demo_${simulatedOutcome.toLowerCase()}`);
      const res = await simulateDemoPaymentOutcome(pendingPayment.id, {
        outcome: simulatedOutcome,
        payment_method: paymentMethod,
        failure_reason:
          simulatedOutcome === 'FAILED'
            ? customFailureReason
            : simulatedOutcome === 'CANCELLED'
            ? 'Customer cancelled demo payment during authorization step.'
            : simulatedOutcome === 'PENDING'
            ? 'Demo payment awaiting asynchronous confirmation.'
            : undefined,
        idempotency_key: outcomeIdemKey,
      });
      setResultPayment(res);
      setStep('OUTCOME_RESULT');
      if (onPaymentAttemptUpdated) onPaymentAttemptUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to process demo payment simulation.');
    } finally {
      setLoading(false);
    }
  };

  const handleResetForNewAttempt = () => {
    setPendingPayment(null);
    setResultPayment(null);
    setSimulatedOutcome('SUCCESS');
    setError(null);
    setStep('SELECT_STAGE');
  };

  const handleFinish = () => {
    if (resultPayment && resultPayment.status === 'SUCCESSFUL') {
      onPaymentSuccess(resultPayment);
    } else if (onPaymentAttemptUpdated) {
      onPaymentAttemptUpdated();
    }
    onClose();
  };

  const refundStatusLabel =
    numRefunded > 0
      ? `Refunded (${formatCurrency(numRefunded)})`
      : 'None (Not Refunded)';

  return (
    <div className="modal-backdrop" style={{ zIndex: 1100 }} role="dialog" aria-modal="true" aria-label="Demo Payment Checkout">
      <div
        className="modal-card"
        style={{
          maxWidth: '580px',
          width: '94vw',
          maxHeight: '90vh',
          overflowY: 'auto',
          padding: '1.75rem',
          borderRadius: '16px',
          background: '#ffffff',
          boxShadow: '0 25px 60px -15px rgba(0, 0, 0, 0.35)',
          border: '1px solid #e2e8f0',
        }}
      >
        {/* Prominent Demo Payment Notice */}
        <div
          style={{
            backgroundColor: '#fef3c7',
            border: '1.5px solid #f59e0b',
            color: '#92400e',
            borderRadius: '10px',
            padding: '0.7rem 0.9rem',
            marginBottom: '1rem',
            fontSize: '0.82rem',
            display: 'flex',
            alignItems: 'flex-start',
            gap: '0.55rem',
          }}
        >
          <span style={{ fontSize: '1.05rem' }} aria-hidden="true">🧪</span>
          <div>
            <strong>DEMO PAYMENT MODULE — No real money or real card credentials used.</strong>
            <div style={{ fontSize: '0.75rem', color: '#92400e', marginTop: '0.15rem' }}>
              Provider: {gatewayConfig?.provider || 'MOCK'} • Server-derived booking amounts with full DB &amp; double-entry GL tracking.
            </div>
          </div>
        </div>

        {/* Header */}
        <div
          className="modal-header"
          style={{ marginBottom: '1rem', borderBottom: '1px solid #f1f5f9', paddingBottom: '0.75rem' }}
        >
          <div>
            <h3 style={{ fontSize: '1.2rem', fontWeight: 800, color: '#0f172a', margin: 0 }}>
              Demo Payment Checkout
            </h3>
            <p style={{ margin: '0.2rem 0 0', fontSize: '0.82rem', color: '#64748b' }}>
              Booking Ref: #{bookingId.slice(0, 8).toUpperCase()} • {carMake} {carModel}
            </p>
          </div>
          <button
            type="button"
            className="modal-close-btn"
            onClick={handleFinish}
            disabled={loading}
            aria-label="Close demo checkout modal"
            style={{
              fontSize: '1.25rem',
              color: '#64748b',
              background: 'transparent',
              border: 'none',
              cursor: 'pointer',
            }}
          >
            ✕
          </button>
        </div>

        {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

        {/* STEP 1: Select Stage & Demo Payment Method */}
        {step === 'SELECT_STAGE' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1.1rem' }}>
            <div
              style={{
                backgroundColor: '#f8fafc',
                border: '1px solid #e2e8f0',
                borderRadius: '10px',
                padding: '0.9rem 1rem',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
              }}
            >
              <div>
                <div style={{ fontSize: '0.75rem', color: '#64748b', fontWeight: 700, textTransform: 'uppercase' }}>
                  Total Obligation
                </div>
                <div style={{ fontSize: '1.2rem', fontWeight: 800, color: '#0f172a' }}>
                  {formatCurrency(numObligation)}
                </div>
              </div>
              <div style={{ textAlign: 'right' }}>
                <div style={{ fontSize: '0.75rem', color: '#64748b', fontWeight: 700, textTransform: 'uppercase' }}>
                  Balance Due Now
                </div>
                <div style={{ fontSize: '1.2rem', fontWeight: 800, color: '#dc2626' }}>
                  {formatCurrency(numDue)}
                </div>
              </div>
            </div>

            {/* Stage Selector */}
            <div>
              <label style={{ display: 'block', fontSize: '0.85rem', fontWeight: 700, color: '#334155', marginBottom: '0.45rem' }}>
                1. Payment Schedule Stage
              </label>
              <div style={{ display: 'grid', gridTemplateColumns: numPaid === 0 ? '1fr 1fr' : '1fr', gap: '0.6rem' }}>
                {numPaid === 0 ? (
                  <>
                    <button
                      type="button"
                      onClick={() => setStage('FULL_100')}
                      className={`btn btn-sm ${stage === 'FULL_100' ? 'btn-primary' : 'btn-outline'}`}
                    >
                      Full 100% ({formatCurrency(numObligation)})
                    </button>
                    <button
                      type="button"
                      onClick={() => setStage('ADVANCE_20')}
                      className={`btn btn-sm ${stage === 'ADVANCE_20' ? 'btn-primary' : 'btn-outline'}`}
                    >
                      20% Advance Deposit
                    </button>
                  </>
                ) : (
                  <button type="button" className="btn btn-sm btn-primary" disabled>
                    {stage === 'POST_TRIP'
                      ? `Post-Trip Excess Charges Due (${formatCurrency(numDue)})`
                      : `Remaining Balance (${formatCurrency(numDue)})`}
                  </button>
                )}
              </div>
            </div>

            {/* Demo Method Selector */}
            <div>
              <label style={{ display: 'block', fontSize: '0.85rem', fontWeight: 700, color: '#334155', marginBottom: '0.45rem' }}>
                2. Demo Payment Method
              </label>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '0.5rem' }}>
                {(
                  [
                    { id: 'DEMO_CARD', label: 'Demo Card' },
                    { id: 'DEMO_UPI', label: 'Demo UPI' },
                    { id: 'DEMO_WALLET', label: 'Demo Wallet' },
                  ] as const
                ).map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => setPaymentMethod(m.id)}
                    className={`btn btn-sm ${paymentMethod === m.id ? 'btn-primary' : 'btn-outline'}`}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
            </div>

            <Button
              type="button"
              variant="primary"
              size="lg"
              onClick={handleInitiatePayment}
              disabled={loading}
              style={{ width: '100%' }}
            >
              {loading ? 'Creating Demo Payment Order...' : 'Proceed to Demo Gateway Authorization →'}
            </Button>
          </div>
        )}

        {/* STEP 2: Simulated Demo Gateway */}
        {step === 'AUTHORIZE_GATEWAY' && pendingPayment && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <div
              style={{
                backgroundColor: '#f8fafc',
                border: '1px solid #cbd5e1',
                borderRadius: '10px',
                padding: '0.9rem 1rem',
                fontSize: '0.84rem',
                display: 'flex',
                flexDirection: 'column',
                gap: '0.35rem',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Payment Reference:</span>
                <strong style={{ fontFamily: 'monospace' }}>{pendingPayment.id.slice(0, 12).toUpperCase()}</strong>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Order ID:</span>
                <span style={{ fontFamily: 'monospace' }}>{pendingPayment.gateway_order_id}</span>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Authoritative Amount:</span>
                <strong style={{ color: '#0f172a', fontSize: '0.95rem' }}>{formatCurrency(pendingPayment.amount)}</strong>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Selected Method:</span>
                <strong>{paymentMethod} (DEMO)</strong>
              </div>
            </div>

            {/* Simulated Demo Input Box (No real card fields) */}
            <div
              style={{
                padding: '0.85rem 1rem',
                border: '1px dashed #94a3b8',
                borderRadius: '10px',
                backgroundColor: '#ffffff',
                fontSize: '0.82rem',
              }}
            >
              {paymentMethod === 'DEMO_CARD' && (
                <div>
                  <div style={{ fontWeight: 700, marginBottom: '0.35rem' }}>Simulated Demo Card Details</div>
                  <div style={{ color: '#475569' }}>
                    Test Card: <code>•••• •••• •••• 4242</code> (Simulated Visa Sandbox — no real PAN stored)
                  </div>
                </div>
              )}
              {paymentMethod === 'DEMO_UPI' && (
                <div className="form-group" style={{ margin: 0 }}>
                  <label htmlFor="demo-upi-id" className="form-label" style={{ fontSize: '0.8rem' }}>
                    Simulated Demo UPI ID
                  </label>
                  <input
                    id="demo-upi-id"
                    type="text"
                    className="form-input"
                    value={demoUpiHandle}
                    onChange={(e) => setDemoUpiHandle(e.target.value)}
                  />
                </div>
              )}
              {paymentMethod === 'DEMO_WALLET' && (
                <div className="form-group" style={{ margin: 0 }}>
                  <label htmlFor="demo-wallet-select" className="form-label" style={{ fontSize: '0.8rem' }}>
                    Select Demo Wallet
                  </label>
                  <select
                    id="demo-wallet-select"
                    className="form-input"
                    value={demoWalletProvider}
                    onChange={(e) => setDemoWalletProvider(e.target.value)}
                  >
                    <option value="GoPay Demo Wallet">GoPay Demo Wallet (Balance: Simulated ₹50,000)</option>
                    <option value="DemoPay Express Wallet">DemoPay Express Wallet</option>
                  </select>
                </div>
              )}
            </div>

            {/* Outcome Selector */}
            <div>
              <label style={{ display: 'block', fontSize: '0.85rem', fontWeight: 700, color: '#334155', marginBottom: '0.45rem' }}>
                Simulate Demo Transaction Outcome
              </label>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '0.5rem' }}>
                {(
                  [
                    { id: 'SUCCESS', label: '✓ SUCCESS (Confirm & Pay)', color: '#16a34a' },
                    { id: 'FAILED', label: '✕ FAILED (Declined)', color: '#dc2626' },
                    { id: 'CANCELLED', label: '⊘ CANCELLED (Abort)', color: '#64748b' },
                    { id: 'PENDING', label: '⏳ PENDING (Await Bank)', color: '#d97706' },
                  ] as const
                ).map((o) => (
                  <button
                    key={o.id}
                    type="button"
                    onClick={() => setSimulatedOutcome(o.id)}
                    style={{
                      padding: '0.6rem 0.7rem',
                      borderRadius: '8px',
                      border: `2px solid ${simulatedOutcome === o.id ? o.color : '#e2e8f0'}`,
                      backgroundColor: simulatedOutcome === o.id ? '#f8fafc' : '#ffffff',
                      color: simulatedOutcome === o.id ? o.color : '#334155',
                      fontWeight: 700,
                      fontSize: '0.8rem',
                      cursor: 'pointer',
                      textAlign: 'left',
                    }}
                  >
                    {o.label}
                  </button>
                ))}
              </div>
            </div>

            {simulatedOutcome === 'FAILED' && (
              <div className="form-group" style={{ margin: 0 }}>
                <label htmlFor="demo-failure-reason" className="form-label" style={{ fontSize: '0.8rem' }}>
                  Simulated Failure Reason
                </label>
                <input
                  id="demo-failure-reason"
                  type="text"
                  className="form-input"
                  value={customFailureReason}
                  onChange={(e) => setCustomFailureReason(e.target.value)}
                />
              </div>
            )}

            <div style={{ display: 'flex', gap: '0.65rem' }}>
              <Button
                type="button"
                variant="outline"
                size="md"
                onClick={() => setStep('SELECT_STAGE')}
                disabled={loading}
              >
                ← Back
              </Button>
              <Button
                type="button"
                variant="primary"
                size="md"
                onClick={handleProcessDemoOutcome}
                disabled={loading}
                style={{ flex: 1 }}
              >
                {loading ? 'Processing Demo Transaction...' : `Submit Demo Outcome (${simulatedOutcome})`}
              </Button>
            </div>
          </div>
        )}

        {/* STEP 3: Persisted Transaction Result & Receipt */}
        {step === 'OUTCOME_RESULT' && resultPayment && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <div style={{ textAlign: 'center', paddingTop: '0.25rem' }}>
              <div
                style={{
                  display: 'inline-flex',
                  padding: '0.35rem 0.85rem',
                  borderRadius: '999px',
                  fontWeight: 800,
                  fontSize: '0.85rem',
                  marginBottom: '0.65rem',
                  backgroundColor:
                    resultPayment.status === 'SUCCESSFUL'
                      ? '#dcfce7'
                      : resultPayment.status === 'PENDING'
                      ? '#fef3c7'
                      : '#fee2e2',
                  color:
                    resultPayment.status === 'SUCCESSFUL'
                      ? '#166534'
                      : resultPayment.status === 'PENDING'
                      ? '#92400e'
                      : '#991b1b',
                }}
              >
                DEMO STATUS: {resultPayment.status}
              </div>

              <h4 style={{ margin: '0 0 0.25rem', fontSize: '1.2rem', fontWeight: 800 }}>
                {resultPayment.status === 'SUCCESSFUL'
                  ? 'Booking Confirmed & Demo Payment Captured'
                  : resultPayment.status === 'PENDING'
                  ? 'Demo Payment Left in PENDING State'
                  : resultPayment.status === 'CANCELLED'
                  ? 'Demo Payment Cancelled'
                  : 'Demo Payment Failed'}
              </h4>
              <p style={{ margin: 0, fontSize: '0.85rem', color: '#64748b' }}>
                {resultPayment.status === 'SUCCESSFUL'
                  ? 'General Ledger updated and reservation confirmed.'
                  : 'Booking was NOT confirmed because payment is not successful.'}
              </p>
            </div>

            {/* Full Required Receipt Fields */}
            <div
              style={{
                backgroundColor: '#f8fafc',
                border: '1px solid #e2e8f0',
                borderRadius: '10px',
                padding: '0.9rem 1rem',
                fontSize: '0.83rem',
                display: 'flex',
                flexDirection: 'column',
                gap: '0.4rem',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Booking Reference:</span>
                <strong>#{resultPayment.booking_id.slice(0, 8).toUpperCase()}</strong>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Payment Reference:</span>
                <strong style={{ fontFamily: 'monospace' }}>
                  {resultPayment.gateway_payment_id || resultPayment.id.slice(0, 12).toUpperCase()}
                </strong>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Amount:</span>
                <strong>{formatCurrency(resultPayment.amount)}</strong>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Payment Method:</span>
                <strong>{resultPayment.payment_method || paymentMethod} (DEMO)</strong>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Timestamp:</span>
                <span>{formatTimestamp(resultPayment.updated_at || resultPayment.created_at)}</span>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Transaction Status:</span>
                <strong>{resultPayment.status}</strong>
              </div>
              {resultPayment.failure_reason && (
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: '1rem' }}>
                  <span style={{ color: '#64748b' }}>Reason / Note:</span>
                  <span style={{ color: '#dc2626', fontWeight: 600, textAlign: 'right' }}>
                    {resultPayment.failure_reason}
                  </span>
                </div>
              )}
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: '#64748b' }}>Refund Status:</span>
                <span>{refundStatusLabel}</span>
              </div>
            </div>

            <div style={{ display: 'flex', gap: '0.65rem' }}>
              {resultPayment.status !== 'SUCCESSFUL' && (
                <Button
                  type="button"
                  variant="outline"
                  size="md"
                  onClick={handleResetForNewAttempt}
                  style={{ flex: 1 }}
                >
                  Retry with New Demo Attempt
                </Button>
              )}
              <Button
                type="button"
                variant="primary"
                size="md"
                onClick={handleFinish}
                style={{ flex: 1 }}
              >
                {resultPayment.status === 'SUCCESSFUL'
                  ? 'View Confirmed Booking →'
                  : 'Return to Booking Details'}
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default PaymentModal;
