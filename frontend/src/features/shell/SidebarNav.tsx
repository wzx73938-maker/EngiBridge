import {
  Cpu,
  History,
  Layers,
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
  const shortcuts = useAppStore((s) => s.settings.shortcuts);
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
        'shrink-0 h-full flex flex-col justify-between border-r border-eb-line-1 bg-eb-bg-1 select-none',
        collapsed ? 'w-16' : 'w-48',
      )}
    >
      <nav className="flex flex-1 flex-col gap-1 p-3">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activePage === item.id;
          const label = t(item.labelKey);
          const shortcut = shortcuts[`nav_${item.id}`];

          const buttonNode = (
            <button
              key={item.id}
              type="button"
              onClick={() => setActivePage(item.id)}
              aria-current={active ? 'page' : undefined}
              aria-label={label}
              className={cn(
                'group relative w-full h-10 rounded-eb-sm flex items-center cursor-pointer',
                'transition-colors duration-120 ease-eb-out',
                item.id === 'engines' && 'mt-auto',
                collapsed ? 'justify-center px-0' : 'justify-between px-3',
                active
                  ? 'text-eb-text-1 font-semibold'
                  : 'text-eb-text-2 hover:bg-eb-bg-2/70 hover:text-eb-text-1',
              )}
            >
              {active ? (
                <motion.span
                  layoutId={reduced ? undefined : 'eb-sidebar-active'}
                  transition={reduced ? reducedMotionTransition : springLayout}
                  aria-hidden="true"
                  className="absolute inset-0 rounded-eb-sm bg-eb-bg-3"
                />
              ) : null}

              <span className="relative inline-flex items-center gap-3 min-w-0 shrink-0">
                <Icon
                  size={16}
                  strokeWidth={1.5}
                  className={cn(
                    'shrink-0 transition-colors duration-120',
                    active ? 'text-eb-text-1' : 'text-eb-text-2',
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
                  <span className="relative font-mono eb-tabular text-eb-caption text-eb-text-2">
                    {queueCount}
                  </span>
                )
              ) : null}

              {!collapsed && shortcut && item.id !== 'engines' && !(item.id === 'workspace' && queueCount) ? (
                <span aria-hidden="true"
                  className="relative min-w-0 truncate font-mono text-eb-caption text-eb-text-2 opacity-0 transition-opacity duration-120 group-hover:opacity-100 group-focus-visible:opacity-100">
                  {shortcut}
                </span>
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
    </aside>
  );
}
