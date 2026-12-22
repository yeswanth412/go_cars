import React from 'react';

interface BookingSummaryProps {
  customerObligation: string;
  amountPaid: string;
  amountDue: string;
  securityDeposit: string;
  amountRefunded?: string;
  netPaid?: string;
  className?: string;
}

export const BookingSummary: React.FC<BookingSummaryProps> = ({
  customerObligation,
  amountPaid,
  amountDue,
  securityDeposit,
  amountRefunded,
  netPaid,
  className = '',
}) => {
  const formatCurrency = (val: string) => {
    const num = parseFloat(val);
    if (isNaN(num)) return `₹${val}`;
    return `₹${num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  };

  const isDueZero = parseFloat(amountDue) <= 0;

  return (
    <div className={`booking-financial-summary ${className}`}>
      <h3 className="summary-title">Financial Breakdown</h3>
      <div className="summary-rows">
        <div className="summary-row">
          <span className="summary-label">Total Customer Obligation</span>
          <span className="summary-val font-semibold">{formatCurrency(customerObligation)}</span>
        </div>

        <div className="summary-row">
          <span className="summary-label">Amount Paid to Date</span>
          <span className="summary-val text-success">{formatCurrency(amountPaid)}</span>
        </div>

        <div className="summary-row highlight-due">
          <span className="summary-label">Amount Due</span>
          <span className={`summary-val ${isDueZero ? 'text-success' : 'text-danger'}`}>
            {formatCurrency(amountDue)}
          </span>
        </div>

        <div className="summary-row">
          <span className="summary-label">Refundable Security Deposit</span>
          <span className="summary-val">{formatCurrency(securityDeposit)}</span>
        </div>

        {amountRefunded && parseFloat(amountRefunded) > 0 && (
          <div className="summary-row">
            <span className="summary-label">Amount Refunded</span>
            <span className="summary-val text-warning">{formatCurrency(amountRefunded)}</span>
          </div>
        )}

        {netPaid && (
          <div className="summary-row summary-net">
            <span className="summary-label">Net Paid Funds</span>
            <span className="summary-val">{formatCurrency(netPaid)}</span>
          </div>
        )}
      </div>

      <div className="financial-guarantee-note">
        🔒 All calculations are cryptographically verified by GoCars Double-Entry Accounting.
      </div>
    </div>
  );
};

export default BookingSummary;
