import type { HTMLAttributes, ReactNode } from 'react';
import { cn } from '@/lib/cn';

export type GlassPanelProps = HTMLAttributes<HTMLDivElement> & {
  children: ReactNode;
};

export function GlassPanel({ className, children, ...rest }: GlassPanelProps) {
  return (
    <div className={cn('eb-glass rounded-eb-lg', className)} {...rest}>
      {children}
    </div>
  );
}
