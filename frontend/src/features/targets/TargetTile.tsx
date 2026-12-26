import { ArrowUpRight, Lock } from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import type { Category, TargetOption } from '@/api/types';
import { FidelityBadge, Tooltip } from '@/components/ui';
import { cn } from '@/lib/cn';
import { reducedMotionTransition, staggerDelay } from '@/lib/motion';

export type TargetTileProps = {
  option: TargetOption;
  index: number;
  highlighted: boolean;
  onHover: (id: string) => void;
  onSelect: (option: TargetOption) => void;
  onUnavailableClick?: (option: TargetOption) => void;
};

const CATEGORY_DOT_VAR: Record<Category, string> = {
  cad: 'var(--eb-cat-cad)',
  mesh: 'var(--eb-cat-mesh)',
  cae: 'var(--eb-cat-cae)',
  drawing: 'var(--eb-cat-drawing)',
  data: 'var(--eb-cat-data)',
};

export function TargetTile({
  option,
  index,
  highlighted,
  onHover,
  onSelect,
  onUnavailableClick,
}: TargetTileProps) {
  const reduced = useReducedMotion();
  const extLabel = (
    (option.format.extensions[0] ?? '').replace(/^\./, '') || option.format.id
  ).toUpperCase();
  const hopCount = Math.max(1, option.route.display_path.length - 1);
  const dotColor = CATEGORY_DOT_VAR[option.format.category];

  const missingTooltip = !option.available ? (
    <div className="flex flex-col gap-1">
      <span className="font-medium text-eb-text-1">
        {option.install_hints[0]?.title ?? '缺少本机引擎'}
      </span>
      {option.install_hints[0]?.free_alternative ? (
        <span className="text-eb-text-2">{option.install_hints[0].free_alternative}</span>
      ) : null}
    </div>
  ) : null;

  const buttonNode = (
    <motion.button
      type="button"
      initial={reduced ? { opacity: 0 } : { opacity: 0, y: 4 }}
      animate={reduced ? { opacity: 1 } : { opacity: 1, y: 0 }}
      transition={
        reduced
          ? reducedMotionTransition
          : { duration: 0.2, delay: staggerDelay(index), ease: [0.16, 1, 0.3, 1] }
      }
      whileHover={option.available && !reduced ? { y: -1 } : undefined}
      whileTap={option.available && !reduced ? { scale: 0.97 } : undefined}
      onMouseEnter={() => onHover(option.format.id)}
      onFocus={() => onHover(option.format.id)}
      onClick={() => {
        if (option.available) {
          onSelect(option);
        } else {
          onUnavailableClick?.(option);
        }
      }}
      aria-disabled={!option.available}
      className={cn(
        'group relative w-full text-left p-4 rounded-eb-md border select-none',
        'flex flex-col justify-between gap-3 transition-colors duration-120 ease-eb-out',
        option.available
          ? cn(
              'bg-eb-bg-2 cursor-pointer hover:bg-eb-bg-3',
              highlighted
                ? 'border-eb-accent-line bg-eb-bg-3'
                : 'border-eb-line-1 hover:border-eb-line-3',
            )
          : 'bg-eb-bg-1 border-eb-line-1 opacity-60 cursor-not-allowed hover:opacity-75',
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span
            aria-hidden="true"
            style={{ backgroundColor: dotColor }}
            className="h-1.5 w-1.5 rounded-eb-full shrink-0"
          />
          <span className="eb-ext-label text-eb-title font-semibold text-eb-text-1 leading-none">
            {extLabel}
          </span>
        </div>

        {option.available ? (
          <div className="flex items-center gap-1 shrink-0">
            <span className="font-mono eb-tabular text-eb-caption text-eb-text-3">
              {hopCount === 1 ? '直连' : `${hopCount} 跳`}
            </span>
            <ArrowUpRight
              size={14}
              strokeWidth={1.5}
              aria-hidden="true"
              className={cn(
                'transition-colors duration-120',
                highlighted ? 'text-eb-accent' : 'text-eb-text-3 group-hover:text-eb-text-1',
              )}
            />
          </div>
        ) : (
          <Lock size={14} strokeWidth={1.5} className="text-eb-text-3 shrink-0" aria-hidden="true" />
        )}
      </div>

      <div className="flex flex-col gap-2">
        <span className="text-eb-caption text-eb-text-2 truncate">{option.format.label}</span>
        <div className="flex items-center justify-between gap-2">
          <FidelityBadge fidelity={option.route.fidelity} />
          {!option.available ? (
            <span className="text-eb-caption text-eb-text-3">需本机引擎</span>
          ) : null}
        </div>
      </div>
    </motion.button>
  );

  if (missingTooltip) {
    return (
      <Tooltip content={missingTooltip} side="top">
        {buttonNode}
      </Tooltip>
    );
  }

  return buttonNode;
}
