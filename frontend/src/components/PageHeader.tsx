import type { ReactNode } from "react";

interface PageHeaderProps {
  eyebrow?: string;
  title: string;
  lede?: string;
  children?: ReactNode;
}

export function PageHeader({ eyebrow, title, lede, children }: PageHeaderProps) {
  return (
    <header className="page-head">
      <div>
        {eyebrow && <p className="eyebrow">{eyebrow}</p>}
        <h1>{title}</h1>
        {lede && <p className="lede">{lede}</p>}
      </div>
      {children && <div className="page-head__meta">{children}</div>}
    </header>
  );
}

interface EmptyStateProps {
  no?: string;
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
}

export function EmptyState({ no = "NO ENTRIES", title, children, actions }: EmptyStateProps) {
  return (
    <div className="empty">
      {no && <span className="empty__no">{no}</span>}
      <strong>{title}</strong>
      {children && <p>{children}</p>}
      {actions && <div className="empty__actions">{actions}</div>}
    </div>
  );
}