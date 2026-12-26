import { useEffect } from 'react';
import {
  resolveEffectiveTheme,
  useAppStore,
  type AppStage,
  type CategoryFilter,
  type NavPage,
} from '@/store/appStore';

const CATEGORY_KEYS: readonly CategoryFilter[] = [
  'all',
  'cad',
  'mesh',
  'cae',
  'drawing',
  'data',
];

export const SHORTCUT_ACTION_ORDER = [
  'open_files',
  'start_convert',
  'clear_queue',
  'nav_workspace',
  'nav_history',
  'nav_presets',
  'nav_engines',
  'nav_settings',
  'toggle_theme',
] as const;

export type ShortcutAction = (typeof SHORTCUT_ACTION_ORDER)[number];

const MODIFIER_KEYS = new Set(['Control', 'Shift', 'Alt', 'Meta']);

function normalizeKeyName(rawKey: string): string {
  if (rawKey === ' ') {
    return 'Space';
  }
  if (rawKey.length === 1) {
    return rawKey.toUpperCase();
  }
  if (rawKey === 'Esc') {
    return 'Escape';
  }
  return rawKey;
}

/**
 * Format a KeyboardEvent into a canonical shortcut string (e.g. "Ctrl+Shift+T", "Ctrl+,").
 * Returns null for standalone modifier presses.
 */
export function formatShortcutFromEvent(event: KeyboardEvent): string | null {
  if (MODIFIER_KEYS.has(event.key)) {
    return null;
  }
  const parts: string[] = [];
  if (event.ctrlKey || event.metaKey) {
    parts.push('Ctrl');
  }
  if (event.altKey) {
    parts.push('Alt');
  }
  if (event.shiftKey) {
    parts.push('Shift');
  }
  parts.push(normalizeKeyName(event.key));
  return parts.join('+');
}

/**
 * Strictly match a KeyboardEvent against a saved shortcut combo string.
 */
export function matchesShortcut(event: KeyboardEvent, combo: string | undefined): boolean {
  if (!combo || !combo.trim()) {
    return false;
  }
  const tokens = combo
    .split('+')
    .map((t) => t.trim())
    .filter(Boolean);
  if (tokens.length === 0) {
    return false;
  }

  let needCtrl = false;
  let needShift = false;
  let needAlt = false;
  let mainKey = '';

  for (const token of tokens) {
    const lower = token.toLowerCase();
    if (lower === 'ctrl' || lower === 'control' || lower === 'cmd' || lower === 'meta') {
      needCtrl = true;
    } else if (lower === 'shift') {
      needShift = true;
    } else if (lower === 'alt' || lower === 'option') {
      needAlt = true;
    } else {
      mainKey = normalizeKeyName(token);
    }
  }

  if (!mainKey) {
    return false;
  }

  const hasCtrl = event.ctrlKey || event.metaKey;
  if (hasCtrl !== needCtrl || event.shiftKey !== needShift || event.altKey !== needAlt) {
    return false;
  }

  return normalizeKeyName(event.key).toLowerCase() === mainKey.toLowerCase();
}

export type HotkeyHandlers = {
  // v2.0 callbacks
  disabled?: boolean;
  onOpenFiles?: () => void;
  onStartConvert?: () => void;
  onClearQueue?: () => void;
  onNavigate?: (page: NavPage) => void;
  onToggleTheme?: () => void;

  // v1.x backward-compatible callbacks
  stage?: AppStage;
  engineDrawerOpen?: boolean;
  onOpenFile?: () => void;
  onEscape?: () => void;
  onToggleEngines?: () => void;
  onSelectCategory?: (cat: CategoryFilter) => void;
};

