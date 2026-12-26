import * as Dialog from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';
import { IconButton } from './IconButton';

export type SheetProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  headerAction?: ReactNode;
  children: ReactNode;
  className?: string;
};

export function Sheet({
  open,
  onOpenChange,
  title,
  description,
  headerAction,
  children,
  className,
}: SheetProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay
          style={{ backgroundColor: 'color-mix(in srgb, var(--eb-bg-0) 64%, transparent)' }}
          className="fixed inset-0 z-40 backdrop-blur-xs transition-opacity duration-200 ease-eb-out"
        />
        <Dialog.Content
          className={cn(
            'fixed top-0 right-0 bottom-0 z-50 w-full max-w-md flex flex-col',
            'bg-eb-bg-1 border-l border-eb-line-2 shadow-eb-3',
            'focus:outline-none',
            className,
          )}
        >
          <div className="flex items-start justify-between gap-4 px-6 py-4 border-b border-eb-line-1 shrink-0">
            <div className="min-w-0">
              <Dialog.Title className="text-eb-title font-semibold text-eb-text-1">
                {title}
              </Dialog.Title>
              {description ? (
                <Dialog.Description className="mt-1 text-eb-caption text-eb-text-2">
                  {description}
                </Dialog.Description>
              ) : null}
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {headerAction}
              <Dialog.Close asChild>
                <IconButton aria-label="关闭面板" size="sm">
                  <X size={16} strokeWidth={1.5} aria-hidden="true" />
                </IconButton>
              </Dialog.Close>
            </div>
          </div>
          <div className="flex-1 min-h-0 flex flex-col">{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
