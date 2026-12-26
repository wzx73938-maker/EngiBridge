import type { EngiBridgeApi } from './client';
import { createHttpApi } from './http';
import { createMockApi } from './mock';

const hasSessionToken =
  typeof window !== 'undefined' && new URLSearchParams(window.location.search).has('token');

// Use real HTTP/WS API whenever launched with a backend session token or VITE_USE_MOCK !== '1'.
// In Vitest (jsdom) or Vite preview with VITE_USE_MOCK=1, fall back to the local Mock API.
export const isMockMode =
  !hasSessionToken && (import.meta.env.VITE_USE_MOCK === '1' || import.meta.env.MODE === 'test');

export const api: EngiBridgeApi = isMockMode ? createMockApi() : createHttpApi();
