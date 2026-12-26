import { cn } from '@/lib/cn';

export type StatusDotState = 'available' | 'unavailable' | 'scanning';

export type StatusDotProps = {
  status: StatusDotState;
  label?: string;
  className?: string;
};

const STATUS_CLASSES: Record<StatusDotState, string> = {
  available: 'bg-eb-success',
  unavailable: 'bg-eb-text-3',
  scanning: 'bg-eb-accent motion-safe:animate-pulse',
};

export function StatusDot({ status, label, className }: StatusDotProps) {
  return (
    <span
      role={label ? 'status' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className={cn(
        'inline-block h-2 w-2 rounded-eb-full shrink-0',
        STATUS_CLASSES[status],
        className,
      )}
    />
  );
}
