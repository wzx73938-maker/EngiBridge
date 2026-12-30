import { Box, Database, DraftingCompass, Network, TriangleRight } from 'lucide-react';
import { useState } from 'react';
import type { Category, FormatInfo } from '@/api/types';
import { Button } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { categoryLabel } from './locale';

const categories = [
  ['cad', Box], ['mesh', TriangleRight], ['cae', Network],
  ['drawing', DraftingCompass], ['data', Database],
] as const;

type FormatCatalogProps = { formats: readonly FormatInfo[] };

export function FormatCatalog({ formats }: FormatCatalogProps) {
  const { lang, t } = useI18n();
  const [selected, setSelected] = useState<Category>('cad');
  const groups = categories.map(([id, icon]) => ({
    id, icon, entries: formats.filter((format) => format.category === id),
  })).filter((group) => group.entries.length > 0);
  const current = groups.find((group) => group.id === selected) ?? groups[0];
  if (!current) return null;

  const extensions = new Set(current.entries.flatMap((entry) =>
    entry.extensions.map((ext) => ext.toUpperCase()),
  ));
  return (
    <section aria-labelledby="catalog-title" className="shrink-0">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-eb-line-1 pb-3">
        <h2 id="catalog-title" className="text-eb-body font-semibold">
          {t('workspace.supportedFormats')}
        </h2>
        <span className="mr-auto text-eb-caption eb-tabular text-eb-text-2">
          {t('workspace.formatCount', { count: formats.length })}
        </span>
        <div className="flex flex-wrap gap-1">
          {groups.map(({ id, icon: Icon, entries }) => (
            <Button
              variant="ghost"
              key={id}
              aria-pressed={current.id === id}
              aria-controls="catalog-extensions"
              onClick={() => setSelected(id)}
              className={cn(
                'h-8 gap-2 rounded-eb-sm px-2 text-eb-ui',
                'hover:text-eb-text-1 hover:bg-eb-bg-2',
                current.id === id ? 'bg-eb-bg-3 text-eb-text-1 font-medium' : 'text-eb-text-2',
              )}
            >
              <Icon size={16} strokeWidth={1.5} aria-hidden="true" />
              {categoryLabel(id, t, lang)}
              <span className="font-mono text-eb-caption text-eb-text-2">{entries.length}</span>
            </Button>
          ))}
        </div>
      </div>
      <ul id="catalog-extensions" aria-live="polite"
        className="mt-3 flex flex-wrap content-start gap-x-5 gap-y-2 min-h-12 text-eb-text-2">
        {[...extensions].map((ext) => (
          <li key={ext} className="font-mono text-eb-ui">{ext}</li>
        ))}
      </ul>
    </section>
  );
}
