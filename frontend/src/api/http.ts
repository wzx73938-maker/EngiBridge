import type { EngiBridgeApi, HistoryQuery } from './client';
import { createEventStream } from './events';
import type {
  AppSettings,
  AppSettingsPatch,
  BatchJobCreate,
  BatchJobOut,
  BatchOut,
  EngineOut,
  ErrorOut,
  FormatInfo,
  Health,
  HistoryListOut,
  InspectResponse,
  JobCreate,
  JobOut,
  MixedBatchCreate,
} from './types';

type PyWebViewBridge = {
  api?: {
    minimize?: () => void;
    toggle_maximize?: () => void;
    close?: () => void;
    request_close?: () => void;
    minimize_to_tray?: () => void;
    quit_app?: () => void;
    show_window?: () => void;
    open_file_dialog?: (multiple?: boolean) => Promise<string[]>;
    choose_output_dir?: () => Promise<string | null>;
  };
};

function getPyWebView(): PyWebViewBridge | undefined {
  return (window as unknown as { pywebview?: PyWebViewBridge }).pywebview;
}

function bootstrapSession(): { baseUrl: string; token: string } {
  if (typeof window === 'undefined') {
    return { baseUrl: '', token: '' };
  }
  const params = new URLSearchParams(window.location.search);
  const token = params.get('token') ?? '';
  const apiParam = params.get('api') ?? '';
  if (token || apiParam) {
    params.delete('token');
    params.delete('api');
    const rest = params.toString();
    const cleanUrl = `${window.location.pathname}${rest ? `?${rest}` : ''}${window.location.hash}`;
    window.history.replaceState({}, '', cleanUrl);
  }
  return { baseUrl: apiParam.replace(/\/$/, ''), token };
}

export function createHttpApi(initial?: { baseUrl?: string; token?: string }): EngiBridgeApi {
  const boot = bootstrapSession();
  const baseUrl = (initial?.baseUrl ?? boot.baseUrl).replace(/\/$/, '');
  const token = initial?.token ?? boot.token;
  const stream = createEventStream({ baseUrl, token });

  async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${baseUrl}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        'X-EngiBridge-Token': token,
        ...(init?.headers ?? {}),
      },
    });
    if (res.status === 204) {
      return undefined as T;
    }
    if (!res.ok) {
      let msg = `请求失败（HTTP ${res.status}）`;
      try {
        const body = (await res.json()) as Partial<ErrorOut>;
        if (body.message) {
          msg = body.message;
        }
      } catch {
        // fallback message
      }
      throw new Error(msg);
    }
    return (await res.json()) as T;
  }

  return {
    health: () => request<Health>('/api/health'),
    listFormats: () => request<FormatInfo[]>('/api/formats'),
    listEngines: () => request<EngineOut[]>('/api/engines'),
    rescanEngines: () => request<EngineOut[]>('/api/engines/rescan', { method: 'POST' }),
    getOutputDir: () => request<{ path: string; is_default?: boolean }>('/api/system/output-dir'),
    setOutputDir: (path: string | null) =>
      request<{ path: string; is_default?: boolean }>('/api/system/output-dir', {
        method: 'PUT',
        body: JSON.stringify({ path }),
      }),
    async chooseOutputDir() {
      const bridge = getPyWebView()?.api?.choose_output_dir;
      if (typeof bridge === 'function') {
        const picked = await bridge();
        return typeof picked === 'string' && picked.trim() ? picked : null;
      }
      return null;
    },
    getSettings: () => request<AppSettings>('/api/settings'),
    updateSettings: (patch: AppSettingsPatch) =>
      request<AppSettings>('/api/settings', {
        method: 'PUT',
        body: JSON.stringify(patch),
      }),
    resetSettings: () => request<AppSettings>('/api/settings/reset', { method: 'POST' }),
    getHistory: (query?: HistoryQuery) => {
      const qs = new URLSearchParams();
      if (query?.q) qs.set('q', query.q);
      if (query?.category) qs.set('category', query.category);
      if (query?.state) qs.set('state', query.state);
      if (query?.page) qs.set('page', String(query.page));
      if (query?.page_size) qs.set('page_size', String(query.page_size));
      const suffix = qs.toString() ? `?${qs.toString()}` : '';
      return request<HistoryListOut>(`/api/history${suffix}`);
    },
    deleteHistory: (id: string) =>
      request<void>(`/api/history/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    clearHistory: () => request<{ removed: number }>('/api/history', { method: 'DELETE' }),
    cleanupMissingHistory: () =>
      request<{ removed: number }>('/api/history/cleanup-missing', { method: 'POST' }),
    openLogDir: () => request<void>('/api/system/open-logs', { method: 'POST' }),
    inspect: (path: string) =>
      request<InspectResponse>('/api/inspect', {
        method: 'POST',
        body: JSON.stringify({ path }),
      }),
    createJob: (req: JobCreate) =>
      request<JobOut>('/api/jobs', {
        method: 'POST',
        body: JSON.stringify(req),
      }),
    createBatchJobs: (req: BatchJobCreate) =>
      request<BatchJobOut>('/api/jobs/batch', {
        method: 'POST',
        body: JSON.stringify(req),
      }),
    createMixedBatch: (req: MixedBatchCreate) =>
      request<BatchOut>('/api/batches', {
        method: 'POST',
        body: JSON.stringify(req),
      }),
    cancelBatch: (batchId: string) =>
      request<BatchOut>(`/api/batches/${encodeURIComponent(batchId)}/cancel`, {
        method: 'POST',
      }),
    retryBatchFailed: (batchId: string) =>
      request<BatchOut>(`/api/batches/${encodeURIComponent(batchId)}/retry-failed`, {
        method: 'POST',
      }),
    cancelJob: (id: string) => request<void>(`/api/jobs/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    reveal: (path: string) =>
      request<void>('/api/system/reveal', {
        method: 'POST',
        body: JSON.stringify({ path }),
      }),
    async openFileDialog(multiple = true) {
      const bridge = getPyWebView()?.api?.open_file_dialog;
      if (typeof bridge === 'function') {
        const picked = await bridge(multiple);
        return Array.isArray(picked) ? picked : [];
      }
      return [];
    },
    subscribe: (handler) => stream.subscribe(handler),
    windowControls: {
      get available() {
        return Boolean(getPyWebView()?.api?.request_close ?? getPyWebView()?.api?.close);
      },
      minimize() {
        getPyWebView()?.api?.minimize?.();
      },
      toggleMaximize() {
        getPyWebView()?.api?.toggle_maximize?.();
      },
      close() {
        const api = getPyWebView()?.api;
        if (api?.request_close) {
          api.request_close();
        } else {
          api?.close?.();
        }
      },
      requestClose() {
        const api = getPyWebView()?.api;
        if (api?.request_close) {
          api.request_close();
        } else {
          api?.close?.();
        }
      },
      minimizeToTray() {
        getPyWebView()?.api?.minimize_to_tray?.();
      },
      quitApp() {
        const api = getPyWebView()?.api;
        if (api?.quit_app) {
          api.quit_app();
        } else {
          api?.close?.();
        }
      },
      showWindow() {
        getPyWebView()?.api?.show_window?.();
      },
    },
  };
}