export function useHotkeys(handlers: HotkeyHandlers = {}): void {
  const {
    disabled = false,
    onOpenFiles,
    onStartConvert,
    onClearQueue,
    onNavigate,
    onToggleTheme,
    stage,
    engineDrawerOpen = false,
    onOpenFile,
    onEscape,
    onToggleEngines,
    onSelectCategory,
  } = handlers;

  const shortcuts = useAppStore((s) => s.settings.shortcuts);
  const currentTheme = useAppStore((s) => s.settings.theme);
  const setActivePage = useAppStore((s) => s.setActivePage);
  const updateSettings = useAppStore((s) => s.updateSettings);
  const startWorkspaceBatch = useAppStore((s) => s.startWorkspaceBatch);
  const clearWorkspace = useAppStore((s) => s.clearWorkspace);
  const closeDialogOpen = useAppStore((s) => s.closeDialogOpen);

  useEffect(() => {
    if (disabled) {
      return;
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (document.body?.dataset?.recordingShortcut === 'true') {
        return;
      }

      const target = event.target as HTMLElement | null;
      const isEditable =
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable);

      if (isEditable) {
        return;
      }

      const openHandler = onOpenFiles ?? onOpenFile;
      if (openHandler && matchesShortcut(event, shortcuts.open_files)) {
        event.preventDefault();
        if (stage !== 'converting') {
          openHandler();
        }
        return;
      }

      if (matchesShortcut(event, shortcuts.start_convert)) {
        event.preventDefault();
        if (onStartConvert) {
          onStartConvert();
        } else {
          void startWorkspaceBatch();
        }
        return;
      }

      if (matchesShortcut(event, shortcuts.clear_queue)) {
        event.preventDefault();
        if (onClearQueue) {
          onClearQueue();
        } else {
          clearWorkspace();
        }
        return;
      }

      const navigate = onNavigate ?? setActivePage;
      if (matchesShortcut(event, shortcuts.nav_workspace)) {
        event.preventDefault();
        navigate('workspace');
        return;
      }
      if (matchesShortcut(event, shortcuts.nav_history)) {
        event.preventDefault();
        navigate('history');
        return;
      }
      if (matchesShortcut(event, shortcuts.nav_presets)) {
        event.preventDefault();
        navigate('presets');
        return;
      }
      if (matchesShortcut(event, shortcuts.nav_engines)) {
        event.preventDefault();
        navigate('engines');
        return;
      }
      if (matchesShortcut(event, shortcuts.nav_settings)) {
        event.preventDefault();
        navigate('settings');
        return;
      }

      if (matchesShortcut(event, shortcuts.toggle_theme)) {
        event.preventDefault();
        if (onToggleTheme) {
          onToggleTheme();
        } else {
          const next = resolveEffectiveTheme(currentTheme) === 'dark' ? 'light' : 'dark';
          void updateSettings({ theme: next });
        }
        return;
      }

      // v1.x fallback shortcuts when legacy handlers are passed
      if (
        onToggleEngines &&
        (event.ctrlKey || event.metaKey) &&
        event.shiftKey &&
        event.key.toLowerCase() === 'e'
      ) {
        event.preventDefault();
        onToggleEngines();
        return;
      }

      if (event.key === 'Escape' && onEscape) {
        if (event.defaultPrevented || engineDrawerOpen || closeDialogOpen) {
          return;
        }
        if (stage && stage !== 'converting' && stage !== 'idle') {
          event.preventDefault();
          onEscape();
        }
        return;
      }

      if (
        onSelectCategory &&
        !event.ctrlKey &&
        !event.metaKey &&
        !event.altKey &&
        stage === 'ready'
      ) {
        const digit = Number(event.key);
        if (digit >= 1 && digit <= CATEGORY_KEYS.length) {
          const cat = CATEGORY_KEYS[digit - 1];
          if (cat) {
            event.preventDefault();
            onSelectCategory(cat);
          }
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [
    clearWorkspace,
    closeDialogOpen,
    currentTheme,
    disabled,
    engineDrawerOpen,
    onClearQueue,
    onEscape,
    onNavigate,
    onOpenFile,
    onOpenFiles,
    onSelectCategory,
    onStartConvert,
    onToggleEngines,
    onToggleTheme,
    setActivePage,
    shortcuts,
    stage,
    startWorkspaceBatch,
    updateSettings,
  ]);
}
