import type { CSSProperties } from 'react';
import { Toaster as SonnerToaster } from 'sonner';

const TOASTER_VARS = {
  '--normal-bg': 'var(--eb-bg-2)',
  '--normal-border': 'var(--eb-line-2)',
  '--normal-text': 'var(--eb-text-1)',
} as CSSProperties;

export function Toaster() {
  return (
    <SonnerToaster
      theme="dark"
      position="bottom-right"
      offset={{ bottom: 'calc(7rem + var(--eb-space-panel))', right: 'var(--eb-space-panel)' }}
      style={TOASTER_VARS}
      toastOptions={{
        style: {
          backgroundColor: 'var(--eb-bg-2)',
          border: '1px solid var(--eb-line-2)',
          color: 'var(--eb-text-1)',
          borderRadius: 'var(--eb-r-md)',
          fontFamily: 'var(--eb-font-sans)',
          fontSize: 'var(--eb-fs-ui)',
          boxShadow: 'var(--eb-shadow-2)',
        },
      }}
    />
  );
}
