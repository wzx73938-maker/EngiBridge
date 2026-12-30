import * as ToggleGroup from '@radix-ui/react-toggle-group';
import { motion, useReducedMotion } from 'motion/react';
import type { KeyboardEvent } from 'react';
import { cn } from '@/lib/cn';
import { reducedMotionTransition, springLayout } from '@/lib/motion';

export type SegmentOption<T extends string = string> = {
  value: T;
  label: string;
  count?: number;
};

export type SegmentedControlProps<T extends string = string> = {
  options: readonly SegmentOption<T>[];
  value: T | null;
  onValueChange: (value: T) => void;
  'aria-label': string;
  layoutId?: string;
  className?: string;
};

export function SegmentedControl<T extends string = string>({
  options,
  value,
  onValueChange,
  'aria-label': ariaLabel,
  layoutId = 'eb-segment-active',
  className,
}: SegmentedControlProps<T>) {
  const reduced = useReducedMotion();

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') {
      return;
    }
    const idx = options.findIndex((opt) => opt.value === value);
    if (idx === -1 || options.length === 0) {
      return;
    }
    event.preventDefault();
    const delta = event.key === 'ArrowRight' ? 1 : -1;
    const nextIdx = (idx + delta + options.length) % options.length;
    const nextOption = options[nextIdx];
    if (nextOption) {
      onValueChange(nextOption.value);
    }
  };

  return (
    <ToggleGroup.Root
      type="single"
      value={value ?? ''}
      aria-label={ariaLabel}
      onValueChange={(next) => {
        if (next) {
          onValueChange(next as T);
        }
      }}
      onKeyDown={handleKeyDown}
      className={cn(
        'inline-flex items-center gap-1 p-1 rounded-eb-md bg-eb-bg-0 border border-eb-line-1 select-none',
        className,
      )}
    >
      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <ToggleGroup.Item
            key={opt.value}
            value={opt.value}
            role="radio"
            aria-checked={active}
            className={cn(
              'relative inline-flex items-center gap-1 h-7 px-2 rounded-eb-sm',
              'text-eb-caption font-medium cursor-pointer transition-colors duration-120 ease-eb-out whitespace-nowrap',
              active ? 'text-eb-text-1' : 'text-eb-text-2 hover:text-eb-text-1',
            )}
          >
            {active ? (
              <motion.span
                layoutId={reduced ? undefined : layoutId}
                layoutDependency={value}
                transition={reduced ? reducedMotionTransition : springLayout}
                aria-hidden="true"
                className="absolute inset-0 rounded-eb-sm bg-eb-bg-3 border border-eb-line-2 shadow-eb-1"
              />
            ) : null}
            <span className="relative z-10">{opt.label}</span>
            {typeof opt.count === 'number' ? (
              <span
                className={cn(
                  'relative z-10 font-mono eb-tabular text-eb-caption',
                  active ? 'text-eb-text-2' : 'text-eb-text-3',
                )}
              >
                {opt.count}
              </span>
            ) : null}
          </ToggleGroup.Item>
        );
      })}
    </ToggleGroup.Root>
  );
}
