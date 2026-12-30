import * as Dialog from '@radix-ui/react-dialog';
import { Cpu, FolderOpen, FolderOutput, RotateCcw, X } from 'lucide-react';
import { useState } from 'react';
import { toast } from 'sonner';
import { api } from '@/api';
import type { EngineOut } from '@/api/types';
import { Button, IconButton, Kbd, StatusDot, Tooltip } from '@/components/ui';
import { useI18n } from '@/i18n';
import { middleEllipsis } from '@/lib/format';
import { useAppStore } from '@/store/appStore';

export type StatusBarProps = {
  engines?: readonly EngineOut[];
  scanning?: boolean;
  version?: string;
  onOpenEngines?: () => void;
};

export function StatusBar({
  engines: propEngines,
  scanning: propScanning,
  version = '2.1.13',
  onOpenEngines,
}: StatusBarProps) {
  const { t } = useI18n();

  const storeEngines = useAppStore((s) => s.engines);
  const storeScanning = useAppStore((s) => s.enginesLoading);
  const outputDir = useAppStore((s) => s.outputDir);
  const outputDirIsDefault = useAppStore((s) => s.outputDirIsDefault);
  const maxConcurrency = useAppStore((s) => s.settings.max_concurrency);
  const openFilesShortcut = useAppStore((s) => s.settings.shortcuts.open_files || 'Ctrl+O');
  const setActivePage = useAppStore((s) => s.setActivePage);
  const updateOutputDir = useAppStore((s) => s.updateOutputDir);

  const [dirDialogOpen, setDirDialogOpen] = useState(false);
  const [draftPath, setDraftPath] = useState('');
  const [saving, setSaving] = useState(false);

  const engines = propEngines ?? storeEngines;
  const scanning = propScanning ?? storeScanning;
  const availableCount = engines.filter((e) => e.available).length;

  const shortDir =
    outputDirIsDefault || outputDir.endsWith('Desktop') || outputDir === '桌面'
      ? t('app.desktop')
      : middleEllipsis(outputDir, 24);

  const handleOpenEngines = () => {
    if (onOpenEngines) {
      onOpenEngines();
    } else {
      setActivePage('engines');
    }
  };

  const handleOpenDirDialog = () => {
    setDraftPath(outputDir);
    setDirDialogOpen(true);
  };

  const applyDir = async (nextPath: string | null) => {
    setSaving(true);
    const res = await updateOutputDir(nextPath);
    setSaving(false);
    if (res.ok) {
      toast.success(nextPath ? t('toast.outputDirUpdated') : t('toast.outputDirReset'));
      setDirDialogOpen(false);
    } else {
      toast.error(res.error ?? t('toast.outputDirError'));
    }
  };

  const handleNativeBrowse = async () => {
    const picked = await api.chooseOutputDir();
    if (picked) {
      await applyDir(picked);
    }
  };

  return (
    <footer className="h-7 shrink-0 px-4 flex items-center justify-between gap-3 border-t border-eb-line-1 bg-eb-bg-1 text-eb-caption text-eb-text-3 select-none">
      <div className="flex items-center gap-3 min-w-0">
        <Tooltip content={t('statusbar.enginesTooltip')} side="top">
          <button
            type="button"
            onClick={handleOpenEngines}
            className="inline-flex items-center gap-2 h-6 px-2 -ml-2 rounded-eb-sm text-eb-text-2 hover:bg-eb-bg-2 hover:text-eb-text-1 transition-colors duration-120 cursor-pointer shrink-0"
          >
            <StatusDot
              status={scanning ? 'scanning' : availableCount > 0 ? 'available' : 'unavailable'}
            />
            <span className="font-mono eb-tabular">
              {t('statusbar.enginesReady', { available: availableCount, total: engines.length })}
            </span>
          </button>
        </Tooltip>

        <span aria-hidden="true" className="text-eb-line-3">
          ·
        </span>

        <Tooltip content={t('statusbar.concurrencyTooltip', { count: maxConcurrency })} side="top">
          <button
            type="button"
            onClick={() => setActivePage('settings')}
            className="inline-flex items-center gap-1.5 h-6 px-1.5 rounded-eb-sm text-eb-text-2 hover:bg-eb-bg-2 hover:text-eb-text-1 transition-colors duration-120 cursor-pointer shrink-0"
          >
            <Cpu size={12} strokeWidth={1.5} className="text-eb-text-3" aria-hidden="true" />
            <span className="font-mono eb-tabular">
              {t('statusbar.concurrency', { count: maxConcurrency })}
            </span>
          </button>
        </Tooltip>

        <span aria-hidden="true" className="hidden sm:inline text-eb-line-3">
          ·
        </span>

        <Dialog.Root open={dirDialogOpen} onOpenChange={setDirDialogOpen}>
          <Tooltip content={t('statusbar.outputDirTooltip', { path: outputDir })} side="top">
            <button
              type="button"
              onClick={handleOpenDirDialog}
              aria-label={t('titlebar.setOutputDir')}
              className="hidden sm:inline-flex items-center gap-1.5 h-6 px-2 rounded-eb-sm text-eb-text-2 hover:bg-eb-bg-2 hover:text-eb-text-1 transition-colors duration-120 cursor-pointer min-w-0"
            >
              <FolderOutput
                size={12}
                strokeWidth={1.5}
                className="text-eb-text-3 shrink-0"
                aria-hidden="true"
              />
              <span className="truncate font-mono">{shortDir}</span>
            </button>
          </Tooltip>

          <Dialog.Portal>
            <Dialog.Overlay
              style={{ backgroundColor: 'color-mix(in srgb, var(--eb-bg-0) 64%, transparent)' }}
              className="fixed inset-0 z-40 backdrop-blur-xs"
            />
            <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-full max-w-md -translate-x-1/2 -translate-y-1/2 rounded-eb-lg eb-glass border border-eb-line-2 shadow-eb-3 p-6 flex flex-col gap-4 focus:outline-none">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <Dialog.Title className="text-eb-title font-semibold text-eb-text-1">
                    {t('titlebar.outputDialogTitle')}
                  </Dialog.Title>
                  <Dialog.Description className="mt-1 text-eb-caption text-eb-text-2">
                    {t('titlebar.outputDialogDesc')}
                  </Dialog.Description>
                </div>
                <Dialog.Close asChild>
                  <IconButton aria-label={t('common.close')} size="sm">
                    <X size={16} strokeWidth={1.5} aria-hidden="true" />
                  </IconButton>
                </Dialog.Close>
              </div>

              <div className="flex flex-col gap-2">
                <label
                  htmlFor="eb-statusbar-output-dir"
                  className="text-eb-caption text-eb-text-2"
                >
                  {t('titlebar.outputPathLabel')}
                </label>
                <div className="flex items-center gap-2">
                  <input
                    id="eb-statusbar-output-dir"
                    type="text"
                    value={draftPath}
                    onChange={(e) => setDraftPath(e.target.value)}
                    placeholder={t('titlebar.outputPathPlaceholder')}
                    className="flex-1 h-8 px-3 rounded-eb-sm bg-eb-bg-0 border border-eb-line-2 font-mono text-eb-caption text-eb-text-1 placeholder:text-eb-text-3 focus:border-eb-accent-line"
                  />
                  {api.windowControls.available ? (
                    <Button
                      size="md"
                      variant="secondary"
                      onClick={() => void handleNativeBrowse()}
                    >
                      <FolderOpen size={14} strokeWidth={1.5} aria-hidden="true" />
                      <span>{t('common.browse')}</span>
                    </Button>
                  ) : null}
                </div>
              </div>

              <div className="flex items-center justify-between gap-2 pt-3 border-t border-eb-line-1">
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={saving || outputDirIsDefault}
                  onClick={() => void applyDir(null)}
                >
                  <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>{t('titlebar.resetDesktop')}</span>
                </Button>
                <Button
                  size="md"
                  variant="primary"
                  loading={saving}
                  onClick={() => void applyDir(draftPath)}
                >
                  {t('titlebar.saveDir')}
                </Button>
              </div>
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      </div>

      <div className="flex items-center gap-3 shrink-0">
        <span className="hidden md:inline-flex items-center gap-1.5 text-eb-text-3">
          <span>{t('statusbar.openFilesHint')}</span>
          <Kbd>{openFilesShortcut}</Kbd>
        </span>
        <span className="font-mono eb-tabular text-eb-text-3">v{version}</span>
      </div>
    </footer>
  );
}
