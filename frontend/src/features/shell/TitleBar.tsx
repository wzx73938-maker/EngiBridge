import { Minus, Moon, Square, Sun, X } from 'lucide-react';
import type { ReactNode } from 'react';
import { api } from '@/api';
import { IconButton, Tooltip } from '@/components/ui';
import { useI18n } from '@/i18n';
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
    <header className="pywebview-drag-region h-10 shrink-0 px-4 flex items-center justify-between gap-4 border-b border-eb-line-1 bg-eb-bg-1 select-none">
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={handleBrandClick}
          className="inline-flex items-center gap-2 rounded-eb-sm px-1 py-1 text-left cursor-pointer hover:opacity-90 transition-opacity duration-120 shrink-0"
        >
          <svg
            width="20"
            height="20"
            viewBox="0 0 16 16"
            fill="none"
            aria-hidden="true"
            className="shrink-0"
          >
            <path
              d="M8 1.5L14.5 8L8 14.5L1.5 8L8 1.5Z"
              stroke="var(--eb-text-1)"
              strokeWidth="1.4"
            />
            <circle cx="8" cy="8" r="2" fill="var(--eb-text-1)" />
          </svg>
          <span className="text-eb-body font-semibold tracking-tight text-eb-text-1">
            EngiBridge
          </span>
        </button>

        <span aria-hidden="true" className="h-3.5 w-px bg-eb-line-2 shrink-0" />
        <span className="text-eb-caption font-medium text-eb-text-2 truncate">
          {t(`nav.${activePage}`)}
        </span>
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
