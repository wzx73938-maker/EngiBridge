import { toast } from 'sonner';
import { create, createStore, type StoreApi } from 'zustand';
import { api as defaultApi } from '@/api';
import type { EngiBridgeApi, HistoryQuery } from '@/api/client';
import type {
  AppSettings,
  AppSettingsPatch,
  BatchItemError,
  BatchJobCreate,
  BatchJobOut,
  BatchOut,
  BatchState,
  CadQuality,
  Category,
  EngineOut,
  ErrorOut,
  FormatInfo,
  HistoryRecord,
  InspectResponse,
  JobCreate,
  JobLogPayload,
  JobOut,
  MixedBatchItem,
  QuickPreset,
  ServerEvent,
  TargetOption,
} from '@/api/types';
import { translate } from '@/i18n/translations';

export type NavPage = 'workspace' | 'history' | 'presets' | 'engines' | 'settings';

export type WorkspaceItem = {
  id: string;
  sourcePath: string;
  fileName: string;
  sizeBytes: number;
  inspect: InspectResponse | null;
  inspectError: string | null;
  targetFormat: string | null;
  options: Record<string, unknown>;
  job: JobOut | null;
};

export type AppStage =
  | 'idle'
  | 'dragging'
  | 'inspecting'
  | 'ready'
  | 'converting'
  | 'done'
  | 'error'
  | 'batch';

export type CategoryFilter = 'all' | Category;

export const DEFAULT_SHORTCUTS: Record<string, string> = {
  open_files: 'Ctrl+O',
  start_convert: 'Ctrl+Enter',
  clear_queue: 'Ctrl+Shift+Backspace',
  nav_workspace: 'Ctrl+1',
  nav_history: 'Ctrl+2',
  nav_presets: 'Ctrl+3',
  nav_engines: 'Ctrl+4',
  nav_settings: 'Ctrl+,',
  toggle_theme: 'Ctrl+Shift+T',
};

export const DEFAULT_APP_SETTINGS: AppSettings = {
  language: 'zh-CN',
  theme: 'dark',
  accent: 'signal-orange',
  show_blueprint_grid: true,
  enable_glass: true,
  compact_mode: false,
  output_dir: '桌面',
  output_dir_is_default: true,
  conflict_policy: 'rename',
  max_concurrency: 2,
  default_cad_quality: 'standard',
  default_stl_ascii: false,
  drop_behavior: 'manual',
  auto_preset_id: null,
  notify_on_complete: true,
  auto_open_output: false,
  history_enabled: true,
  history_limit: '200',
  close_behavior: 'ask',
  shortcuts: { ...DEFAULT_SHORTCUTS },
  presets: [],
};

const MAX_LOG_LINES = 500;
const TERMINAL_JOB_STATES = new Set(['succeeded', 'failed', 'cancelled']);

export function resolveEffectiveTheme(theme: AppSettings['theme']): 'dark' | 'light' {
  if (theme === 'dark' || theme === 'light') {
    return theme;
  }
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }
  return 'dark';
}

export function applyThemeToDocument(
  settings: Pick<
    AppSettings,
    'theme' | 'accent' | 'show_blueprint_grid' | 'enable_glass' | 'compact_mode'
  >,
): void {
  if (typeof document === 'undefined') {
    return;
  }
  const root = document.documentElement;
  root.setAttribute('data-theme', resolveEffectiveTheme(settings.theme));
  root.setAttribute('data-accent', settings.accent);
  root.setAttribute('data-grid', settings.show_blueprint_grid ? 'on' : 'off');
  root.setAttribute('data-glass', settings.enable_glass ? 'on' : 'off');
  root.setAttribute('data-density', settings.compact_mode ? 'compact' : 'comfortable');
}

function mergeJobSnapshot(incoming: JobOut, existing?: JobOut | null): JobOut {
  if (!existing) {
    return incoming;
  }
  if (TERMINAL_JOB_STATES.has(existing.state) && !TERMINAL_JOB_STATES.has(incoming.state)) {
    return existing;
  }
  if (!TERMINAL_JOB_STATES.has(incoming.state) && incoming.progress < existing.progress) {
    return { ...incoming, progress: existing.progress };
  }
  return incoming;
}

function extractFileName(path: string): string {
  const parts = path.split(/[/\\]/);
  return parts[parts.length - 1] || path;
}

function recomputeBatchSummary(batch: BatchOut, jobs: JobOut[]): BatchOut {
  const errorCount = batch.errors.length;
  const total = Math.max(batch.total, jobs.length + errorCount);
  const succeeded = jobs.filter((j) => j.state === 'succeeded').length;
  const failed = jobs.filter((j) => j.state === 'failed').length + errorCount;
  const cancelled = jobs.filter((j) => j.state === 'cancelled').length;
  const completed = succeeded + failed + cancelled;
  const running = jobs.some((j) => j.state === 'running' || j.state === 'queued');

  let state: BatchState;
  if (running) {
    state = 'running';
  } else if (total === 0 || succeeded === total) {
    state = 'completed';
  } else if (cancelled === jobs.length && failed === 0) {
    state = 'cancelled';
  } else if (succeeded > 0) {
    state = 'partial';
  } else {
    state = 'failed';
  }

  const jobProgressSum = jobs.reduce(
    (sum, j) => sum + (TERMINAL_JOB_STATES.has(j.state) ? 1 : Math.max(0, Math.min(1, j.progress))),
    0,
  );
  const progress = total > 0 ? Math.min(1, (jobProgressSum + errorCount) / total) : 1;

  return {
    ...batch,
    state,
    total,
    completed,
    succeeded,
    failed,
    cancelled,
    progress,
    jobs,
    finished_at: running ? null : batch.finished_at ?? Date.now(),
  };
}

