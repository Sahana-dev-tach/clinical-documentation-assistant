// Small presentational building blocks shared by the pages. They only display what they
// are given; no data fetching or business rules live here.
import { ArrowRight, LoaderCircle, RefreshCw } from "lucide-react";

import StatusMessage from "./StatusMessage.jsx";

export const ICON_SIZE = 18;

export function IconButton({ icon: Icon, children, variant, size, className = "", ...props }) {
  const classes = ["button", variant && `button--${variant}`, size && `button--${size}`, className]
    .filter(Boolean)
    .join(" ");
  return (
    <button type="button" className={classes} {...props}>
      {Icon && <Icon size={size === "small" ? 15 : 16} aria-hidden="true" />}
      {children}
    </button>
  );
}

// tone: neutral | success | warning | danger | info | accent
export function StatusBadge({ tone = "neutral", icon: Icon, children, title }) {
  return (
    <span className={`badge badge--${tone}`} title={title}>
      {Icon && <Icon size={14} aria-hidden="true" />}
      {children}
    </span>
  );
}

export function PageHeader({ icon: Icon, title, description, actions }) {
  return (
    <div className="page-header">
      <div className="page-header__text">
        {Icon && (
          <span className="page-header__icon" aria-hidden="true">
            <Icon size={20} />
          </span>
        )}
        <div>
          <h1 className="page-header__title">{title}</h1>
          {description && <p className="page-header__description">{description}</p>}
        </div>
      </div>
      {actions && <div className="page-header__actions">{actions}</div>}
    </div>
  );
}

// With onClick, the whole card is a button (same look, plus hover and focus states).
export function MetricCard({ icon: Icon, value, label, tone = "accent", onClick, actionLabel }) {
  const content = (
    <>
      <span className="metric__icon" aria-hidden="true">
        <Icon size={20} />
      </span>
      <div className="metric__text">
        <span className="metric__value">{value}</span>
        <span className="metric__label">{label}</span>
      </div>
    </>
  );
  if (!onClick) return <div className={`metric metric--${tone}`}>{content}</div>;
  return (
    <button
      type="button"
      className={`metric metric--${tone} metric--clickable`}
      onClick={onClick}
      aria-label={actionLabel ? `${value} ${label}. ${actionLabel}` : undefined}
    >
      {content}
      <ArrowRight className="metric__arrow" size={16} aria-hidden="true" />
    </button>
  );
}

export function initials(patient) {
  return `${patient.given_name?.[0] ?? ""}${patient.family_name?.[0] ?? ""}`.toUpperCase() || "?";
}

export function PatientAvatar({ patient, size = "md" }) {
  return (
    <span className={`avatar avatar--${size}`} aria-hidden="true">
      {initials(patient)}
    </span>
  );
}

export function EmptyState({ icon: Icon, title, children }) {
  return (
    <div className="empty-state">
      {Icon && (
        <span className="empty-state__icon" aria-hidden="true">
          <Icon size={22} />
        </span>
      )}
      <p className="empty-state__title">{title}</p>
      {children && <div className="empty-state__body">{children}</div>}
    </div>
  );
}

export function LoadingState({ title = "Loading..." }) {
  return (
    <div className="loading-state" role="status">
      <LoaderCircle className="spin" size={20} aria-hidden="true" />
      {title}
    </div>
  );
}

export function ErrorMessage({ title, children, onRetry }) {
  return (
    <StatusMessage tone="error" title={title}>
      {children}
      {onRetry && (
        <div className="status__actions">
          <IconButton icon={RefreshCw} size="small" onClick={onRetry}>
            Retry
          </IconButton>
        </div>
      )}
    </StatusMessage>
  );
}
