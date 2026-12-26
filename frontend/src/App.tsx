import { FileInput } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { useCallback, useEffect, useRef } from 'react';
import { api } from '@/api';
import { Toaster } from '@/components/ui';
import { EnginesPage } from '@/features/engines/EnginesPage';
import { HistoryPage } from '@/features/history/HistoryPage';
import { PresetsPage } from '@/features/presets/PresetsPage';
import { SettingsPage } from '@/features/settings/SettingsPage';
import { AppShell } from '@/features/shell/AppShell';
import { CloseConfirmDialog } from '@/features/shell/CloseConfirmDialog';
import { extractDroppedPaths, tText } from '@/features/workspace/locale';
import { WorkspacePage } from '@/features/workspace/WorkspacePage';
import { useHotkeys } from '@/hooks/useHotkeys';
import { useI18n } from '@/i18n';
import { reducedMotionTransition, springSnappy } from '@/lib/motion';
import { useAppStore } from '@/store/appStore';

const ABSOLUTE_PATH_RE = /^([a-zA-Z]:[\\/]|\\\\|\/)/;

export function App() {
  const { lang, t } = useI18n();
  const reduced = useReducedMotion();

  const activePage = useAppStore((s) => s.activePage);
  const setActivePage = useAppStore((s) => s.setActivePage);
  const isDraggingOver = useAppStore((s) => s.isDraggingOver);
  const setDraggingOver = useAppStore((s) => s.setDraggingOver);
  const workspaceItems = useAppStore((s) => s.workspaceItems);
  const bootstrap = useAppStore((s) => s.bootstrap);
  const openFileDialog = useAppStore((s) => s.openFileDialog);
  const addFilesToWorkspace = useAppStore((s) => s.addFilesToWorkspace);
  const startWorkspaceBatch = useAppStore((s) => s.startWorkspaceBatch);
  const clearWorkspace = useAppStore((s) => s.clearWorkspace);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const dragDepthRef = useRef(0);

  useEffect(() => {
    void bootstrap();
  }, [bootstrap]);

  const handlePickFiles = useCallback(async () => {
    const picked = await openFileDialog();
    if (picked.length > 0) {
      setActivePage('workspace');
      await addFilesToWorkspace(picked);
      return;
    }
    fileInputRef.current?.click();
  }, [addFilesToWorkspace, openFileDialog, setActivePage]);

  // Global v2.0 customizable keyboard shortcuts (from Settings → Shortcuts)
  useHotkeys({
    onOpenFiles: () => void handlePickFiles(),
    onStartConvert: () => {
      if (activePage === 'workspace' && workspaceItems.length > 0) {
        void startWorkspaceBatch();
      }
    },
    onClearQueue: () => {
      if (activePage === 'workspace' && workspaceItems.length > 0) {
        clearWorkspace();
      }
    },
    onEscape: () => {
      if (isDraggingOver) {
        dragDepthRef.current = 0;
        setDraggingOver(false);
      }
    },
  });

  // Global drag-and-drop overlay & append across all pages
  useEffect(() => {
    const onDragEnter = (event: DragEvent) => {
      event.preventDefault();
      dragDepthRef.current += 1;
      if (dragDepthRef.current === 1) {
        setDraggingOver(true);
      }
    };

    const onDragOver = (event: DragEvent) => {
      event.preventDefault();
      if (event.dataTransfer) {
        event.dataTransfer.dropEffect = 'copy';
      }
    };

    const onDragLeave = (event: DragEvent) => {
      event.preventDefault();
      dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
      if (dragDepthRef.current === 0) {
        setDraggingOver(false);
      }
    };

    const onDrop = (event: DragEvent) => {
      event.preventDefault();
      dragDepthRef.current = 0;
      setDraggingOver(false);
      const paths = extractDroppedPaths(event.dataTransfer?.files);
      if (paths.length === 0) {
        return;
      }
      // In PyWebView desktop host, native DOM drop bridge emits full OS paths via WS `file.dropped`.
      if (api.windowControls.available && !paths.some((p) => ABSOLUTE_PATH_RE.test(p))) {
        return;
      }
      setActivePage('workspace');
      void addFilesToWorkspace(paths);
    };

    window.addEventListener('dragenter', onDragEnter);
    window.addEventListener('dragover', onDragOver);
    window.addEventListener('dragleave', onDragLeave);
    window.addEventListener('drop', onDrop);
    return () => {
      window.removeEventListener('dragenter', onDragEnter);
      window.removeEventListener('dragover', onDragOver);
      window.removeEventListener('dragleave', onDragLeave);
      window.removeEventListener('drop', onDrop);
    };
  }, [addFilesToWorkspace, setActivePage, setDraggingOver]);

  // Show frosted drop overlay when dragging over non-empty workspace or other pages
  // (on Presets page, preset cards handle their own drop target; overlay appears elsewhere)
  const showGlobalDropOverlay =
    isDraggingOver &&
    activePage !== 'presets' &&
    !(activePage === 'workspace' && workspaceItems.length === 0);

  return (
    <>
      <AppShell onPickFiles={() => void handlePickFiles()}>
        {/* Hidden browser multi-file picker fallback */}
        <input
          ref={fileInputRef}
          type="file"
          multiple
          tabIndex={-1}
          aria-hidden="true"
          className="sr-only"
          onChange={(event) => {
            const paths = extractDroppedPaths(event.target.files);
            if (paths.length > 0) {
              setActivePage('workspace');
              void addFilesToWorkspace(paths);
            }
            event.target.value = '';
          }}
        />

        {activePage === 'workspace' ? (
          <WorkspacePage onPickFiles={() => void handlePickFiles()} />
        ) : activePage === 'history' ? (
          <HistoryPage />
        ) : activePage === 'presets' ? (
          <PresetsPage />
        ) : activePage === 'engines' ? (
          <EnginesPage />
        ) : (
          <SettingsPage />
        )}

        {/* Global Frosted Append-Drop Overlay */}
        <AnimatePresence>
          {showGlobalDropOverlay ? (
            <motion.div
              data-testid="global-drop-overlay"
              aria-live="polite"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={reduced ? reducedMotionTransition : { duration: 0.14 }}
              style={{
                backgroundColor: 'color-mix(in srgb, var(--eb-bg-0) 82%, transparent)',
                backdropFilter: 'blur(16px) saturate(140%)',
              }}
              className="pointer-events-none absolute inset-6 z-40 rounded-eb-xl border border-eb-accent-line flex flex-col items-center justify-center overflow-hidden select-none"
            >
              <div aria-hidden="true" className="absolute inset-0 eb-blueprint-grid opacity-80" />

              <span
                aria-hidden="true"
                className="absolute top-4 left-4 h-4 w-4 border-t-2 border-l-2 border-eb-accent rounded-tl-eb-xs"
              />
              <span
                aria-hidden="true"
                className="absolute top-4 right-4 h-4 w-4 border-t-2 border-r-2 border-eb-accent rounded-tr-eb-xs"
              />
              <span
                aria-hidden="true"
                className="absolute bottom-4 left-4 h-4 w-4 border-b-2 border-l-2 border-eb-accent rounded-bl-eb-xs"
              />
              <span
                aria-hidden="true"
                className="absolute bottom-4 right-4 h-4 w-4 border-b-2 border-r-2 border-eb-accent rounded-br-eb-xs"
              />

              <motion.div
                initial={reduced ? { opacity: 0 } : { opacity: 0, scale: 0.98 }}
                animate={reduced ? { opacity: 1 } : { opacity: 1, scale: 1 }}
                exit={{ opacity: 0 }}
                transition={reduced ? reducedMotionTransition : springSnappy}
                className="relative z-10 flex flex-col items-center text-center px-6"
              >
                <div className="h-16 w-16 rounded-eb-lg border bg-eb-accent-soft border-eb-accent-line text-eb-accent flex items-center justify-center mb-5">
                  <FileInput size={32} strokeWidth={1.5} aria-hidden="true" />
                </div>
                <p className="text-eb-hero font-semibold tracking-tight text-eb-text-1">
                  {tText(
                    t,
                    lang,
                    'workspace.redropTitle',
                    '松开以追加到当前工作台',
                    'Release to append to workspace queue',
                  )}
                </p>
                <p className="mt-2 text-eb-ui text-eb-text-2">
                  {tText(
                    t,
                    lang,
                    'workspace.redropSubtitle',
                    '支持同时拖入多个不同类别的工程文件，各文件可独立配置目标格式',
                    'Supports dropping multiple heterogeneous files with independent target formats',
                  )}
                </p>
              </motion.div>
            </motion.div>
          ) : null}
        </AnimatePresence>
      </AppShell>

      <CloseConfirmDialog />
      <Toaster />
    </>
  );
}
