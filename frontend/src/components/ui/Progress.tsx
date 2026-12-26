import { motion, useReducedMotion } from 'motion/react';
import { cn } from '@/lib/cn';

export type ProgressProps = {
  value?: number;
  indeterminate?: boolean;
  label?: string;
  className?: string;
};

export function Progress({ value = 0, indeterminate = false, label, className }: ProgressProps) {
  const reduced = useReducedMotion();
  const clamped = Math.max(0, Math.min(100, Math.round(value)));

  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={indeterminate ? undefined : clamped}
      className={cn(
        'relative h-1 w-full overflow-hidden rounded-eb-full bg-eb-bg-3',
        className,
      )}
    >
      {indeterminate ? (
        <motion.div
          className="absolute inset-y-0 w-1/3 rounded-eb-full bg-eb-accent"
          initial={{ x: '-100%' }}
          animate={reduced ? { x: '100%' } : { x: '320%' }}
          transition={
            reduced
              ? { duration: 0.12 }
              : { duration: 1.4, ease: 'easeInOut', repeat: Number.POSITIVE_INFINITY }
          }
        />
      ) : (
        <motion.div
          className="h-full origin-left rounded-eb-full bg-eb-accent"
          initial={false}
          animate={{ scaleX: clamped / 100 }}
          transition={reduced ? { duration: 0.12 } : { duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
        />
      )}
    </div>
  );
}
