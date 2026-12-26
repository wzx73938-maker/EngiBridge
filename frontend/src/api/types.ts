export type Category = 'cad' | 'mesh' | 'cae' | 'drawing' | 'data';

export type Fidelity =
  | 'lossless'
  | 'metadata_loss'
  | 'structure_loss'
  | 'approximate'
  | 'rasterize';

export type EngineKind = 'py' | 'app' | 'cli';

export type JobState = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export type DetectionMethod = 'magic' | 'extension' | 'heuristic' | 'none';

export type LogLevel = 'debug' | 'info' | 'warning' | 'error';

export type Health = {
  status: 'ok';
  version: string;
  mock: boolean;
};

export type FormatInfo = {
  id: string;
  label: string;
  extensions: string[];
  category: Category;
  ecosystems: string[];
  description: string;
};

export type DetectionOut = {
  format_id: string | null;
  confidence: number;
  method: DetectionMethod;
  candidates: string[];
  notes: string;
};

export type RouteHopOut = {
  converter_id: string;
  source: string;
  target: string;
  fidelity: Fidelity;
  requires: string[];
};

export type RouteOut = {
  id: string;
  display_path: string[];
  hops: RouteHopOut[];
  fidelity: Fidelity;
  cost: number;
  loss_notes: string[];
};

export type InstallHintOut = {
  title: string;
  url: string;
  free_alternative: string;
};

export type TargetOption = {
  format: FormatInfo;
  route: RouteOut;
  available: boolean;
  missing_engines: string[];
  install_hints: InstallHintOut[];
};

export type InspectResponse = {
  source_path: string;
  file_name: string;
  size_bytes: number;
  detection: DetectionOut;
  source_format: FormatInfo | null;
  targets: TargetOption[];
};

export type JobCreate = {
  source_path: string;
  target_format: string;
  route_id?: string;
  options?: Record<string, unknown>;
};

export type CadQuality = 'draft' | 'standard' | 'high';

export type ConversionOptions = {
  cad_quality?: CadQuality;
  stl_ascii?: boolean;
};

export type BatchJobCreate = {
  source_paths: string[];
  target_format: string;
  options?: Record<string, unknown>;
};

export type ErrorOut = {
  code: string;
  message: string;
  hint: string;
  details: string;
};

export type BatchItemError = {
  source_path: string;
  error: ErrorOut;
};

export type JobOut = {
  id: string;
  state: JobState;
  progress: number;
  message: string;
  source_path: string;
  target_format: string;
  route: RouteOut;
  outputs: string[];
  primary_output: string | null;
  error: ErrorOut | null;
  created_at: number;
  finished_at: number | null;
};

export type BatchJobOut = {
  batch_id: string;
  target_format: string;
  jobs: JobOut[];
  errors: BatchItemError[];
};

export type EngineOut = {
  id: string;
  name: string;
  kind: EngineKind;
  available: boolean;
  version: string;
  location: string;
  detail: string;
  install_hint: InstallHintOut | null;
};

export type JobLogPayload = {
  job_id: string;
  level: LogLevel;
  message: string;
  ts: number;
};

export type Language = 'zh-CN' | 'en-US';
export type ThemeMode = 'dark' | 'light' | 'system';
export type AccentPreset = 'signal-orange' | 'blueprint-blue' | 'emerald' | 'violet' | 'amber';
export type ConflictPolicy = 'rename' | 'overwrite' | 'skip';
export type DropBehavior = 'manual' | 'auto_with_preset';
export type HistoryLimit = '50' | '200' | '1000' | 'unlimited';
export type CloseBehavior = 'ask' | 'tray' | 'exit';

export type QuickPreset = {
  id: string;
  name: string;
  description: string;
  target_format: string;
  source_categories: Category[];
  options: Record<string, unknown>;
  builtin: boolean;
  icon: string;
};

export type AppSettings = {
  language: Language;
  theme: ThemeMode;
  accent: AccentPreset;
  show_blueprint_grid: boolean;
  enable_glass: boolean;
  compact_mode: boolean;
  output_dir: string;
  output_dir_is_default: boolean;
  conflict_policy: ConflictPolicy;
  max_concurrency: number;
  default_cad_quality: CadQuality;
  default_stl_ascii: boolean;
  drop_behavior: DropBehavior;
  auto_preset_id: string | null;
  notify_on_complete: boolean;
  auto_open_output: boolean;
  history_enabled: boolean;
  history_limit: HistoryLimit;
  close_behavior: CloseBehavior;
  shortcuts: Record<string, string>;
  presets: QuickPreset[];
};

export type AppSettingsPatch = Partial<Omit<AppSettings, 'output_dir_is_default'>> & {
  reset_output_dir?: boolean;
};

export type MixedBatchItem = {
  source_path: string;
  target_format: string;
  route_id?: string;
  options?: Record<string, unknown>;
};

export type MixedBatchCreate = {
  items: MixedBatchItem[];
};

export type BatchState = 'queued' | 'running' | 'completed' | 'partial' | 'failed' | 'cancelled';

export type BatchOut = {
  batch_id: string;
  state: BatchState;
  total: number;
  completed: number;
  succeeded: number;
  failed: number;
  cancelled: number;
  progress: number;
  created_at: number;
  finished_at: number | null;
  jobs: JobOut[];
  errors: BatchItemError[];
};

export type HistoryRecord = {
  id: string;
  created_at: number;
  finished_at: number;
  duration_ms: number;
  state: 'succeeded' | 'failed' | 'cancelled';
  source_path: string;
  source_name: string;
  source_format: string;
  source_category: Category | string;
  source_size_bytes: number;
  target_format: string;
  display_path: string[];
  primary_output: string | null;
  outputs: string[];
  output_size_bytes: number;
  output_exists: boolean;
  error_message: string;
  options: Record<string, unknown>;
};

export type HistoryListOut = {
  items: HistoryRecord[];
  total: number;
  page: number;
  page_size: number;
};

export type ServerEvent =
  | { type: 'file.dropped'; ts: number; payload: { paths: string[] } }
  | { type: 'job.created'; ts: number; payload: JobOut }
  | { type: 'job.progress'; ts: number; payload: JobOut }
  | { type: 'job.log'; ts: number; payload: JobLogPayload }
  | { type: 'job.succeeded'; ts: number; payload: JobOut }
  | { type: 'job.failed'; ts: number; payload: JobOut }
  | { type: 'job.cancelled'; ts: number; payload: JobOut }
  | { type: 'batch.updated'; ts: number; payload: BatchOut }
  | { type: 'engines.updated'; ts: number; payload: EngineOut[] }
  | { type: 'window.close_requested'; ts: number; payload: Record<string, never> };
