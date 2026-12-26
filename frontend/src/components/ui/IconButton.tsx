import { motion, useReducedMotion, type HTMLMotionProps } from 'motion/react';
import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';
import { reducedMotionTransition, springSnappy } from '@/lib/motion';

export type IconButtonVariant = 'ghost' | 'secondary' | 'danger';
export type IconButtonSize = 'sm' | 'md';

export type IconButtonProps = Omit<HTMLMotionProps<'button'>, 'children' | 'aria-label'> & {
  'aria-label': string;
  variant?: IconButtonVariant;
  size?: IconButtonSize;
  children: ReactNode;
};

const VARIANT_CLASSES: Record<IconButtonVariant, string> = {
  ghost:
    'bg-transparent text-eb-text-2 border border-transparent hover:bg-eb-bg-2 hover:text-eb-text-1',
  secondary:
    'bg-eb-bg-2 text-eb-text-2 border border-eb-line-2 hover:bg-eb-bg-3 hover:text-eb-text-1 hover:border-eb-line-3',
  danger:
    'bg-transparent text-eb-text-2 border border-transparent hover:bg-eb-bg-2 hover:text-eb-danger',
};

const SIZE_CLASSES: Record<IconButtonSize, string> = {
  sm: 'h-7 w-7 rounded-eb-sm',
  md: 'h-8 w-8 rounded-eb-md',
};

export function IconButton({
  variant = 'ghost',
  size = 'sm',
  disabled,
  type = 'button',
  className,
  children,
  ...rest
}: IconButtonProps) {
  const reduced = useReducedMotion();

  return (
    <motion.button
      type={type}
      disabled={disabled}
      whileTap={disabled || reduced ? undefined : { scale: 0.97 }}
      transition={reduced ? reducedMotionTransition : springSnappy}
      className={cn(
        'inline-flex items-center justify-center shrink-0 select-none',
        'transition-colors duration-120 ease-eb-out cursor-pointer',
        'disabled:opacity-40 disabled:cursor-not-allowed',
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        className,
      )}
      {...rest}
    >
      {children}
    </motion.button>
  );
}