function computeBatchTargets(validInspections: InspectResponse[]): TargetOption[] {
  const primary = validInspections[0];
  if (!primary) {
    return [];
  }
  if (validInspections.length === 1) {
    return primary.targets;
  }

  const restSets = validInspections
    .slice(1)
    .map((ins) => new Map(ins.targets.map((t) => [t.format.id, t])));

  const common = primary.targets.filter((target) =>
    restSets.every((m) => m.has(target.format.id)),
  );

  if (common.length > 0) {
    return common.map((target) => {
      const allAvailable =
        target.available && restSets.every((m) => m.get(target.format.id)?.available === true);
      return allAvailable ? target : { ...target, available: false };
    });
  }

  const seen = new Set<string>();
  const union: TargetOption[] = [];
  for (const ins of validInspections) {
    for (const target of ins.targets) {
      if (!seen.has(target.format.id)) {
        seen.add(target.format.id);
        union.push(target);
      }
    }
  }
  return union;
}

export type AppState = {
  // v2.0 Shell, Navigation & Settings
  activePage: NavPage;
  sidebarCollapsed: boolean;
  settings: AppSettings;
  settingsLoaded: boolean;
  closeDialogOpen: boolean;

  // v2.0 Multi-File Workspace Queue & History
  workspaceItems: WorkspaceItem[];
  activeBatch: BatchOut | null;
  history: HistoryRecord[];
  historyTotal: number;
  historyLoading: boolean;

  // v1.x State (preserved intact for backward compatibility & existing tests)
  stage: AppStage;
  isDraggingOver: boolean;
  formats: FormatInfo[];
  engines: EngineOut[];
  enginesLoading: boolean;
  engineDrawerOpen: boolean;
  outputDir: string;
  outputDirIsDefault: boolean;
  lastSourcePath: string | null;
  inspection: InspectResponse | null;
  batchPaths: string[];
  batchInvalidCount: number;
  batchId: string | null;
  batchTargetFormat: string | null;
  batchJobs: JobOut[];
  batchErrors: BatchItemError[];
  selectedCategory: CategoryFilter;
  hoveredTargetId: string | null;
  cadQuality: CadQuality;
  stlAscii: boolean;
  activeJob: JobOut | null;
  logs: JobLogPayload[];
  error: ErrorOut | null;

  // v2.0 Actions
  setActivePage: (page: NavPage) => void;
  toggleSidebar: () => void;
  loadSettings: () => Promise<AppSettings>;
  updateSettings: (patch: AppSettingsPatch) => Promise<AppSettings>;
  resetSettings: () => Promise<AppSettings>;
  setCloseDialogOpen: (open: boolean) => void;
  confirmCloseAction: (action: 'tray' | 'exit', remember: boolean) => Promise<void>;
  setDraggingOver: (dragging: boolean) => void;
  addFilesToWorkspace: (paths: string[]) => Promise<void>;
  removeWorkspaceItem: (id: string) => void;
  clearWorkspace: () => void;
  clearCompletedWorkspaceItems: () => void;
  setWorkspaceItemTarget: (id: string, targetFormat: string) => void;
  setWorkspaceItemOptions: (id: string, options: Record<string, unknown>) => void;
  setAllCompatibleTargets: (targetFormat: string, options?: Record<string, unknown>, category?: Category) => void;
  startWorkspaceBatch: (ids?: ReadonlySet<string>) => Promise<void>;
  cancelWorkspaceBatch: () => Promise<void>;
  retryFailedWorkspaceItems: (id?: string) => Promise<void>;
  applyPresetToPaths: (preset: QuickPreset, paths: string[]) => Promise<void>;
  loadHistory: (query?: HistoryQuery) => Promise<void>;
  deleteHistoryItem: (id: string) => Promise<void>;
  clearAllHistory: () => Promise<number>;
  cleanupMissingHistory: () => Promise<number>;

  // v1.x Actions & Aliases
  init: () => Promise<void>;
  bootstrap: () => Promise<void>;
  reset: () => void;
  setDragging: (dragging: boolean) => void;
  setEngineDrawerOpen: (open: boolean) => void;
  rescanEngines: () => Promise<void>;
  refreshOutputDir: () => Promise<void>;
  updateOutputDir: (path: string | null) => Promise<{ ok: boolean; error?: string }>;
  pickOutputDir: () => Promise<string | null>;
  openFileDialog: (multiple?: boolean) => Promise<string[]>;
  inspectFile: (path: string) => Promise<void>;
  inspectFiles: (paths: string[]) => Promise<void>;
  selectCategory: (category: CategoryFilter) => void;
  setHoveredTarget: (targetFormatId: string | null) => void;
  setCadQuality: (quality: CadQuality) => void;
  setStlAscii: (ascii: boolean) => void;
  createJob: (req: JobCreate) => Promise<JobOut>;
  createBatchJobs: (req: BatchJobCreate) => Promise<BatchJobOut>;
  cancelJob: (id: string) => Promise<void>;
  reveal: (path: string) => Promise<void>;
  startConversion: (target: TargetOption) => Promise<void>;
  cancelActiveJob: () => Promise<void>;
  cancelBatchJob: (jobId: string) => Promise<void>;
  cancelAllBatchJobs: () => Promise<void>;
  revealOutput: () => Promise<string | null>;
  revealPath: (path: string) => Promise<string | null>;
  backToTargets: () => void;
  resetToIdle: () => void;
  retryLast: () => Promise<void>;
  handleEvent: (event: ServerEvent) => void;
};

