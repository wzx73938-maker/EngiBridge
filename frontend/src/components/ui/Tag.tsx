import type { CSSProperties, ReactNode } from 'react';
import { cn } from '@/lib/cn';

export type FormatCategory = 'cad' | 'mesh' | 'cae' | 'drawing' | 'data';

export type TagProps = {
  category?: FormatCategory;
  children: ReactNode;
  className?: string;
};

const CATEGORY_COLOR_VAR: Record<FormatCategory, string> = {
  cad: 'var(--eb-cat-cad)',
  mesh: 'var(--eb-cat-mesh)',
  cae: 'var(--eb-cat-cae)',
  drawing: 'var(--eb-cat-drawing)',
  data: 'var(--eb-cat-data)',
};

export function Tag({ category, children, className }: TagProps) {
  const colorVar = category ? CATEGORY_COLOR_VAR[category] : undefined;
  const style: CSSProperties | undefined = colorVar
    ? {
        backgroundColor: `color-mix(in srgb, ${colorVar} 10%, transparent)`,
        borderColor: `color-mix(in srgb, ${colorVar} 24%, transparent)`,
      }
    : undefined;

  return (
    <span
      style={style}
      className={cn(
        'inline-flex items-center gap-1.5 h-6 px-2 rounded-eb-full border select-none',
        'text-eb-caption font-medium text-eb-text-2 whitespace-nowrap',
        !category && 'bg-eb-bg-2 border-eb-line-1',
        className,
      )}
    >
      {colorVar ? (
        <span
          aria-hidden="true"
          style={{ backgroundColor: colorVar }}
          className="h-1.5 w-1.5 rounded-eb-full shrink-0"
        />
      ) : null}
      {children}
    </span>
  );
}
