import React from 'react';
import { Link } from 'react-router-dom';
import { ArrowRightIcon } from './Icons';

interface PageHeaderProps {
  title: string;
  subtitle?: string;
  backTo?: {
    label: string;
    href: string;
  };
  badge?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}

export const PageHeader: React.FC<PageHeaderProps> = ({
  title,
  subtitle,
  backTo,
  badge,
  actions,
  className = '',
}) => {
  return (
    <div className={`page-header-container ${className}`}>
      {backTo && (
        <Link to={backTo.href} className="page-header-back-link">
          <span style={{ transform: 'rotate(180deg)', display: 'inline-flex' }}>
            <ArrowRightIcon size={14} />
          </span>
          <span>{backTo.label}</span>
        </Link>
      )}
      <div className="page-header-row">
        <div className="page-header-title-group">
          <div className="page-header-title-badge-row">
            <h1 className="page-header-title">{title}</h1>
            {badge && <div className="page-header-badge">{badge}</div>}
          </div>
          {subtitle && <p className="page-header-subtitle">{subtitle}</p>}
        </div>
        {actions && <div className="page-header-actions">{actions}</div>}
      </div>
    </div>
  );
};

export default PageHeader;
