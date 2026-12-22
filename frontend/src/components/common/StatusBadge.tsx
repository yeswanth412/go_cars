import React from 'react';
import {
  CheckCircleIcon,
  AlertCircleIcon,
  ClockIcon,
  XCircleIcon,
  ShieldCheckIcon,
} from './Icons';

export type StatusVariant =
  | 'success'
  | 'warning'
  | 'error'
  | 'info'
  | 'neutral';

interface StatusBadgeProps {
  status: string;
  variant?: StatusVariant;
  label?: string;
  size?: 'sm' | 'md';
  className?: string;
}

export const StatusBadge: React.FC<StatusBadgeProps> = ({
  status,
  variant,
  label,
  size = 'md',
  className = '',
}) => {
  const normalized = status.toUpperCase().replace(/\s+/g, '_');

  // Automatic variant inference if not explicitly provided
  const resolvedVariant: StatusVariant =
    variant ||
    (() => {
      switch (normalized) {
        case 'CONFIRMED':
        case 'APPROVED':
        case 'COMPLETED':
        case 'SUCCESSFUL':
        case 'ACTIVE':
        case 'AVAILABLE':
        case 'ONLINE':
        case 'SETTLED':
          return 'success';

        case 'PENDING':
        case 'PENDING_PAYMENT':
        case 'SUBMITTED':
        case 'IN_PROGRESS':
        case 'UNSETTLED':
        case 'IN_REVIEW':
          return 'warning';

        case 'REJECTED':
        case 'CANCELLED':
        case 'FAILED':
        case 'EXPIRED':
        case 'UNAVAILABLE':
        case 'OFFLINE':
          return 'error';

        case 'SELF_DRIVE':
        case 'WITH_DRIVER':
        case 'DRIVER_ONLY':
          return 'info';

        default:
          return 'neutral';
      }
    })();

  const renderIcon = () => {
    switch (resolvedVariant) {
      case 'success':
        return <CheckCircleIcon size={size === 'sm' ? 12 : 14} />;
      case 'warning':
        return <ClockIcon size={size === 'sm' ? 12 : 14} />;
      case 'error':
        return <XCircleIcon size={size === 'sm' ? 12 : 14} />;
      case 'info':
        return <ShieldCheckIcon size={size === 'sm' ? 12 : 14} />;
      default:
        return <AlertCircleIcon size={size === 'sm' ? 12 : 14} />;
    }
  };

  const displayText =
    label ||
    status
      .replace(/_/g, ' ')
      .toLowerCase()
      .replace(/\b\w/g, (char) => char.toUpperCase());

  return (
    <span
      className={`status-badge status-badge-${resolvedVariant} status-badge-${size} ${className}`}
      role="status"
    >
      <span className="status-badge-icon" aria-hidden="true">
        {renderIcon()}
      </span>
      <span className="status-badge-text">{displayText}</span>
    </span>
  );
};

export default StatusBadge;
