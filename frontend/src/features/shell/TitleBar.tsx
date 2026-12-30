import { ChevronRight, ChevronsLeft, ChevronsRight, Minus, Moon, Square, Sun, X } from 'lucide-react';
import type { ReactNode } from 'react';
import { api } from '@/api';
import { IconButton, Tooltip } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { resolveEffectiveTheme, useAppStore } from '@/store/appStore';

export type TitleBarProps = {
  headerCenter?: ReactNode;
  windowControls?: {
    minimize(): void;
    toggleMaximize(): void;
    close(): void;
    requestClose?: () => void;
    available: boolean;
  };
  onLogoClick?: () => void;

  // Legacy optional props kept for v1.x caller compatibility
  outputDir?: string;
  outputDirIsDefault?: boolean;
  onChooseNativeOutputDir?: () => Promise<string | null>;
  onUpdateOutputDir?: (path: string | null) => Promise<{ ok: boolean; error?: string }>;
};

export function TitleBar({
  headerCenter,
  windowControls: propWindowControls,
  onLogoClick,
}: TitleBarProps) {
  const { t } = useI18n();
  const collapsed = useAppStore((s) => s.sidebarCollapsed);
  const toggleSidebar = useAppStore((s) => s.toggleSidebar);
  const hasFiles = useAppStore((s) => s.workspaceItems.length > 0);
  const activePage = useAppStore((s) => s.activePage);
  const setActivePage = useAppStore((s) => s.setActivePage);
  const theme = useAppStore((s) => s.settings.theme);
  const updateSettings = useAppStore((s) => s.updateSettings);

  const windowControls = propWindowControls ?? api.windowControls;
  const effectiveTheme = resolveEffectiveTheme(theme);

  const handleToggleTheme = () => {
    const nextTheme = effectiveTheme === 'dark' ? 'light' : 'dark';
    void updateSettings({ theme: nextTheme });
  };

  const handleClose = () => {
    if (typeof windowControls.requestClose === 'function') {
      windowControls.requestClose();
    } else {
      windowControls.close();
    }
  };

  const handleBrandClick = () => {
    if (onLogoClick) {
      onLogoClick();
    } else {
      setActivePage('workspace');
    }
  };

  return (
    <header className="pywebview-drag-region h-12 shrink-0 pr-4 flex items-center gap-6 border-b border-eb-line-1 bg-eb-bg-1 select-none">
      <div className={cn(
        'flex items-center h-full border-r border-eb-line-1 shrink-0',
        collapsed ? 'w-16 justify-center' : 'w-48 justify-between pl-5 pr-3',
      )}>
        {!collapsed ? (
          <button
            type="button"
            onClick={handleBrandClick}
            className="inline-flex items-center gap-2 rounded-eb-sm py-1 cursor-pointer hover:opacity-90 transition-opacity duration-120"
          >
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M12 2 22 7.5 12 13 2 7.5Z" fill="currentColor" />
              <path d="M2 12 12 17.5 22 12M2 16.5 12 22 22 16.5" stroke="currentColor" strokeWidth="2" />
            </svg>
            <span className="text-eb-title font-semibold tracking-tight">EngiBridge</span>
          </button>
        ) : null}
        <Tooltip content={t(collapsed ? 'nav.expand' : 'nav.collapse')} side="bottom">
          <IconButton
            aria-label={t(collapsed ? 'nav.expand' : 'nav.collapse')}
            aria-expanded={!collapsed}
            onClick={toggleSidebar}
          >
            {collapsed ? <ChevronsRight size={16} /> : <ChevronsLeft size={16} />}
          </IconButton>
        </Tooltip>
      </div>
      <div className="flex items-center gap-2 text-eb-ui font-medium min-w-0">
        <span className="text-eb-text-2 truncate">{t(`nav.${activePage}`)}</span>
        {activePage === 'workspace' ? (
          <>
            <ChevronRight size={14} className="text-eb-text-3" aria-hidden="true" />
            <span className="truncate">{t(hasFiles ? 'workspace.queue' : 'workspace.addFiles')}</span>
          </>
        ) : null}
      </div>

      {headerCenter ? (
        <div className="flex-1 min-w-0 flex items-center justify-center">{headerCenter}</div>
      ) : (
        <div className="flex-1" />
      )}

      <div className="flex items-center gap-2 shrink-0">
        <Tooltip
          content={
            effectiveTheme === 'dark'
              ? t('titlebar.switchToLight')
              : t('titlebar.switchToDark')
          }
          side="bottom"
        >
          <IconButton
            aria-label={
              effectiveTheme === 'dark'
                ? t('titlebar.switchToLight')
                : t('titlebar.switchToDark')
            }
            size="sm"
            onClick={handleToggleTheme}
          >
            {effectiveTheme === 'dark' ? (
              <Sun size={15} strokeWidth={1.5} aria-hidden="true" />
            ) : (
              <Moon size={15} strokeWidth={1.5} aria-hidden="true" />
            )}
          </IconButton>
        </Tooltip>

        {windowControls.available ? (
          <div className="flex items-center gap-1 pl-2 border-l border-eb-line-1">
            <IconButton
              aria-label={t('titlebar.minimize')}
              size="sm"
              onClick={windowControls.minimize}
            >
              <Minus size={14} strokeWidth={1.5} aria-hidden="true" />
            </IconButton>
            <IconButton
              aria-label={t('titlebar.maximize')}
              size="sm"
              onClick={windowControls.toggleMaximize}
            >
              <Square size={12} strokeWidth={1.5} aria-hidden="true" />
            </IconButton>
            <IconButton
              aria-label={t('titlebar.close')}
              size="sm"
              variant="danger"
              onClick={handleClose}
            >
              <X size={14} strokeWidth={1.5} aria-hidden="true" />
            </IconButton>
          </div>
        ) : null}
      </div>
    </header>
  );
}
