import { AlertCircle, ArrowRight } from 'lucide-react';
import { Fragment } from 'react';
import type { RouteOut } from '@/api/types';
import { FidelityBadge } from '@/components/ui';
import { cn } from '@/lib/cn';

export type RouteBarProps = {
  route: RouteOut | null;
  available?: boolean;
  missingEngines?: readonly string[];
  activeStepIndex?: number;
  hideLossNotes?: boolean;
  className?: string;
};

const ENGINE_LABELS: Record<string, string> = {
  'app:solidworks': 'SOLIDWORKS',
  'app:catia': 'CATIA',
  'app:freecad': 'FreeCAD',
  'cli:oda': 'ODA CLI',
  'py:OCP': 'OpenCASCADE',
  'py:trimesh': 'Trimesh',
  'py:meshio': 'meshio',
  'py:ezdxf': 'ezdxf',
  'py:scipy': 'SciPy',
};

function formatEngineList(route: RouteOut): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const hop of route.hops) {
    for (const req of hop.requires) {
      const label = ENGINE_LABELS[req] ?? req;
      if (!seen.has(label)) {
        seen.add(label);
        out.push(label);
      }
    }
  }
  return out;
}

export function RouteBar({
  route,
  available = true,
  missingEngines = [],
  activeStepIndex,
  hideLossNotes = false,
  className,
}: RouteBarProps) {
  if (!route) {
    return (
      <div
        className={cn(
          'px-4 py-3 rounded-eb-md bg-eb-bg-1 border border-eb-line-1',
          'text-eb-caption text-eb-text-3 select-none',
          className,
        )}
      >
        悬停或聚焦任意目标格式以预览多跳转换路径与保真度说明
      </div>
    );
  }

  const engines = formatEngineList(route);
  const hopCount = Math.max(1, route.display_path.length - 1);

  return (
    <div
      aria-label="转换路径预览"
      className={cn(
        'px-4 py-3 rounded-eb-md bg-eb-bg-1 border border-eb-line-1 flex flex-col gap-2',
        className,
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <span className="text-eb-caption text-eb-text-3 shrink-0">转换路径</span>
          <div className="flex flex-wrap items-center gap-1.5">
            {route.display_path.map((fmtId, idx) => {
              const isCurrent =
                typeof activeStepIndex === 'number' &&
                (idx === activeStepIndex || idx === activeStepIndex + 1);
              return (
                <Fragment key={`${fmtId}-${idx}`}>
                  {idx > 0 ? (
                    <ArrowRight
                      size={14}
                      strokeWidth={1.5}
                      className={cn(
                        'shrink-0',
                        typeof activeStepIndex === 'number' && idx - 1 === activeStepIndex
                          ? 'text-eb-accent'
                          : 'text-eb-text-3',
                      )}
                      aria-hidden="true"
                    />
                  ) : null}
                  <span
                    className={cn(
                      'inline-flex items-center h-6 px-2 rounded-eb-xs border eb-ext-label text-eb-caption font-medium',
                      isCurrent
                        ? 'bg-eb-accent-soft border-eb-accent-line text-eb-accent'
                        : 'bg-eb-bg-2 border-eb-line-2 text-eb-text-1',
                    )}
                  >
                    {fmtId.toUpperCase()}
                  </span>
                </Fragment>
              );
            })}
          </div>
          <span className="font-mono eb-tabular text-eb-caption text-eb-text-3">
            {hopCount === 1 ? '直连' : `${hopCount} 跳`}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {engines.map((name) => (
            <span
              key={name}
              className="inline-flex items-center h-5 px-1.5 rounded-eb-xs bg-eb-bg-2 border border-eb-line-1 font-mono text-eb-caption text-eb-text-2"
            >
              {name}
            </span>
          ))}
          <FidelityBadge fidelity={route.fidelity} />
        </div>
      </div>

      {!available && missingEngines.length > 0 ? (
        <div className="flex items-start gap-2 pt-2 border-t border-eb-line-1 text-eb-caption text-eb-text-2">
          <AlertCircle size={14} strokeWidth={1.5} className="text-eb-warning shrink-0 mt-0.5" aria-hidden="true" />
          <span>
            缺少所需本机引擎（{missingEngines.map((e) => ENGINE_LABELS[e] ?? e).join('、')}），点击磁贴可查看安装指引
          </span>
        </div>
      ) : null}

      {!hideLossNotes && route.loss_notes.length > 0 ? (
        <div className="flex items-start gap-2 pt-2 border-t border-eb-line-1 text-eb-caption text-eb-text-2">
          <AlertCircle size={14} strokeWidth={1.5} className="text-eb-warning shrink-0 mt-0.5" aria-hidden="true" />
          <span>{route.loss_notes.join('；')}</span>
        </div>
      ) : null}
    </div>
  );
}
