import { ExternalLink, RefreshCw } from 'lucide-react';
import type { EngineKind, EngineOut } from '@/api/types';
import { Button, ScrollArea, Skeleton, StatusDot, Tooltip } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { middleEllipsis } from '@/lib/format';
import { useAppStore } from '@/store/appStore';

export type EnginesPageProps = {
  engines?: readonly EngineOut[];
  loading?: boolean;
  onRescan?: () => void;
};

const GROUP_ORDER: readonly { kind: EngineKind; titleKey: string }[] = [
  { kind: 'py', titleKey: 'engines.group.py' },
  { kind: 'app', titleKey: 'engines.group.app' },
  { kind: 'cli', titleKey: 'engines.group.cli' },
];

export function EnginesPage({
  engines: propEngines,
  loading: propLoading,
  onRescan: propOnRescan,
}: EnginesPageProps = {}) {
  const { t } = useI18n();
  const storeEngines = useAppStore((s) => s.engines);
  const storeLoading = useAppStore((s) => s.enginesLoading);
  const storeRescan = useAppStore((s) => s.rescanEngines);

  const engines = propEngines ?? storeEngines;
  const loading = propLoading ?? storeLoading;
  const handleRescan = propOnRescan ?? (() => void storeRescan());

  const availableCount = engines.filter((e) => e.available).length;

  return (
    <div className="flex-1 min-h-0 flex flex-col gap-5 overflow-hidden">
      <header className="shrink-0 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-eb-panel font-semibold text-eb-text-1">{t('engines.title')}</h1>
            <span className="px-2 py-0.5 rounded-eb-full bg-eb-bg-2 border border-eb-line-1 font-mono eb-tabular text-eb-caption text-eb-text-2">
              {availableCount}/{engines.length}
            </span>
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-eb-full bg-eb-bg-2 border border-eb-line-2 text-eb-caption text-eb-success">
              <StatusDot status="available" />
              <span>{t('engines.offlineReady')}</span>
            </span>
          </div>
          <p className="mt-1 text-eb-ui text-eb-text-2">
            {t('engines.subtitle', { available: availableCount, total: engines.length })}
          </p>
        </div>

        <Button size="md" variant="secondary" loading={loading} onClick={handleRescan}>
          {!loading ? <RefreshCw size={14} strokeWidth={1.5} aria-hidden="true" /> : null}
          <span>{loading ? t('engines.rescanning') : t('engines.rescan')}</span>
        </Button>
      </header>

      <ScrollArea className="flex-1 min-h-0">
        {loading && engines.length === 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 pr-3">
            {Array.from({ length: 6 }).map((_, idx) => (
              <Skeleton key={idx} className="h-32 w-full rounded-eb-lg" />
            ))}
          </div>
        ) : engines.length === 0 ? (
          <div className="rounded-eb-lg border border-eb-line-1 bg-eb-bg-1 p-8 text-center text-eb-ui text-eb-text-2">
            {t('engines.empty')}
          </div>
        ) : (
          <div className="flex flex-col gap-6 pr-3 pb-6">
            {GROUP_ORDER.map((group) => {
              const items = engines.filter((e) => e.kind === group.kind);
              if (items.length === 0) {
                return null;
              }
              const groupReady = items.filter((i) => i.available).length;
              return (
                <section key={group.kind} className="flex flex-col gap-3">
                  <div className="flex items-center justify-between pb-2 border-b border-eb-line-1">
                    <h2 className="text-eb-title font-semibold text-eb-text-1">
                      {t(group.titleKey)}
                    </h2>
                    <span className="font-mono eb-tabular text-eb-caption text-eb-text-3">
                      {groupReady}/{items.length}
                    </span>
                  </div>

                  <ul className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                    {items.map((engine) => (
                      <li
                        key={engine.id}
                        className={cn(
                          'p-4 rounded-eb-lg border flex flex-col gap-2 transition-colors duration-120',
                          engine.available
                            ? 'bg-eb-bg-1 border-eb-line-1'
                            : 'bg-eb-bg-1/70 border-eb-line-1',
                        )}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2 min-w-0">
                            <StatusDot status={engine.available ? 'available' : 'unavailable'} />
                            <span className="text-eb-body font-medium text-eb-text-1 truncate">
                              {engine.name}
                            </span>
                          </div>
                          {engine.available && engine.version ? (
                            <span className="font-mono eb-tabular text-eb-caption text-eb-text-2 shrink-0 px-1.5 py-0.5 rounded-eb-xs bg-eb-bg-2">
                              {engine.version}
                            </span>
                          ) : (
                            <span className="text-eb-caption text-eb-text-3 shrink-0">
                              {engine.available ? t('engines.available') : t('engines.unavailable')}
                            </span>
                          )}
                        </div>

                        <p className="text-eb-caption text-eb-text-2 leading-4">{engine.detail}</p>

                        {engine.available && engine.location ? (
                          <Tooltip content={engine.location} side="bottom">
                            <div className="mt-auto pt-2 border-t border-eb-line-1 font-mono text-eb-caption text-eb-text-3 truncate select-text">
                              {middleEllipsis(engine.location, 42)}
                            </div>
                          </Tooltip>
                        ) : null}

                        {engine.install_hint ? (
                          <div className="mt-auto pt-2 border-t border-eb-line-1 flex flex-col gap-1">
                            <a
                              href={engine.install_hint.url}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1.5 text-eb-caption font-medium text-eb-accent hover:text-eb-accent-hover transition-colors duration-120 w-fit"
                            >
                              <span>{engine.install_hint.title}</span>
                              <ExternalLink size={12} strokeWidth={1.5} aria-hidden="true" />
                            </a>
                            {engine.install_hint.free_alternative ? (
                              <p className="text-eb-caption text-eb-text-3">
                                {t('engines.freeAlternative', {
                                  alt: engine.install_hint.free_alternative,
                                })}
                              </p>
                            ) : null}
                          </div>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })}
          </div>
        )}
      </ScrollArea>
    </div>
  );
}
