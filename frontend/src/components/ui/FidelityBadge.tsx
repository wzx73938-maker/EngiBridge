import type { CSSProperties } from 'react';
import { cn } from '@/lib/cn';

export type FidelityLevel =
  | 'lossless'
  | 'metadata_loss'
  | 'structure_loss'
  | 'approximate'
  | 'rasterize';

export type FidelityBadgeProps = {
  fidelity: FidelityLevel;
  className?: string;
};

type BadgeStyle = {
  label: string;
  colorVar: string;
  outlined?: boolean;
};

const FIDELITY_META: Record<FidelityLevel, BadgeStyle> = {
  lossless: { label: '无损', colorVar: 'var(--eb-success)' },
  metadata_loss: { label: '元数据损失', colorVar: 'var(--eb-text-2)' },
  structure_loss: { label: '结构简化', colorVar: 'var(--eb-warning)' },
  approximate: { label: '近似', colorVar: 'var(--eb-accent)', outlined: true },
  rasterize: { label: '栅格化', colorVar: 'var(--eb-danger)', outlined: true },
};

export function FidelityBadge({ fidelity, className }: FidelityBadgeProps) {
  const meta = FIDELITY_META[fidelity];
  const style: CSSProperties = meta.outlined
    ? {
        color: meta.colorVar,
        borderColor: `color-mix(in srgb, ${meta.colorVar} 45%, transparent)`,
        backgroundColor: `color-mix(in srgb, ${meta.colorVar} 8%, transparent)`,
      }
    : {
        color: meta.colorVar,
        borderColor: `color-mix(in srgb, ${meta.colorVar} 24%, transparent)`,
        backgroundColor: `color-mix(in srgb, ${meta.colorVar} 12%, transparent)`,
      };

  return (
    <span
      style={style}
      className={cn(
        'inline-flex items-center h-5 px-1.5 rounded-eb-xs border select-none',
        'text-eb-caption font-medium whitespace-nowrap leading-none',
        className,
      )}
    >
      {meta.label}
    </span>
  );
}
