import { ExternalLink, RefreshCw } from 'lucide-react';
import type { EngineKind, EngineOut } from '@/api/types';
import { Button, ScrollArea, Sheet, StatusDot } from '@/components/ui';
import { cn } from '@/lib/cn';

export type EngineDrawerProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  engines: readonly EngineOut[];
  loading: boolean;
  onRescan: () => void;
};

const GROUP_ORDER: readonly { kind: EngineKind; title: string }[] = [
  { kind: 'py', title: '内置开源引擎' },
  { kind: 'app', title: '商业 CAD 软件' },
  { kind: 'cli', title: '命令行工具' },
];

export function EngineDrawer({
  open,
  onOpenChange,
  engines,
  loading,
  onRescan,
}: EngineDrawerProps) {
  const availableCount = engines.filter((e) => e.available).length;

  return (
    <Sheet
      open={open}
      onOpenChange={onOpenChange}
      title="本机转换引擎"
      description={`当前已就绪 ${availableCount} / ${engines.length} 项；缺失引擎仅使对应格式不可用，不影响其他格式转换。`}
      headerAction={
        <Button size="sm" variant="secondary" loading={loading} onClick={onRescan}>
          {!loading ? <RefreshCw size={14} strokeWidth={1.5} aria-hidden="true" /> : null}
          重新检测
        </Button>
      }
    >
      <ScrollArea className="flex-1 min-h-0">
        <div className="p-6 flex flex-col gap-6">
          {GROUP_ORDER.map((group) => {
            const items = engines.filter((e) => e.kind === group.kind);
            if (items.length === 0) {
              return null;
            }
            return (
              <section key={group.kind} className="flex flex-col gap-2">
                <div className="flex items-center justify-between pb-1 border-b border-eb-line-1">
                  <h3 className="text-eb-caption font-medium text-eb-text-2">{group.title}</h3>
                  <span className="font-mono eb-tabular text-eb-caption text-eb-text-3">
                    {items.filter((i) => i.available).length}/{items.length}
                  </span>
                </div>

                <ul className="flex flex-col gap-2">
                  {items.map((engine) => (
                    <li
                      key={engine.id}
                      className={cn(
                        'p-3 rounded-eb-md border transition-colors duration-120',
                        engine.available
                          ? 'bg-eb-bg-2 border-eb-line-1'
                          : 'bg-eb-bg-0 border-eb-line-1 opacity-85',
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          <StatusDot status={engine.available ? 'available' : 'unavailable'} />
                          <span className="text-eb-ui font-medium text-eb-text-1 truncate">
                            {engine.name}
                          </span>
                        </div>
                        {engine.available && engine.version ? (
                          <span className="font-mono eb-tabular text-eb-caption text-eb-text-2 shrink-0">
                            {engine.version}
                          </span>
                        ) : (
                          <span className="text-eb-caption text-eb-text-3 shrink-0">未检测到</span>
                        )}
                      </div>

                      <p className="mt-1 text-eb-caption text-eb-text-2">{engine.detail}</p>

                      {engine.install_hint ? (
                        <div className="mt-2 pt-2 border-t border-eb-line-1 flex flex-col gap-1">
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
                              替代方案：{engine.install_hint.free_alternative}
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
      </ScrollArea>
    </Sheet>
  );
}
