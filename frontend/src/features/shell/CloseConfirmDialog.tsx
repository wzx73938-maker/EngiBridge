import * as Dialog from '@radix-ui/react-dialog';
import { Check, PanelBottomClose, Power, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Button, IconButton } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { useAppStore } from '@/store/appStore';

export type CloseConfirmDialogProps = {
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  onConfirm?: (action: 'tray' | 'exit', remember: boolean) => void | Promise<void>;
};

export function CloseConfirmDialog({
  open: propOpen,
  onOpenChange: propOnOpenChange,
  onConfirm: propOnConfirm,
}: CloseConfirmDialogProps = {}) {
  const { t } = useI18n();
  const storeOpen = useAppStore((s) => s.closeDialogOpen);
  const storeSetOpen = useAppStore((s) => s.setCloseDialogOpen);
  const storeConfirm = useAppStore((s) => s.confirmCloseAction);

  const isOpen = propOpen ?? storeOpen;
  const setOpen = propOnOpenChange ?? storeSetOpen;
  const confirm = propOnConfirm ?? storeConfirm;

  const [remember, setRemember] = useState(false);

  useEffect(() => {
    if (isOpen) {
      setRemember(false);
    }
  }, [isOpen]);

  const handleChoose = (action: 'tray' | 'exit') => {
    void confirm(action, remember);
  };

  return (
    <Dialog.Root open={isOpen} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay
          style={{ backgroundColor: 'color-mix(in srgb, var(--eb-bg-0) 68%, transparent)' }}
          className="fixed inset-0 z-50 backdrop-blur-xs"
        />
        <Dialog.Content
          aria-describedby="eb-close-dialog-desc"
          className="fixed left-1/2 top-1/2 z-50 w-full max-w-lg -translate-x-1/2 -translate-y-1/2 rounded-eb-lg eb-glass border border-eb-line-2 shadow-eb-3 p-6 flex flex-col gap-5 focus:outline-none select-none"
        >
          <div className="flex items-start justify-between gap-4">
            <div>
              <Dialog.Title className="text-eb-title font-semibold text-eb-text-1">
                {t('closeDialog.title')}
              </Dialog.Title>
              <Dialog.Description
                id="eb-close-dialog-desc"
                className="mt-1 text-eb-ui text-eb-text-2"
              >
                {t('closeDialog.description')}
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <IconButton aria-label={t('common.close')} size="sm">
                <X size={16} strokeWidth={1.5} aria-hidden="true" />
              </IconButton>
            </Dialog.Close>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <button
              type="button"
              onClick={() => handleChoose('tray')}
              className={cn(
                'group text-left p-4 rounded-eb-md border border-eb-line-2 bg-eb-bg-2/80',
                'hover:border-eb-accent-line hover:bg-eb-bg-3 transition-colors duration-120 cursor-pointer',
                'flex flex-col gap-3',
              )}
            >
              <div className="h-9 w-9 rounded-eb-md bg-eb-accent-soft border border-eb-accent-line text-eb-accent flex items-center justify-center">
                <PanelBottomClose size={18} strokeWidth={1.5} aria-hidden="true" />
              </div>
              <div>
                <div className="text-eb-body font-medium text-eb-text-1">
                  {t('closeDialog.minimizeToTray')}
                </div>
                <p className="mt-1 text-eb-caption text-eb-text-2 leading-4">
                  {t('closeDialog.minimizeToTrayDesc')}
                </p>
              </div>
            </button>

            <button
              type="button"
              onClick={() => handleChoose('exit')}
              className={cn(
                'group text-left p-4 rounded-eb-md border border-eb-line-2 bg-eb-bg-2/80',
                'hover:border-eb-danger hover:bg-eb-bg-3 transition-colors duration-120 cursor-pointer',
                'flex flex-col gap-3',
              )}
            >
              <div className="h-9 w-9 rounded-eb-md bg-eb-bg-1 border border-eb-line-2 text-eb-danger flex items-center justify-center">
                <Power size={18} strokeWidth={1.5} aria-hidden="true" />
              </div>
              <div>
                <div className="text-eb-body font-medium text-eb-text-1">
                  {t('closeDialog.quitApp')}
                </div>
                <p className="mt-1 text-eb-caption text-eb-text-2 leading-4">
                  {t('closeDialog.quitAppDesc')}
                </p>
              </div>
            </button>
          </div>

          <div className="flex flex-col gap-1.5 pt-2 border-t border-eb-line-1">
            <button
              type="button"
              role="checkbox"
              aria-checked={remember}
              onClick={() => setRemember((v) => !v)}
              className="inline-flex items-center gap-2.5 py-1 text-left cursor-pointer w-fit rounded-eb-sm"
            >
              <span
                aria-hidden="true"
                className={cn(
                  'h-4 w-4 rounded-eb-xs border flex items-center justify-center transition-colors duration-120 shrink-0',
                  remember
                    ? 'bg-eb-accent border-eb-accent text-eb-on-accent'
                    : 'bg-eb-bg-0 border-eb-line-3',
                )}
              >
                {remember ? <Check size={12} strokeWidth={2.2} /> : null}
              </span>
              <span className="text-eb-ui text-eb-text-1">{t('closeDialog.rememberChoice')}</span>
            </button>
            <p className="pl-6 text-eb-caption text-eb-text-3">{t('closeDialog.rememberHint')}</p>
          </div>

          <div className="flex items-center justify-end gap-2">
            <Button variant="ghost" size="md" onClick={() => setOpen(false)}>
              {t('closeDialog.cancel')}
            </Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