function createStoreConfig(api: EngiBridgeApi) {
  let unsubscribe: (() => void) | null = null;
  let mediaListenerBound = false;
  let workspaceSeq = 0;
  let lastHistoryQuery: HistoryQuery | undefined;
  const earlyJobEvents = new Map<string, JobOut>();
  const completedSideEffectsDone = new Set<string>();

  const defaultOptionsFromSettings = (settings: AppSettings): Record<string, unknown> => ({
    cad_quality: settings.default_cad_quality,
    stl_ascii: settings.default_stl_ascii,
  });

  return (
    set: StoreApi<AppState>['setState'],
    get: StoreApi<AppState>['getState'],
  ): AppState => ({
    // v2.0 defaults
    activePage: 'workspace',
    sidebarCollapsed: false,
    settings: {
      ...DEFAULT_APP_SETTINGS,
      shortcuts: { ...DEFAULT_SHORTCUTS },
      presets: [],
    },
    settingsLoaded: false,
    closeDialogOpen: false,
    workspaceItems: [],
    activeBatch: null,
    history: [],
    historyTotal: 0,
    historyLoading: false,

    // v1.x defaults
    stage: 'idle',
    isDraggingOver: false,
    formats: [],
    engines: [],
    enginesLoading: false,
    engineDrawerOpen: false,
    outputDir: '桌面',
    outputDirIsDefault: true,
    lastSourcePath: null,
    inspection: null,
    batchPaths: [],
    batchInvalidCount: 0,
    batchId: null,
    batchTargetFormat: null,
    batchJobs: [],
    batchErrors: [],
    selectedCategory: 'all',
    hoveredTargetId: null,
    cadQuality: 'standard',
    stlAscii: false,
    activeJob: null,
    logs: [],
    error: null,

    setActivePage(page) {
      set({ activePage: page });
    },

    toggleSidebar() {
      set((prev) => ({ sidebarCollapsed: !prev.sidebarCollapsed }));
    },

    async loadSettings() {
      const loaded = await api.getSettings();
      const merged: AppSettings = {
        ...DEFAULT_APP_SETTINGS,
        ...loaded,
        shortcuts: { ...DEFAULT_SHORTCUTS, ...(loaded.shortcuts ?? {}) },
        presets: Array.isArray(loaded.presets) ? loaded.presets : [],
      };
      set({
        settings: merged,
        settingsLoaded: true,
        outputDir: merged.output_dir,
        outputDirIsDefault: merged.output_dir_is_default,
        cadQuality: merged.default_cad_quality,
        stlAscii: merged.default_stl_ascii,
      });
      applyThemeToDocument(merged);
      return merged;
    },

    async updateSettings(patch) {
      const updated = await api.updateSettings(patch);
      const merged: AppSettings = {
        ...DEFAULT_APP_SETTINGS,
        ...updated,
        shortcuts: { ...DEFAULT_SHORTCUTS, ...(updated.shortcuts ?? {}) },
        presets: Array.isArray(updated.presets) ? updated.presets : [],
      };
      set({
        settings: merged,
        settingsLoaded: true,
        outputDir: merged.output_dir,
        outputDirIsDefault: merged.output_dir_is_default,
        cadQuality: merged.default_cad_quality,
        stlAscii: merged.default_stl_ascii,
      });
      applyThemeToDocument(merged);
      return merged;
    },

    async resetSettings() {
      const resetValue = await api.resetSettings();
      const merged: AppSettings = {
        ...DEFAULT_APP_SETTINGS,
        ...resetValue,
        shortcuts: { ...DEFAULT_SHORTCUTS, ...(resetValue.shortcuts ?? {}) },
        presets: Array.isArray(resetValue.presets) ? resetValue.presets : [],
      };
      set({
        settings: merged,
        settingsLoaded: true,
        outputDir: merged.output_dir,
        outputDirIsDefault: merged.output_dir_is_default,
        cadQuality: merged.default_cad_quality,
        stlAscii: merged.default_stl_ascii,
      });
      applyThemeToDocument(merged);
      return merged;
    },

    setCloseDialogOpen(open) {
      set({ closeDialogOpen: open });
    },

    async confirmCloseAction(action, remember) {
      set({ closeDialogOpen: false });
      if (remember) {
        try {
          await get().updateSettings({ close_behavior: action });
        } catch {
          // Proceed with window action even if settings persistence fails
        }
      }
      if (action === 'tray') {
        api.windowControls.minimizeToTray();
      } else {
        api.windowControls.quitApp();
      }
    },

    setDraggingOver(dragging) {
      get().setDragging(dragging);
    },

    async addFilesToWorkspace(rawPaths) {
      const cleaned = Array.from(new Set(rawPaths.map((p) => p.trim()).filter(Boolean)));
      if (cleaned.length === 0) {
        return;
      }
      const existingPaths = new Set(get().workspaceItems.map((item) => item.sourcePath));
      const newPaths = cleaned.filter((p) => !existingPaths.has(p));
      if (newPaths.length === 0) {
        set({ isDraggingOver: false });
        return;
      }

      const currentSettings = get().settings;
      const baseOptions = defaultOptionsFromSettings(currentSettings);
      const placeholders: WorkspaceItem[] = newPaths.map((sourcePath) => {
        workspaceSeq += 1;
        return {
          id: `ws-${workspaceSeq}-${Date.now()}`,
          sourcePath,
          fileName: extractFileName(sourcePath),
          sizeBytes: 0,
          inspect: null,
          inspectError: null,
          targetFormat: null,
          options: { ...baseOptions },
          job: null,
        };
      });

      set((prev) => ({
        isDraggingOver: false,
        workspaceItems: [...prev.workspaceItems, ...placeholders],
      }));

      const settled = await Promise.allSettled(
        placeholders.map(async (item) => {
          const res = await api.inspect(item.sourcePath);
          return { id: item.id, res };
        }),
      );

      const inspectedById = new Map<
        string,
        { inspect: InspectResponse | null; error: string | null }
      >();
      const lang = get().settings.language;

      settled.forEach((result, idx) => {
        const placeholder = placeholders[idx];
        if (!placeholder) {
          return;
        }
        if (result.status === 'fulfilled') {
          const res = result.value.res;
          if (!res.source_format || !res.detection.format_id) {
            inspectedById.set(placeholder.id, {
              inspect: res,
              error: translate(lang, 'errors.detectionFailed', { name: res.file_name }),
            });
          } else {
            inspectedById.set(placeholder.id, { inspect: res, error: null });
          }
        } else {
          const reason =
            result.reason instanceof Error ? result.reason.message : String(result.reason);
          inspectedById.set(placeholder.id, {
            inspect: null,
            error: reason || translate(lang, 'errors.inspectException'),
          });
        }
      });

      const latestSettings = get().settings;
      const autoPreset =
        latestSettings.drop_behavior === 'auto_with_preset' && latestSettings.auto_preset_id
          ? latestSettings.presets.find((p) => p.id === latestSettings.auto_preset_id) ?? null
          : null;

      const autoMatched = new Set<string>();

      set((prev) => ({
        workspaceItems: prev.workspaceItems.map((item) => {
          const outcome = inspectedById.get(item.id);
          if (!outcome) {
            return item;
          }
          const res = outcome.inspect;
          if (!res || outcome.error) {
            return {
              ...item,
              inspect: res,
              sizeBytes: res?.size_bytes ?? item.sizeBytes,
              fileName: res?.file_name ?? item.fileName,
              inspectError: outcome.error,
              targetFormat: null,
            };
          }

          const preferred = res.source_format?.id === 'pdf' ? 'docx'
            : res.source_format?.id === 'docx' ? 'pdf' : null;
          let chosenTarget = res.targets.find((t) => t.available && t.format.id === preferred)?.format.id
            ?? res.targets.find((t) => t.available)?.format.id ?? null;
          let nextOptions = { ...item.options };

          if (autoPreset && res.source_format && (
            !autoPreset.source_categories.length ||
            autoPreset.source_categories.includes(res.source_format.category)
          )) {
            const presetTarget = res.targets.find(
              (t) => t.format.id === autoPreset.target_format && t.available,
            );
            if (presetTarget) {
              chosenTarget = presetTarget.format.id;
              nextOptions = { ...nextOptions, ...autoPreset.options };
              autoMatched.add(item.id);
            }
          }

          return {
            ...item,
            fileName: res.file_name,
            sizeBytes: res.size_bytes,
            inspect: res,
            inspectError: null,
            targetFormat: chosenTarget,
            options: nextOptions,
          };
        }),
      }));

      if (autoMatched.size > 0) {
        await get().startWorkspaceBatch(autoMatched);
      }
    },

    removeWorkspaceItem(id) {
      set((prev) => ({
        workspaceItems: prev.workspaceItems.filter((item) => item.id !== id),
      }));
    },

    clearWorkspace() {
      earlyJobEvents.clear();
      set({ workspaceItems: [], activeBatch: null });
    },

    clearCompletedWorkspaceItems() {
      set((prev) => ({
        workspaceItems: prev.workspaceItems.filter((item) => item.job?.state !== 'succeeded'),
      }));
    },

    setWorkspaceItemTarget(id, targetFormat) {
      set((prev) => ({
        workspaceItems: prev.workspaceItems.map((item) =>
          item.id === id
            ? {
                ...item,
                targetFormat,
                job:
                  item.job && TERMINAL_JOB_STATES.has(item.job.state)
                    ? null
                    : item.job,
              }
            : item,
        ),
      }));
    },

    setWorkspaceItemOptions(id, options) {
      set((prev) => ({
        workspaceItems: prev.workspaceItems.map((item) =>
          item.id === id && (!item.job || TERMINAL_JOB_STATES.has(item.job.state))
            ? { ...item, options: { ...item.options, ...options }, job: null }
            : item,
        ),
      }));
    },

    setAllCompatibleTargets(targetFormat, options, category) {
      set((prev) => ({
        workspaceItems: prev.workspaceItems.map((item) => {
          if (item.job && (item.job.state === 'running' || item.job.state === 'queued')) {
            return item;
          }
          if (category && item.inspect?.source_format?.category !== category) return item;
          const supported = item.inspect?.targets.some(
            (t) => t.format.id === targetFormat && t.available,
          );
          if (!supported) {
            return item;
          }
          return {
            ...item,
            targetFormat,
            options: options ? { ...item.options, ...options } : item.options,
            job:
              item.job && TERMINAL_JOB_STATES.has(item.job.state)
                ? null
                : item.job,
          };
        }),
      }));
    },

    async startWorkspaceBatch(ids) {
      const items = get().workspaceItems;
      const runnable = items.filter((item) => {
        if (ids && !ids.has(item.id)) return false;
        if (!item.inspect?.source_format || !item.targetFormat) {
          return false;
        }
        const targetOpt = item.inspect.targets.find(
          (t) => t.format.id === item.targetFormat && t.available,
        );
        if (!targetOpt) {
          return false;
        }
        if (
          item.job &&
          (item.job.state === 'running' ||
            item.job.state === 'queued' ||
            item.job.state === 'succeeded')
        ) {
          return false;
        }
        return true;
      });

      if (runnable.length === 0) {
        return;
      }

      const payloadItems: MixedBatchItem[] = runnable.map((item) => {
        const targetOpt = item.inspect?.targets.find((t) => t.format.id === item.targetFormat);
        return {
          source_path: item.sourcePath,
          target_format: item.targetFormat as string,
          route_id: targetOpt?.route.id,
          options: item.options,
        };
      });

      const batch = await api.createMixedBatch({ items: payloadItems });

      const jobsByKey = new Map<string, JobOut[]>();
      for (const rawJob of batch.jobs) {
        const merged = mergeJobSnapshot(rawJob, earlyJobEvents.get(rawJob.id));
        const key = `${merged.source_path}::${merged.target_format}`;
        const list = jobsByKey.get(key) ?? [];
        list.push(merged);
        jobsByKey.set(key, list);
      }

      const errorsByPath = new Map<string, BatchItemError>(
        batch.errors.map((err) => [err.source_path, err]),
      );

      const mergedJobs = batch.jobs.map((j) => mergeJobSnapshot(j, earlyJobEvents.get(j.id)));
      const nextBatch = recomputeBatchSummary(batch, mergedJobs);

      set((prev) => ({
        activeBatch: nextBatch,
        workspaceItems: prev.workspaceItems.map((item) => {
          const key = `${item.sourcePath}::${item.targetFormat ?? ''}`;
          const matchedList = jobsByKey.get(key);
          if (matchedList && matchedList.length > 0) {
            const assigned = matchedList.shift() ?? null;
            return assigned ? { ...item, job: assigned, inspectError: null } : item;
          }
          const itemErr = errorsByPath.get(item.sourcePath);
          if (itemErr) {
            return { ...item, inspectError: itemErr.error.message };
          }
          return item;
        }),
      }));
    },

    async cancelWorkspaceBatch() {
      const currentBatch = get().activeBatch;
      if (currentBatch) {
        try {
          const cancelled = await api.cancelBatch(currentBatch.batch_id);
          const byId = new Map(cancelled.jobs.map((j) => [j.id, j]));
          set((prev) => ({
            activeBatch: cancelled,
            workspaceItems: prev.workspaceItems.map((item) =>
              item.job && byId.has(item.job.id)
                ? { ...item, job: byId.get(item.job.id) ?? item.job }
                : item,
            ),
          }));
          return;
        } catch {
          // Fall through to per-job cancel if batch endpoint is unavailable
        }
      }
      const runningJobs = get()
        .workspaceItems.map((i) => i.job)
        .filter((j): j is JobOut => Boolean(j && (j.state === 'running' || j.state === 'queued')));
      await Promise.allSettled(runningJobs.map((j) => api.cancelJob(j.id)));
    },

    async retryFailedWorkspaceItems(id) {
      const failedItems = get().workspaceItems.filter(
        (item) =>
          (!id || item.id === id) &&
          item.inspect?.source_format &&
          item.targetFormat &&
          (item.job?.state === 'failed' || item.job?.state === 'cancelled'),
      );
      if (failedItems.length === 0) {
        return;
      }
      const failedIds = new Set(failedItems.map((i) => i.id));
      set((prev) => ({
        workspaceItems: prev.workspaceItems.map((item) =>
          failedIds.has(item.id) ? { ...item, job: null, inspectError: null } : item,
        ),
      }));
      await get().startWorkspaceBatch(failedIds);
    },

    async applyPresetToPaths(preset, paths) {
      const cleaned = Array.from(new Set(paths.map((p) => p.trim()).filter(Boolean)));
      if (cleaned.length === 0) {
        return;
      }

      // Add & inspect any files not yet in workspace (temporarily avoid double auto-start if drop_behavior is auto)
      const prevDropBehavior = get().settings.drop_behavior;
      if (prevDropBehavior === 'auto_with_preset') {
        set((prev) => ({
          settings: { ...prev.settings, drop_behavior: 'manual' },
        }));
      }
      try {
        await get().addFilesToWorkspace(cleaned);
      } finally {
        if (prevDropBehavior === 'auto_with_preset') {
          set((prev) => ({
            settings: { ...prev.settings, drop_behavior: prevDropBehavior },
          }));
        }
      }

      const pathSet = new Set(cleaned);
      const compatible = new Set<string>();

      set((prev) => ({
        activePage: 'workspace',
        workspaceItems: prev.workspaceItems.map((item) => {
          const category = item.inspect?.source_format?.category;
          if (
            !pathSet.has(item.sourcePath) || !category ||
            (preset.source_categories.length && !preset.source_categories.includes(category)) ||
            (item.job && !TERMINAL_JOB_STATES.has(item.job.state))
          ) {
            return item;
          }
          const match = item.inspect?.targets.find(
            (t) => t.format.id === preset.target_format && t.available,
          );
          if (!match) {
            return item;
          }
          compatible.add(item.id);
          return {
            ...item,
            targetFormat: preset.target_format,
            options: { ...item.options, ...preset.options },
            job: null,
          };
        }),
      }));

      if (compatible.size > 0) {
        await get().startWorkspaceBatch(compatible);
      } else {
        const lang = get().settings.language;
        toast.warning(
          translate(lang, 'toast.presetNoMatch', { format: preset.target_format.toUpperCase() }),
        );
      }
    },

    async loadHistory(query) {
      lastHistoryQuery = query ?? lastHistoryQuery;
      set({ historyLoading: true });
      try {
        const res = await api.getHistory(lastHistoryQuery);
        set({
          history: res.items,
          historyTotal: res.total,
          historyLoading: false,
        });
      } catch {
        set({ historyLoading: false });
      }
    },

    async deleteHistoryItem(id) {
      await api.deleteHistory(id);
      set((prev) => ({
        history: prev.history.filter((item) => item.id !== id),
        historyTotal: Math.max(0, prev.historyTotal - 1),
      }));
    },

    async clearAllHistory() {
      const res = await api.clearHistory();
      set({ history: [], historyTotal: 0 });
      return res.removed;
    },

    async cleanupMissingHistory() {
      const res = await api.cleanupMissingHistory();
      await get().loadHistory();
      return res.removed;
    },

    async init() {
      if (!unsubscribe) {
        unsubscribe = api.subscribe((event) => {
          get().handleEvent(event);
        });
      }
      if (
        !mediaListenerBound &&
        typeof window !== 'undefined' &&
        typeof window.matchMedia === 'function'
      ) {
        mediaListenerBound = true;
        const media = window.matchMedia('(prefers-color-scheme: dark)');
        const onSchemeChange = () => {
          if (get().settings.theme === 'system') {
            applyThemeToDocument(get().settings);
          }
        };
        if (typeof media.addEventListener === 'function') {
          media.addEventListener('change', onSchemeChange);
        }
      }

      const [formats, engines, out, loadedSettings] = await Promise.all([
        api.listFormats(),
        api.listEngines(),
        api.getOutputDir(),
        api.getSettings().catch(() => null),
      ]);

      const mergedSettings: AppSettings = loadedSettings
        ? {
            ...DEFAULT_APP_SETTINGS,
            ...loadedSettings,
            shortcuts: { ...DEFAULT_SHORTCUTS, ...(loadedSettings.shortcuts ?? {}) },
            presets: Array.isArray(loadedSettings.presets) ? loadedSettings.presets : [],
          }
        : {
            ...get().settings,
            output_dir: out.path,
            output_dir_is_default: out.is_default ?? true,
          };

      set({
        formats,
        engines,
        outputDir: mergedSettings.output_dir || out.path,
        outputDirIsDefault: loadedSettings ? mergedSettings.output_dir_is_default : (out.is_default ?? true),
        cadQuality: mergedSettings.default_cad_quality,
        stlAscii: mergedSettings.default_stl_ascii,
        settings: mergedSettings,
        settingsLoaded: true,
      });

      applyThemeToDocument(mergedSettings);

      if (mergedSettings.history_enabled) {
        void get().loadHistory();
      }
    },

    async bootstrap() {
      await get().init();
    },

    reset() {
      get().resetToIdle();
    },

    setDragging(dragging) {
      const current = get().stage;
      if (dragging) {
        if (current === 'idle') {
          set({ stage: 'dragging', isDraggingOver: true });
        } else {
          set({ isDraggingOver: true });
        }
      } else {
        if (current === 'dragging') {
          set({ stage: get().inspection ? 'ready' : 'idle', isDraggingOver: false });
        } else {
          set({ isDraggingOver: false });
        }
      }
    },

    setEngineDrawerOpen(open) {
      set({ engineDrawerOpen: open });
    },

    async rescanEngines() {
      set({ enginesLoading: true });
      try {
        const engines = await api.rescanEngines();
        set({ engines, enginesLoading: false });
      } catch {
        set({ enginesLoading: false });
      }
    },

    async refreshOutputDir() {
      const out = await api.getOutputDir();
      set((prev) => ({
        outputDir: out.path,
        outputDirIsDefault: out.is_default ?? true,
        settings: {
          ...prev.settings,
          output_dir: out.path,
          output_dir_is_default: out.is_default ?? true,
        },
      }));
    },

    async updateOutputDir(path) {
      try {
        const res = await api.setOutputDir(path);
        const isDefault = res.is_default ?? path === null;
        set((prev) => ({
          outputDir: res.path,
          outputDirIsDefault: isDefault,
          settings: {
            ...prev.settings,
            output_dir: res.path,
            output_dir_is_default: isDefault,
          },
        }));
        return { ok: true };
      } catch (err) {
        return { ok: false, error: err instanceof Error ? err.message : String(err) };
      }
    },

    async pickOutputDir() {
      const picked = await api.chooseOutputDir();
      if (picked) {
        await get().updateOutputDir(picked);
      }
      return picked;
    },

    async openFileDialog(multiple = true) {
      return api.openFileDialog(multiple);
    },

    async createJob(req) {
      return api.createJob(req);
    },

    async createBatchJobs(req) {
      return api.createBatchJobs(req);
    },

    async cancelJob(id) {
      await api.cancelJob(id);
    },

    async reveal(path) {
      await api.reveal(path);
    },

    async inspectFile(path) {
      earlyJobEvents.clear();
      set({
        stage: 'inspecting',
        isDraggingOver: false,
        lastSourcePath: path,
        batchPaths: [],
        batchInvalidCount: 0,
        batchId: null,
        batchTargetFormat: null,
        batchJobs: [],
        batchErrors: [],
        error: null,
        activeJob: null,
        logs: [],
        hoveredTargetId: null,
        selectedCategory: 'all',
      });
      try {
        const res = await api.inspect(path);
        if (!res.source_format || !res.detection.format_id) {
          set({
            stage: 'error',
            inspection: res,
            error: {
              code: 'DETECTION_FAILED',
              message: `无法识别文件「${res.file_name}」的工程格式。`,
              hint: '请拖入支持的 CAD、三维网格、CAE 仿真、二维图纸或科学计算数据文件。',
              details: res.detection.notes,
            },
          });
          return;
        }
        const firstAvailable = res.targets.find((t) => t.available)?.format.id ?? null;
        set({
          stage: 'ready',
          inspection: res,
          hoveredTargetId: firstAvailable,
        });
      } catch (err) {
        const detail = err instanceof Error ? err.message : String(err);
        set({
          stage: 'error',
          error: {
            code: 'INTERNAL',
            message: '文件识别过程发生异常。',
            hint: '请确认文件存在且未被其他程序独占锁定后重试。',
            details: detail,
          },
        });
      }
    },

    async inspectFiles(rawPaths) {
      const cleaned = Array.from(new Set(rawPaths.map((p) => p.trim()).filter(Boolean)));
      if (cleaned.length === 0) {
        return;
      }
      const firstPath = cleaned[0];
      if (cleaned.length === 1 && firstPath) {
        await get().inspectFile(firstPath);
        return;
      }

      earlyJobEvents.clear();
      set({
        stage: 'inspecting',
        isDraggingOver: false,
        lastSourcePath: cleaned[0] ?? null,
        batchPaths: cleaned,
        batchInvalidCount: 0,
        batchId: null,
        batchTargetFormat: null,
        batchJobs: [],
        batchErrors: [],
        error: null,
        activeJob: null,
        logs: [],
        hoveredTargetId: null,
        selectedCategory: 'all',
      });

      const settled = await Promise.allSettled(cleaned.map((p) => api.inspect(p)));
      const validInspections: InspectResponse[] = [];
      let invalidCount = 0;

      for (const item of settled) {
        if (item.status === 'fulfilled' && item.value.source_format && item.value.detection.format_id) {
          validInspections.push(item.value);
        } else {
          invalidCount += 1;
        }
      }

      const primary = validInspections[0];
      if (!primary) {
        set({
          stage: 'error',
          inspection: null,
          batchInvalidCount: invalidCount,
          error: {
            code: 'DETECTION_FAILED',
            message: `拖入的 ${cleaned.length} 个文件均无法识别为受支持的工程格式。`,
            hint: '请拖入支持的 CAD、三维网格、CAE 仿真、二维图纸或工程数据文件。',
            details: cleaned.join('\n'),
          },
        });
        return;
      }

      const commonTargets = computeBatchTargets(validInspections);
      const totalBytes = validInspections.reduce((acc, item) => acc + item.size_bytes, 0);
      const mergedInspection: InspectResponse = {
        ...primary,
        size_bytes: totalBytes,
        targets: commonTargets,
      };
      const firstAvailable = commonTargets.find((t) => t.available)?.format.id ?? null;

      set({
        stage: 'ready',
        inspection: mergedInspection,
        batchPaths: cleaned,
        batchInvalidCount: invalidCount,
        hoveredTargetId: firstAvailable,
      });
    },

    selectCategory(category) {
      set({ selectedCategory: category });
    },

    setHoveredTarget(targetFormatId) {
      set({ hoveredTargetId: targetFormatId });
    },

    setCadQuality(quality) {
      set({ cadQuality: quality });
    },

    setStlAscii(ascii) {
      set({ stlAscii: ascii });
    },

    async startConversion(target) {
      const state = get();
      const inspection = state.inspection;
      if (!inspection || !target.available) {
        return;
      }

      const isCadToMesh =
        inspection.source_format?.category === 'cad' && target.format.category === 'mesh';
      const isTargetStl = target.format.id === 'stl';
      const options: Record<string, unknown> =
        isCadToMesh || isTargetStl
          ? { cad_quality: state.cadQuality, stl_ascii: state.stlAscii }
          : {};

      if (state.batchPaths.length >= 2) {
        earlyJobEvents.clear();
        set({
          stage: 'batch',
          batchId: null,
          batchTargetFormat: target.format.id,
          batchJobs: [],
          batchErrors: [],
          error: null,
          activeJob: null,
          logs: [],
        });
        try {
          const res = await api.createBatchJobs({
            source_paths: state.batchPaths,
            target_format: target.format.id,
            options,
          });
          const mergedJobs = res.jobs.map((job) =>
            mergeJobSnapshot(job, earlyJobEvents.get(job.id)),
          );
          set({
            stage: 'batch',
            batchId: res.batch_id,
            batchTargetFormat: res.target_format,
            batchJobs: mergedJobs,
            batchErrors: res.errors,
          });
        } catch (err) {
          const detail = err instanceof Error ? err.message : String(err);
          set({
            stage: 'error',
            error: {
              code: 'CONVERSION_FAILED',
              message: '无法启动批量转换队列。',
              hint: '请检查源文件及目标引擎状态后重试。',
              details: detail,
            },
          });
        }
        return;
      }

      earlyJobEvents.clear();
      set({
        stage: 'converting',
        error: null,
        logs: [
          {
            job_id: 'pending',
            level: 'info',
            message: `开始转换 ${inspection.file_name} → ${target.format.label}`,
            ts: Date.now(),
          },
        ],
      });
      try {
        const job = await api.createJob({
          source_path: inspection.source_path,
          target_format: target.format.id,
          route_id: target.route.id,
          options,
        });
        const merged = mergeJobSnapshot(job, earlyJobEvents.get(job.id));
        const nextStage: AppStage =
          merged.state === 'succeeded'
            ? 'done'
            : merged.state === 'failed'
              ? 'error'
              : merged.state === 'cancelled'
                ? 'ready'
                : 'converting';
        set({ activeJob: merged, stage: nextStage });
      } catch (err) {
        const detail = err instanceof Error ? err.message : String(err);
        set({
          stage: 'error',
          error: {
            code: 'CONVERSION_FAILED',
            message: '无法启动转换任务。',
            hint: '请检查目标引擎状态后重试。',
            details: detail,
          },
        });
      }
    },

    async cancelActiveJob() {
      const job = get().activeJob;
      if (!job) {
        return;
      }
      await api.cancelJob(job.id);
    },

    async cancelBatchJob(jobId) {
      await api.cancelJob(jobId);
    },

    async cancelAllBatchJobs() {
      const active = get().batchJobs.filter(
        (j) => j.state === 'queued' || j.state === 'running',
      );
      await Promise.allSettled(active.map((j) => api.cancelJob(j.id)));
    },

    async revealOutput() {
      const outPath = get().activeJob?.primary_output;
      if (!outPath) {
        return null;
      }
      await api.reveal(outPath);
      return outPath;
    },

    async revealPath(path) {
      if (!path) {
        return null;
      }
      await api.reveal(path);
      return path;
    },

    backToTargets() {
      if (get().inspection) {
        set({ stage: 'ready', error: null });
      } else {
        set({ stage: 'idle', error: null });
      }
    },

    resetToIdle() {
      earlyJobEvents.clear();
      set({
        stage: 'idle',
        isDraggingOver: false,
        inspection: null,
        batchPaths: [],
        batchInvalidCount: 0,
        batchId: null,
        batchTargetFormat: null,
        batchJobs: [],
        batchErrors: [],
        selectedCategory: 'all',
        hoveredTargetId: null,
        activeJob: null,
        logs: [],
        error: null,
      });
    },

    async retryLast() {
      const state = get();
      if (state.batchPaths.length >= 2) {
        await state.inspectFiles(state.batchPaths);
      } else if (state.lastSourcePath) {
        await state.inspectFile(state.lastSourcePath);
      } else {
        state.resetToIdle();
      }
    },

    handleEvent(event) {
      switch (event.type) {
        case 'window.close_requested': {
          set({ closeDialogOpen: true });
          break;
        }
        case 'file.dropped': {
          const paths = event.payload.paths;
          if (paths.length > 0) {
            void get().addFilesToWorkspace(paths);
          }
          if (paths.length >= 2) {
            void get().inspectFiles(paths);
          } else if (paths.length === 1 && paths[0]) {
            void get().inspectFile(paths[0]);
          }
          break;
        }
        case 'engines.updated': {
          set({ engines: event.payload });
          break;
        }
        case 'batch.updated': {
          const incomingBatch = event.payload;
          const byId = new Map(incomingBatch.jobs.map((j) => [j.id, j]));
          set((prev) => ({
            activeBatch: incomingBatch,
            workspaceItems: prev.workspaceItems.map((item) => {
              if (item.job && byId.has(item.job.id)) {
                return {
                  ...item,
                  job: mergeJobSnapshot(byId.get(item.job.id) as JobOut, item.job),
                };
              }
              return item;
            }),
          }));
          break;
        }
        case 'job.created':
        case 'job.progress':
        case 'job.succeeded':
        case 'job.failed':
        case 'job.cancelled': {
          const incoming = event.payload;
          earlyJobEvents.set(
            incoming.id,
            mergeJobSnapshot(incoming, earlyJobEvents.get(incoming.id)),
          );

          const current = get();

          // Update v2.0 workspaceItems & activeBatch when matching
          const hasMatchingWorkspaceItem = current.workspaceItems.some(
            (item) =>
              item.job?.id === incoming.id ||
              (!item.job &&
                item.sourcePath === incoming.source_path &&
                item.targetFormat === incoming.target_format),
          );
          if (hasMatchingWorkspaceItem || current.activeBatch?.jobs.some((j) => j.id === incoming.id)) {
            set((prev) => {
              const nextItems = prev.workspaceItems.map((item) => {
                if (item.job?.id === incoming.id) {
                  return { ...item, job: mergeJobSnapshot(incoming, item.job) };
                }
                if (
                  !item.job &&
                  item.sourcePath === incoming.source_path &&
                  item.targetFormat === incoming.target_format
                ) {
                  return { ...item, job: incoming };
                }
                return item;
              });

              let nextBatch = prev.activeBatch;
              if (nextBatch && nextBatch.jobs.some((j) => j.id === incoming.id)) {
                const updatedBatchJobs = nextBatch.jobs.map((j) =>
                  j.id === incoming.id ? mergeJobSnapshot(incoming, j) : j,
                );
                nextBatch = recomputeBatchSummary(nextBatch, updatedBatchJobs);
              }
              return { workspaceItems: nextItems, activeBatch: nextBatch };
            });
          }

          // Side effects on terminal job state (history refresh, toast, auto-open output)
          if (
            (event.type === 'job.succeeded' ||
              event.type === 'job.failed' ||
              event.type === 'job.cancelled') &&
            !completedSideEffectsDone.has(incoming.id)
          ) {
            completedSideEffectsDone.add(incoming.id);
            const { settings } = get();
            if (settings.history_enabled) {
              void get().loadHistory();
            }
            if (event.type === 'job.succeeded') {
              if (settings.notify_on_complete) {
                toast.success(
                  translate(settings.language, 'toast.conversionSucceeded', {
                    name: extractFileName(incoming.primary_output ?? incoming.source_path),
                  }),
                );
              }
              if (settings.auto_open_output && incoming.primary_output) {
                void api.reveal(incoming.primary_output);
              }
            } else if (event.type === 'job.failed' && settings.notify_on_complete) {
              toast.error(
                translate(settings.language, 'toast.conversionFailed', {
                  name: extractFileName(incoming.source_path),
                }),
              );
            }
          }

          // Preserve v1.x batchJobs & activeJob state machine
          const inBatch = current.batchJobs.some((j) => j.id === incoming.id);
          if (current.stage === 'batch' || inBatch) {
            if (inBatch) {
              set((prev) => ({
                batchJobs: prev.batchJobs.map((j) =>
                  j.id === incoming.id ? mergeJobSnapshot(incoming, j) : j,
                ),
              }));
            }
            return;
          }

          if (
            current.activeJob &&
            current.activeJob.id !== incoming.id &&
            current.stage !== 'converting'
          ) {
            return;
          }
          if (
            !current.activeJob &&
            current.stage !== 'converting' &&
            event.type !== 'job.created'
          ) {
            return;
          }

          if (event.type === 'job.created' || event.type === 'job.progress') {
            set({
              activeJob: mergeJobSnapshot(incoming, current.activeJob ?? undefined),
              stage: 'converting',
            });
          } else if (event.type === 'job.succeeded') {
            set({ activeJob: incoming, stage: 'done', error: null });
          } else if (event.type === 'job.failed') {
            set({
              activeJob: incoming,
              stage: 'error',
              error: incoming.error ?? {
                code: 'CONVERSION_FAILED',
                message: incoming.message || '转换失败。',
                hint: '请查看详细日志并确认源文件完整。',
                details: '',
              },
            });
          } else if (event.type === 'job.cancelled') {
            set({
              activeJob: incoming,
              stage: current.inspection ? 'ready' : 'idle',
            });
          }
          break;
        }
        case 'job.log': {
          set((prev) => {
            const next = [...prev.logs, event.payload];
            return {
              logs: next.length > MAX_LOG_LINES ? next.slice(next.length - MAX_LOG_LINES) : next,
            };
          });
          break;
        }
      }
    },
  });
}

export function createAppStore(api: EngiBridgeApi = defaultApi) {
  return createStore<AppState>()(createStoreConfig(api));
}

export const useAppStore = create<AppState>()(createStoreConfig(defaultApi));
