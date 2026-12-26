import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';

export type KbdProps = {
  children: ReactNode;
  className?: string;
};

export function Kbd({ children, className }: KbdProps) {
  return (
    <kbd
      className={cn(
        'inline-flex items-center justify-center h-5 px-1.5 rounded-eb-xs',
        'bg-eb-bg-2 border border-eb-line-2 font-mono text-eb-caption text-eb-text-2',
        'select-none leading-none',
        className,
      )}
    >
      {children}
    </kbd>
  );
}
