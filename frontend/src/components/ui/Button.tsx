import { Loader2 } from 'lucide-react';
import { motion, useReducedMotion, type HTMLMotionProps } from 'motion/react';
import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';
import { reducedMotionTransition, springSnappy } from '@/lib/motion';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
export type ButtonSize = 'sm' | 'md' | 'lg';

export type ButtonProps = Omit<HTMLMotionProps<'button'>, 'children'> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  children?: ReactNode;
};

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    'bg-eb-accent text-eb-on-accent font-medium border border-transparent hover:bg-eb-accent-hover',
  secondary:
    'bg-eb-bg-2 text-eb-text-1 font-medium border border-eb-line-2 hover:bg-eb-bg-3 hover:border-eb-line-3',
  ghost:
    'bg-transparent text-eb-text-2 font-normal border border-transparent hover:bg-eb-bg-2 hover:text-eb-text-1',
  danger:
    'bg-transparent text-eb-danger font-medium border border-eb-line-2 hover:bg-eb-bg-2 hover:border-eb-danger',
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: 'h-7 px-3 text-eb-caption rounded-eb-sm gap-1.5',
  md: 'h-8 px-3 text-eb-ui rounded-eb-md gap-2',
  lg: 'h-10 px-4 text-eb-body rounded-eb-md gap-2',
};

export function Button({
  variant = 'secondary',
  size = 'md',
  loading = false,
  disabled,
  type = 'button',
  className,
  children,
  ...rest
}: ButtonProps) {
  const reduced = useReducedMotion();
  const isDisabled = Boolean(disabled || loading);

  return (
    <motion.button
      type={type}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      whileTap={isDisabled || reduced ? undefined : { scale: 0.97 }}
      transition={reduced ? reducedMotionTransition : springSnappy}
      className={cn(
        'inline-flex items-center justify-center select-none whitespace-nowrap',
        'transition-colors duration-120 ease-eb-out cursor-pointer',
        'disabled:opacity-45 disabled:cursor-not-allowed',
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        className,
      )}
      {...rest}
    >
      {loading ? (
        <Loader2
          size={size === 'sm' ? 14 : 16}
          strokeWidth={1.5}
          className="animate-spin shrink-0"
          aria-hidden="true"
        />
      ) : null}
      {children}
    </motion.button>
  );
}
