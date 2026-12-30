import type { ReactNode } from 'react';
import clsx from 'clsx';

export function PageHeader({ title, subtitle, actions, meta, className }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; meta?: ReactNode; className?: string }) {
  return (
    <div className={clsx('flex items-start justify-between gap-4 flex-wrap mb-3.5', className)}>
      <div className="min-w-0">
        <h1 className="text-[18px] leading-6 font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle && <p className="text-[12px] text-muted mt-0.5 leading-[18px] max-w-4xl">{subtitle}</p>}
        {meta && <div className="flex items-center gap-2 flex-wrap mt-1.5 text-[11px] text-muted">{meta}</div>}
      </div>
      {actions && <div className="flex items-center gap-1.5 flex-wrap shrink-0">{actions}</div>}
    </div>
  );
}

export function PageBody({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={clsx('px-4 md:px-5 py-4 max-w-[1800px] mx-auto w-full', className)}>{children}</div>;
}
