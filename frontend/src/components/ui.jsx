import { CircleAlert, Layers3 } from 'lucide-react';

export function Brand({ light = false }) {
  return (
    <div className={`brand${light ? ' brand-light' : ''}`}>
      <span className="brand-mark"><Layers3 aria-hidden="true" size={20} strokeWidth={2.2} /></span>
      <span>ResolveIQ</span>
    </div>
  );
}

export function Button({ variant = 'primary', type = 'button', className = '', children, ...props }) {
  return <button type={type} className={`button button-${variant} ${className}`} {...props}>{children}</button>;
}

export function Notice({ children, title, action }) {
  return (
    <div className="notice" role="alert">
      <CircleAlert size={19} aria-hidden="true" />
      <div>{title && <p className="font-semibold">{title}</p>}<p>{children}</p>{action}</div>
    </div>
  );
}

export function Loading({ children = 'Loading…' }) {
  return <div className="loading-state" role="status"><span className="loading-dot" />{children}</div>;
}

export function PageHeading({ title, description, children }) {
  return (
    <header className="page-heading">
      <div><h1>{title}</h1>{description && <p>{description}</p>}</div>
      {children}
    </header>
  );
}

export function StatusBadge({ status }) {
  const labels = { open: 'Open', in_progress: 'In progress', resolved: 'Resolved', needs_review: 'Needs review',
    recommendation_ready: 'Recommendation ready', not_requested: 'Not requested' };
  return <span className={`status-badge status-${status}`}><span aria-hidden="true" />{labels[status] ?? 'Unknown'}</span>;
}
