import type { Category } from '@/api/types';

export type TranslateFn = (key: never, vars?: Record<string, string | number>) => string;

function interpolate(template: string, vars?: Record<string, string | number>): string {
  if (!vars) {
    return template;
  }
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const val = vars[name];
    return val !== undefined ? String(val) : match;
  });
}

/**
 * Bilingual translator wrapper that reads from Worker 3's i18n dictionary when
 * present and falls back cleanly to crisp zh-CN / en-US copy with zero missing keys.
 */
export function tText(
  t: TranslateFn,
  lang: string,
  key: string,
  zh: string,
  en: string,
  vars?: Record<string, string | number>,
): string {
  const fn = t as unknown as (k: string, v?: Record<string, string | number>) => string;
  try {
    const res = fn(key, vars);
    if (res && res !== key) {
      return interpolate(res, vars);
    }
  } catch {
    // Fall back cleanly
  }
  return interpolate(lang === 'en-US' ? en : zh, vars);
}

export const CATEGORY_COLOR_VAR: Record<Category, string> = {
  cad: 'var(--eb-cat-cad)',
  mesh: 'var(--eb-cat-mesh)',
  cae: 'var(--eb-cat-cae)',
  drawing: 'var(--eb-cat-drawing)',
  data: 'var(--eb-cat-data)',
};

export function isKnownCategory(value: string | undefined | null): value is Category {
  return (
    value === 'cad' ||
    value === 'mesh' ||
    value === 'cae' ||
    value === 'drawing' ||
    value === 'data'
  );
}

export function categoryLabel(
  category: Category | 'all',
  t: TranslateFn,
  lang: string,
): string {
  switch (category) {
    case 'all':
      return tText(t, lang, 'category.all', '全部', 'All');
    case 'cad':
      return tText(t, lang, 'category.cad', 'CAD', 'CAD');
    case 'mesh':
      return tText(t, lang, 'category.mesh', '网格', 'Mesh');
    case 'cae':
      return tText(t, lang, 'category.cae', '仿真', 'CAE');
    case 'drawing':
      return tText(t, lang, 'category.drawing', '图纸', 'Drawing');
    case 'data':
      return tText(t, lang, 'category.data', '数据', 'Data');
  }
}

export function extractFileName(filePath: string): string {
  const normalized = filePath.trim();
  const parts = normalized.split(/[/\\]/);
  return parts[parts.length - 1] || normalized;
}

export function formatDurationMs(durationMs: number): string {
  if (!Number.isFinite(durationMs) || durationMs <= 0) {
    return '0.1s';
  }
  if (durationMs < 1000) {
    return `${Math.round(durationMs)} ms`;
  }
  const secs = durationMs / 1000;
  if (secs < 60) {
    return `${secs.toFixed(1)}s`;
  }
  const mins = Math.floor(secs / 60);
  const rem = Math.round(secs % 60);
  return `${mins}m ${rem}s`;
}

export function formatTimestamp(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) {
    return '--';
  }
  // Support both seconds and milliseconds epoch timestamps
  const ms = ts < 1e12 ? ts * 1000 : ts;
  const date = new Date(ms);
  const yyyy = date.getFullYear();
  const mm = String(date.getMonth() + 1).padStart(2, '0');
  const dd = String(date.getDate()).padStart(2, '0');
  const hh = String(date.getHours()).padStart(2, '0');
  const min = String(date.getMinutes()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd} ${hh}:${min}`;
}

export function extractDroppedPaths(fileList: FileList | null | undefined): string[] {
  if (!fileList || fileList.length === 0) {
    return [];
  }
  const paths: string[] = [];
  for (let i = 0; i < fileList.length; i += 1) {
    const file = fileList[i] as (File & { path?: string }) | undefined;
    if (!file) {
      continue;
    }
    const candidate = file.path || file.name;
    if (candidate) {
      paths.push(candidate);
    }
  }
  return paths;
}
