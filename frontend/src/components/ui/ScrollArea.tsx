import * as RadixScrollArea from '@radix-ui/react-scroll-area';
import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';

export type ScrollAreaProps = {
  children: ReactNode;
  className?: string;
  viewportClassName?: string;
};

export function ScrollArea({ children, className, viewportClassName }: ScrollAreaProps) {
  return (
    <RadixScrollArea.Root className={cn('relative overflow-hidden', className)}>
      <RadixScrollArea.Viewport className={cn('h-full w-full', viewportClassName)}>
        {children}
      </RadixScrollArea.Viewport>
      <RadixScrollArea.Scrollbar
        orientation="vertical"
        className="flex w-2 touch-none select-none p-0.5 transition-colors duration-120"
      >
        <RadixScrollArea.Thumb
          style={{ backgroundColor: 'rgba(255, 255, 255, 0.14)' }}
          className="relative flex-1 rounded-eb-full hover:opacity-90"
        />
      </RadixScrollArea.Scrollbar>
      <RadixScrollArea.Corner />
    </RadixScrollArea.Root>
  );
}
