import type {
  AppSettings,
  AppSettingsPatch,
  BatchJobCreate,
  BatchJobOut,
  BatchOut,
  EngineOut,
  FormatInfo,
  Health,
  HistoryListOut,
  InspectResponse,
  JobCreate,
  JobOut,
  MixedBatchCreate,
  ServerEvent,
} from './types';

export type HistoryQuery = {
  q?: string;
  category?: string;
  state?: string;
  page?: number;
  page_size?: number;
};

export interface EngiBridgeApi {
  health(): Promise<Health>;
  listFormats(): Promise<FormatInfo[]>;
  listEngines(): Promise<EngineOut[]>;
  rescanEngines(): Promise<EngineOut[]>;
  getOutputDir(): Promise<{ path: string; is_default?: boolean }>;
  setOutputDir(path: string | null): Promise<{ path: string; is_default?: boolean }>;
  chooseOutputDir(): Promise<string | null>;
  getSettings(): Promise<AppSettings>;
  updateSettings(patch: AppSettingsPatch): Promise<AppSettings>;
  resetSettings(): Promise<AppSettings>;
  getHistory(query?: HistoryQuery): Promise<HistoryListOut>;
  deleteHistory(id: string): Promise<void>;
  clearHistory(): Promise<{ removed: number }>;
  cleanupMissingHistory(): Promise<{ removed: number }>;
  openLogDir(): Promise<void>;
  inspect(path: string): Promise<InspectResponse>;
  createJob(req: JobCreate): Promise<JobOut>;
  createBatchJobs(req: BatchJobCreate): Promise<BatchJobOut>;
  createMixedBatch(req: MixedBatchCreate): Promise<BatchOut>;
  cancelBatch(batchId: string): Promise<BatchOut>;
  retryBatchFailed(batchId: string): Promise<BatchOut>;
  cancelJob(id: string): Promise<void>;
  reveal(path: string): Promise<void>;
  openFileDialog(multiple?: boolean): Promise<string[]>;
  subscribe(handler: (event: ServerEvent) => void): () => void;
  windowControls: {
    minimize(): void;
    toggleMaximize(): void;
    close(): void;
    requestClose(): void;
    minimizeToTray(): void;
    quitApp(): void;
    showWindow(): void;
    available: boolean;
  };
}
