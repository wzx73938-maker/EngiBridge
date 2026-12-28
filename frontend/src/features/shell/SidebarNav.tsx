import {
  Cpu,
  History,
  Layers,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  Zap,
  type LucideIcon,
} from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import { Tooltip } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { reducedMotionTransition, springLayout } from '@/lib/motion';
import { useAppStore, type NavPage } from '@/store/appStore';

type NavEntry = {
  id: NavPage;
  labelKey: string;
  icon: LucideIcon;
};

const NAV_ITEMS: readonly NavEntry[] = [
  { id: 'workspace', labelKey: 'nav.workspace', icon: Layers },
  { id: 'history', labelKey: 'nav.history', icon: History },
  { id: 'presets', labelKey: 'nav.presets', icon: Zap },
  { id: 'engines', labelKey: 'nav.engines', icon: Cpu },
  { id: 'settings', labelKey: 'nav.settings', icon: Settings },
];

export function SidebarNav() {
  const reduced = useReducedMotion();
  const { t } = useI18n();

  const activePage = useAppStore((s) => s.activePage);
  const setActivePage = useAppStore((s) => s.setActivePage);
  const collapsed = useAppStore((s) => s.sidebarCollapsed);
  const toggleSidebar = useAppStore((s) => s.toggleSidebar);
  const workspaceItems = useAppStore((s) => s.workspaceItems);
  const engines = useAppStore((s) => s.engines);

  const queueCount = workspaceItems.length;
  const hasRunning = workspaceItems.some(
    (item) => item.job?.state === 'running' || item.job?.state === 'queued',
  );
  const readyEngines = engines.filter((e) => e.available).length;

  return (
    <aside
      aria-label={t('nav.primaryLabel')}
      className={cn(
        'shrink-0 h-full flex flex-col justify-between border-r border-eb-line-1 bg-eb-bg-1/80 select-none',
        'motion-safe:transition-[width] motion-safe:duration-200 ease-eb-out',
        collapsed ? 'w-16' : 'w-48',
      )}
    >
      <nav className="flex flex-col gap-1 p-3 pt-5">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activePage === item.id;
          const label = t(item.labelKey);

          const buttonNode = (
            <button
              key={item.id}
              type="button"
              onClick={() => setActivePage(item.id)}
              aria-current={active ? 'page' : undefined}
              aria-label={collapsed ? label : undefined}
              className={cn(
                'relative w-full h-10 rounded-eb-md flex items-center cursor-pointer',
                'transition-colors duration-120 ease-eb-out',
                collapsed ? 'justify-center px-0' : 'justify-between px-3',
                active
                  ? 'text-eb-text-1 font-semibold'
                  : 'text-eb-text-2 hover:bg-eb-bg-2/70 hover:text-eb-text-1',
              )}
            >
              {active ? (
                <motion.span
                  layoutId="eb-sidebar-active"
                  transition={reduced ? reducedMotionTransition : springLayout}
                  aria-hidden="true"
                  className="absolute inset-0 rounded-eb-md bg-eb-bg-3 border border-eb-line-1"
                />
              ) : null}

              <span className="relative inline-flex items-center gap-3 min-w-0">
                <Icon
                  size={16}
                  strokeWidth={1.5}
                  className={cn(
                    'shrink-0 transition-colors duration-120',
                    active ? 'text-eb-accent' : 'text-eb-text-2',
                  )}
                  aria-hidden="true"
                />
                {!collapsed ? <span className="text-eb-body truncate">{label}</span> : null}
              </span>

              {item.id === 'workspace' && queueCount > 0 ? (
                collapsed ? (
                  <span
                    aria-hidden="true"
                    className={cn(
                      'absolute top-1.5 right-1.5 h-2 w-2 rounded-eb-full',
                      hasRunning ? 'bg-eb-accent animate-pulse' : 'bg-eb-text-2',
                    )}
                  />
                ) : (
                  <span
                    className={cn(
                      'relative px-1.5 h-5 min-w-5 rounded-eb-full inline-flex items-center justify-center font-mono eb-tabular text-eb-caption',
                      hasRunning
                        ? 'bg-eb-accent-soft text-eb-accent border border-eb-accent-line'
                        : 'bg-eb-bg-3 text-eb-text-2',
                    )}
                  >
                    {queueCount}
                  </span>
                )
              ) : null}

              {item.id === 'engines' && !collapsed && engines.length > 0 ? (
                <span className="relative font-mono eb-tabular text-eb-caption text-eb-text-2">
                  {readyEngines}/{engines.length}
                </span>
              ) : null}
            </button>
          );

          return collapsed ? (
            <Tooltip key={item.id} content={label} side="right">
              {buttonNode}
            </Tooltip>
          ) : (
            buttonNode
          );
        })}
      </nav>

      <div className="p-2 border-t border-eb-line-1">
        <Tooltip content={collapsed ? t('nav.expand') : t('nav.collapse')} side="right">
          <button
            type="button"
            onClick={toggleSidebar}
            aria-label={collapsed ? t('nav.expand') : t('nav.collapse')}
            className={cn(
              'w-full h-8 rounded-eb-sm flex items-center text-eb-text-2 hover:text-eb-text-1 hover:bg-eb-bg-2 transition-colors duration-120 cursor-pointer',
              collapsed ? 'justify-center px-0' : 'gap-2 px-3',
            )}
          >
            {collapsed ? (
              <PanelLeftOpen size={16} strokeWidth={1.5} aria-hidden="true" />
            ) : (
              <>
                <PanelLeftClose size={16} strokeWidth={1.5} aria-hidden="true" />
                <span className="text-eb-caption truncate">{t('nav.collapse')}</span>
              </>
            )}
          </button>
        </Tooltip>
      </div>
    </aside>
  );
}
