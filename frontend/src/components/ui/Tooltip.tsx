import * as RadixTooltip from '@radix-ui/react-tooltip';
import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';

export type TooltipProviderProps = {
  children: ReactNode;
};

export function TooltipProvider({ children }: TooltipProviderProps) {
  return (
    <RadixTooltip.Provider delayDuration={400} skipDelayDuration={300}>
      {children}
    </RadixTooltip.Provider>
  );
}

export type TooltipProps = {
  content: ReactNode;
  children: ReactNode;
  side?: 'top' | 'right' | 'bottom' | 'left';
  align?: 'start' | 'center' | 'end';
  disabled?: boolean;
  className?: string;
};

export function Tooltip({
  content,
  children,
  side = 'top',
  align = 'center',
  disabled = false,
  className,
}: TooltipProps) {
  if (disabled || !content) {
    return <>{children}</>;
  }

  return (
    <RadixTooltip.Root>
      <RadixTooltip.Trigger asChild>{children}</RadixTooltip.Trigger>
      <RadixTooltip.Portal>
        <RadixTooltip.Content
          side={side}
          align={align}
          sideOffset={6}
          style={{ transformOrigin: 'var(--radix-tooltip-content-transform-origin)' }}
          className={cn(
            'z-50 max-w-xs px-3 py-1.5 rounded-eb-sm',
            'bg-eb-bg-2 border border-eb-line-2 shadow-eb-2',
            'text-eb-caption text-eb-text-1 select-none',
            'transition-opacity duration-120 ease-eb-out',
            className,
          )}
        >
          {content}
        </RadixTooltip.Content>
      </RadixTooltip.Portal>
    </RadixTooltip.Root>
  );
}
