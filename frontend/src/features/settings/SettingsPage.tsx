import {
  AlertTriangle,
  Check,
  FolderOpen,
  History,
  Info,
  Keyboard,
  Palette,
  RotateCcw,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Wrench,
  type LucideIcon,
} from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { api } from '@/api';
import type {
  AccentPreset,
  CadQuality,
  CloseBehavior,
  ConflictPolicy,
  DropBehavior,
  HistoryLimit,
  Language,
  ThemeMode,
} from '@/api/types';
import { Button, Kbd, ScrollArea, SegmentedControl } from '@/components/ui';
import {
  formatShortcutFromEvent,
  SHORTCUT_ACTION_ORDER,
  type ShortcutAction,
} from '@/hooks/useHotkeys';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { DEFAULT_SHORTCUTS, useAppStore } from '@/store/appStore';
import { SettingRow, SettingSection, SettingSwitch, StyledSelect } from './SettingControls';

export type SettingsTab =
  | 'general'
  | 'conversion'
  | 'history'
  | 'appearance'
  | 'shortcuts'
  | 'about';

type TabEntry = {
  id: SettingsTab;
  labelKey: string;
  icon: LucideIcon;
};

const SETTINGS_TABS: readonly TabEntry[] = [
  { id: 'general', labelKey: 'settings.tab.general', icon: SlidersHorizontal },
  { id: 'conversion', labelKey: 'settings.tab.conversion', icon: Wrench },
  { id: 'history', labelKey: 'settings.tab.history', icon: History },
  { id: 'appearance', labelKey: 'settings.tab.appearance', icon: Palette },
  { id: 'shortcuts', labelKey: 'settings.tab.shortcuts', icon: Keyboard },
  { id: 'about', labelKey: 'settings.tab.about', icon: Info },
];

const ACCENT_PRESETS: readonly AccentPreset[] = [
  'signal-orange',
  'blueprint-blue',
  'emerald',
  'violet',
  'amber',
];

const KERNEL_INVENTORY = [
  { id: 'ocp', nameKey: 'settings.about.kernel.ocp', descKey: 'settings.about.kernel.ocpDesc' },
  {
    id: 'trimesh',
    nameKey: 'settings.about.kernel.trimesh',
    descKey: 'settings.about.kernel.trimeshDesc',
  },
  {
    id: 'meshio',
    nameKey: 'settings.about.kernel.meshio',
    descKey: 'settings.about.kernel.meshioDesc',
  },
  { id: 'ezdxf', nameKey: 'settings.about.kernel.ezdxf', descKey: 'settings.about.kernel.ezdxfDesc' },
  { id: 'scipy', nameKey: 'settings.about.kernel.scipy', descKey: 'settings.about.kernel.scipyDesc' },
] as const;

export type SettingsPageProps = {
  initialTab?: SettingsTab;
};

export function SettingsPage({ initialTab = 'general' }: SettingsPageProps) {
  const { t } = useI18n();

  const settings = useAppStore((s) => s.settings);
  const updateSettings = useAppStore((s) => s.updateSettings);
  const resetSettings = useAppStore((s) => s.resetSettings);
  const cleanupMissingHistory = useAppStore((s) => s.cleanupMissingHistory);
  const clearAllHistory = useAppStore((s) => s.clearAllHistory);

  const [activeTab, setActiveTab] = useState<SettingsTab>(initialTab);
  const [draftDir, setDraftDir] = useState(settings.output_dir);
  const [confirmClearHistory, setConfirmClearHistory] = useState(false);
  const [confirmFactoryReset, setConfirmFactoryReset] = useState(false);
  const [recordingAction, setRecordingAction] = useState<ShortcutAction | null>(null);

  useEffect(() => {
    setDraftDir(settings.output_dir);
  }, [settings.output_dir]);

  // Flag document.body while recording so global useHotkeys pauses
  useEffect(() => {
    if (recordingAction) {
      document.body.dataset.recordingShortcut = 'true';
    } else {
      delete document.body.dataset.recordingShortcut;
    }
    return () => {
      delete document.body.dataset.recordingShortcut;
    };
  }, [recordingAction]);

  // Capture custom shortcut combo when recording
  useEffect(() => {
    if (!recordingAction) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      event.preventDefault();
      event.stopPropagation();
      if (event.key === 'Escape') {
        setRecordingAction(null);
        return;
      }
      const combo = formatShortcutFromEvent(event);
      if (!combo) {
        return;
      }
      const nextShortcuts = { ...settings.shortcuts, [recordingAction]: combo };
      setRecordingAction(null);
      void updateSettings({ shortcuts: nextShortcuts });
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => window.removeEventListener('keydown', onKeyDown, true);
  }, [recordingAction, settings.shortcuts, updateSettings]);

  const shortcutConflicts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const action of SHORTCUT_ACTION_ORDER) {
      const value = (settings.shortcuts[action] ?? '').trim().toLowerCase();
      if (!value) {
        continue;
      }
      counts.set(value, (counts.get(value) ?? 0) + 1);
    }
    const conflicting = new Set<string>();
    for (const [combo, count] of counts.entries()) {
      if (count > 1) {
        conflicting.add(combo);
      }
    }
    return conflicting;
  }, [settings.shortcuts]);

  const handleBrowseOutputDir = async () => {
    const picked = await api.chooseOutputDir();
    if (picked) {
      await updateSettings({ output_dir: picked });
      toast.success(t('toast.outputDirUpdated'));
    }
  };

  const handleSaveOutputDir = async () => {
    const trimmed = draftDir.trim();
    if (!trimmed) {
      return;
    }
    await updateSettings({ output_dir: trimmed });
    toast.success(t('toast.outputDirUpdated'));
  };

  const handleResetOutputDir = async () => {
    await updateSettings({ reset_output_dir: true });
    toast.success(t('toast.outputDirReset'));
  };

  const handleCleanupMissing = async () => {
    const removed = await cleanupMissingHistory();
    toast.success(t('toast.missingCleaned', { count: removed }));
  };

  const handleConfirmClearHistory = async () => {
    const removed = await clearAllHistory();
    setConfirmClearHistory(false);
    toast.success(t('toast.historyCleared', { count: removed }));
  };

  const handleResetShortcuts = async () => {
    setRecordingAction(null);
    await updateSettings({ shortcuts: { ...DEFAULT_SHORTCUTS } });
    toast.success(t('toast.shortcutsReset'));
  };

  const handleOpenLogs = async () => {
    await api.openLogDir();
    toast.success(t('toast.logsOpened'));
  };

  const handleConfirmFactoryReset = async () => {
    await resetSettings();
    setConfirmFactoryReset(false);
    toast.success(t('toast.settingsReset'));
  };

  return (
    <div className="flex-1 min-h-0 flex flex-col gap-5 overflow-hidden">
      <header className="shrink-0 flex flex-col gap-1">
        <h1 className="text-eb-panel font-semibold text-eb-text-1">{t('settings.title')}</h1>
        <p className="text-eb-ui text-eb-text-2">{t('settings.subtitle')}</p>
      </header>

      <div className="flex-1 min-h-0 flex flex-col md:flex-row gap-6 overflow-hidden">
        {/* Left Settings Sub-Navigation */}
        <nav
          role="tablist"
          aria-label={t('settings.title')}
          className="shrink-0 flex md:flex-col gap-1 md:w-48 overflow-x-auto md:overflow-x-visible pb-1 md:pb-0 select-none"
        >
          {SETTINGS_TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => {
                  setActiveTab(tab.id);
                  setRecordingAction(null);
                  setConfirmClearHistory(false);
                  setConfirmFactoryReset(false);
                }}
                className={cn(
                  'h-9 px-3 rounded-eb-md inline-flex items-center gap-2.5 text-eb-ui whitespace-nowrap cursor-pointer transition-colors duration-120',
                  active
                    ? 'bg-eb-bg-2 text-eb-text-1 font-medium border border-eb-line-2'
                    : 'text-eb-text-2 border border-transparent hover:bg-eb-bg-2/70 hover:text-eb-text-1',
                )}
              >
                <Icon
                  size={15}
                  strokeWidth={1.5}
                  className={cn(active ? 'text-eb-accent' : 'text-eb-text-3')}
                  aria-hidden="true"
                />
                <span>{t(tab.labelKey)}</span>
              </button>
            );
          })}
        </nav>

        {/* Right Tab Content */}
        <ScrollArea className="flex-1 min-h-0">
          <div className="pr-3 pb-10 flex flex-col gap-5 max-w-3xl">
            {activeTab === 'general' ? (
              <>
                <SettingSection title={t('settings.general.sectionTitle')}>
                  <SettingRow
                    title={t('settings.general.language')}
                    description={t('settings.general.languageDesc')}
                    control={
                      <SegmentedControl<Language>
                        aria-label={t('settings.general.language')}
                        layoutId="eb-settings-lang"
                        value={settings.language}
                        onValueChange={(language) => void updateSettings({ language })}
                        options={[
                          { value: 'zh-CN', label: t('settings.general.langZh') },
                          { value: 'en-US', label: t('settings.general.langEn') },
                        ]}
                      />
                    }
                  />

                  <SettingRow
                    title={t('settings.general.closeBehavior')}
                    description={t('settings.general.closeBehaviorDesc')}
                    control={
                      <SegmentedControl<CloseBehavior>
                        aria-label={t('settings.general.closeBehavior')}
                        layoutId="eb-settings-close"
                        value={settings.close_behavior}
                        onValueChange={(close_behavior) => void updateSettings({ close_behavior })}
                        options={[
                          { value: 'ask', label: t('settings.general.closeAsk') },
                          { value: 'tray', label: t('settings.general.closeTray') },
                          { value: 'exit', label: t('settings.general.closeExit') },
                        ]}
                      />
                    }
                  />
                </SettingSection>

                <SettingSection title={t('settings.general.deliveryTitle')}>
                  <SettingRow
                    title={t('settings.general.outputDir')}
                    description={t('settings.general.outputDirDesc')}
                    vertical
                    control={
                      <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 w-full">
                        <input
                          type="text"
                          aria-label={t('settings.general.outputDir')}
                          value={draftDir}
                          onChange={(e) => setDraftDir(e.target.value)}
                          onBlur={() => {
                            if (draftDir.trim() && draftDir.trim() !== settings.output_dir) {
                              void handleSaveOutputDir();
                            }
                          }}
                          className="flex-1 h-8 px-3 rounded-eb-sm bg-eb-bg-0 border border-eb-line-2 font-mono text-eb-caption text-eb-text-1 focus:border-eb-accent-line"
                        />
                        <div className="flex items-center gap-2 shrink-0">
                          {api.windowControls.available ? (
                            <Button
                              size="md"
                              variant="secondary"
                              onClick={() => void handleBrowseOutputDir()}
                            >
                              <FolderOpen size={14} strokeWidth={1.5} aria-hidden="true" />
                              <span>{t('common.browse')}</span>
                            </Button>
                          ) : (
                            <Button
                              size="md"
                              variant="secondary"
                              disabled={!draftDir.trim() || draftDir.trim() === settings.output_dir}
                              onClick={() => void handleSaveOutputDir()}
                            >
                              <span>{t('common.save')}</span>
                            </Button>
                          )}
                          <Button
                            size="md"
                            variant="ghost"
                            disabled={settings.output_dir_is_default}
                            onClick={() => void handleResetOutputDir()}
                          >
                            <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
                            <span>{t('titlebar.resetDesktop')}</span>
                          </Button>
                        </div>
                      </div>
                    }
                  />

                  <SettingRow
                    title={t('settings.general.conflictPolicy')}
                    description={t('settings.general.conflictPolicyDesc')}
                    control={
                      <SegmentedControl<ConflictPolicy>
                        aria-label={t('settings.general.conflictPolicy')}
                        layoutId="eb-settings-conflict"
                        value={settings.conflict_policy}
                        onValueChange={(conflict_policy) =>
                          void updateSettings({ conflict_policy })
                        }
                        options={[
                          { value: 'rename', label: t('settings.general.conflictRename') },
                          { value: 'overwrite', label: t('settings.general.conflictOverwrite') },
                          { value: 'skip', label: t('settings.general.conflictSkip') },
                        ]}
                      />
                    }
                  />

                  <SettingRow
                    title={t('settings.general.notifyOnComplete')}
                    description={t('settings.general.notifyOnCompleteDesc')}
                    control={
                      <SettingSwitch
                        aria-label={t('settings.general.notifyOnComplete')}
                        checked={settings.notify_on_complete}
                        onCheckedChange={(notify_on_complete) =>
                          void updateSettings({ notify_on_complete })
                        }
                      />
                    }
                  />

                  <SettingRow
                    title={t('settings.general.autoOpenOutput')}
                    description={t('settings.general.autoOpenOutputDesc')}
                    control={
                      <SettingSwitch
                        aria-label={t('settings.general.autoOpenOutput')}
                        checked={settings.auto_open_output}
                        onCheckedChange={(auto_open_output) =>
                          void updateSettings({ auto_open_output })
                        }
                      />
                    }
                  />
                </SettingSection>
              </>
            ) : null}

            {activeTab === 'conversion' ? (
              <>
                <SettingSection title={t('settings.conversion.sectionTitle')}>
                  <SettingRow
                    title={t('settings.conversion.maxConcurrency')}
                    description={t('settings.conversion.maxConcurrencyDesc')}
                    control={
                      <SegmentedControl<'1' | '2' | '3' | '4'>
                        aria-label={t('settings.conversion.maxConcurrency')}
                        layoutId="eb-settings-concurrency"
                        value={String(Math.min(4, Math.max(1, settings.max_concurrency))) as
                          | '1'
                          | '2'
                          | '3'
                          | '4'}
                        onValueChange={(v) => void updateSettings({ max_concurrency: Number(v) })}
                        options={[
                          { value: '1', label: '1' },
                          { value: '2', label: '2' },
                          { value: '3', label: '3' },
                          { value: '4', label: '4' },
                        ]}
                      />
                    }
                  />

                  <SettingRow
                    title={t('settings.conversion.cadQuality')}
                    description={t('settings.conversion.cadQualityDesc')}
                    control={
                      <SegmentedControl<CadQuality>
                        aria-label={t('settings.conversion.cadQuality')}
                        layoutId="eb-settings-quality"
                        value={settings.default_cad_quality}
                        onValueChange={(default_cad_quality) =>
                          void updateSettings({ default_cad_quality })
                        }
                        options={[
                          { value: 'draft', label: t('workspace.qualityDraft') },
                          { value: 'standard', label: t('workspace.qualityStandard') },
                          { value: 'high', label: t('workspace.qualityHigh') },
                        ]}
                      />
                    }
                  />

                  <SettingRow
                    title={t('settings.conversion.stlEncoding')}
                    description={t('settings.conversion.stlEncodingDesc')}
                    control={
                      <SegmentedControl<'binary' | 'ascii'>
                        aria-label={t('settings.conversion.stlEncoding')}
                        layoutId="eb-settings-stl"
                        value={settings.default_stl_ascii ? 'ascii' : 'binary'}
                        onValueChange={(v) =>
                          void updateSettings({ default_stl_ascii: v === 'ascii' })
                        }
                        options={[
                          { value: 'binary', label: t('workspace.stlBinary') },
                          { value: 'ascii', label: t('workspace.stlAscii') },
                        ]}
                      />
                    }
                  />
                </SettingSection>

                <SettingSection title={t('settings.conversion.dropTitle')}>
                  <SettingRow
                    title={t('settings.conversion.dropBehavior')}
                    description={t('settings.conversion.dropBehaviorDesc')}
                    control={
                      <SegmentedControl<DropBehavior>
                        aria-label={t('settings.conversion.dropBehavior')}
                        layoutId="eb-settings-drop"
                        value={settings.drop_behavior}
                        onValueChange={(drop_behavior) => {
                          const patch: {
                            drop_behavior: DropBehavior;
                            auto_preset_id?: string | null;
                          } = { drop_behavior };
                          if (
                            drop_behavior === 'auto_with_preset' &&
                            !settings.auto_preset_id &&
                            settings.presets[0]
                          ) {
                            patch.auto_preset_id = settings.presets[0].id;
                          }
                          void updateSettings(patch);
                        }}
                        options={[
                          { value: 'manual', label: t('settings.conversion.dropManual') },
                          {
                            value: 'auto_with_preset',
                            label: t('settings.conversion.dropAutoPreset'),
                          },
                        ]}
                      />
                    }
                  />

                  {settings.drop_behavior === 'auto_with_preset' ? (
                    <SettingRow
                      title={t('settings.conversion.autoPreset')}
                      description={t('settings.conversion.autoPresetDesc')}
                      control={
                        <StyledSelect
                          aria-label={t('settings.conversion.autoPreset')}
                          value={settings.auto_preset_id}
                          placeholder={t('settings.conversion.autoPresetNone')}
                          onValueChange={(auto_preset_id) =>
                            void updateSettings({ auto_preset_id })
                          }
                          options={settings.presets.map((p) => ({
                            value: p.id,
                            label: p.name,
                            subtitle: `→ ${p.target_format.toUpperCase()}`,
                          }))}
                        />
                      }
                    />
                  ) : null}
                </SettingSection>
              </>
            ) : null}

            {activeTab === 'history' ? (
              <>
                <SettingSection title={t('settings.history.sectionTitle')}>
                  <SettingRow
                    title={t('settings.history.enabled')}
                    description={t('settings.history.enabledDesc')}
                    control={
                      <SettingSwitch
                        aria-label={t('settings.history.enabled')}
                        checked={settings.history_enabled}
                        onCheckedChange={(history_enabled) =>
                          void updateSettings({ history_enabled })
                        }
                      />
                    }
                  />

                  <SettingRow
                    title={t('settings.history.limit')}
                    description={t('settings.history.limitDesc')}
                    control={
                      <SegmentedControl<HistoryLimit>
                        aria-label={t('settings.history.limit')}
                        layoutId="eb-settings-history-limit"
                        value={settings.history_limit}
                        onValueChange={(history_limit) => void updateSettings({ history_limit })}
                        options={[
                          { value: '50', label: t('settings.history.limit50') },
                          { value: '200', label: t('settings.history.limit200') },
                          { value: '1000', label: t('settings.history.limit1000') },
                          { value: 'unlimited', label: t('settings.history.limitUnlimited') },
                        ]}
                      />
                    }
                  />
                </SettingSection>

                <SettingSection title={t('settings.history.maintenanceTitle')}>
                  <SettingRow
                    title={t('settings.history.cleanupMissing')}
                    description={t('settings.history.cleanupMissingDesc')}
                    control={
                      <Button
                        size="md"
                        variant="secondary"
                        onClick={() => void handleCleanupMissing()}
                      >
                        <Sparkles size={14} strokeWidth={1.5} aria-hidden="true" />
                        <span>{t('settings.history.cleanupBtn')}</span>
                      </Button>
                    }
                  />

                  <SettingRow
                    title={t('settings.history.clearAll')}
                    description={t('settings.history.clearAllDesc')}
                    control={
                      confirmClearHistory ? (
                        <div className="flex items-center gap-2">
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setConfirmClearHistory(false)}
                          >
                            {t('common.cancel')}
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            onClick={() => void handleConfirmClearHistory()}
                          >
                            {t('settings.history.clearConfirm')}
                          </Button>
                        </div>
                      ) : (
                        <Button
                          size="md"
                          variant="danger"
                          onClick={() => setConfirmClearHistory(true)}
                        >
                          <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                          <span>{t('settings.history.clearAllBtn')}</span>
                        </Button>
                      )
                    }
                  />
                </SettingSection>
              </>
            ) : null}

            {activeTab === 'appearance' ? (
              <>
                <SettingSection
                  title={t('settings.appearance.themeTitle')}
                  description={t('settings.appearance.themeDesc')}
                >
                  <div className="py-4 grid grid-cols-1 sm:grid-cols-3 gap-3">
                    {(
                      [
                        { id: 'dark', labelKey: 'settings.appearance.themeDark' },
                        { id: 'light', labelKey: 'settings.appearance.themeLight' },
                        { id: 'system', labelKey: 'settings.appearance.themeSystem' },
                      ] as const
                    ).map((option) => {
                      const active = settings.theme === option.id;
                      return (
                        <button
                          key={option.id}
                          type="button"
                          aria-pressed={active}
                          onClick={() => void updateSettings({ theme: option.id as ThemeMode })}
                          className={cn(
                            'text-left p-3 rounded-eb-md border transition-colors duration-120 cursor-pointer flex flex-col gap-3',
                            active
                              ? 'border-eb-accent-line bg-eb-accent-soft'
                              : 'border-eb-line-2 bg-eb-bg-2/60 hover:border-eb-line-3',
                          )}
                        >
                          {/* Token-driven miniature theme preview */}
                          {option.id === 'system' ? (
                            <div className="h-16 rounded-eb-sm border border-eb-line-2 overflow-hidden grid grid-cols-2">
                              <div
                                data-theme="dark"
                                data-accent={settings.accent}
                                className="bg-eb-bg-0 p-2 flex flex-col justify-between"
                              >
                                <div className="h-1.5 w-8 rounded-eb-full bg-eb-text-2/40" />
                                <div className="h-2 w-10 rounded-eb-xs bg-eb-accent" />
                              </div>
                              <div
                                data-theme="light"
                                data-accent={settings.accent}
                                className="bg-eb-bg-0 p-2 flex flex-col justify-between border-l border-eb-line-2"
                              >
                                <div className="h-1.5 w-8 rounded-eb-full bg-eb-text-2/40" />
                                <div className="h-2 w-10 rounded-eb-xs bg-eb-accent" />
                              </div>
                            </div>
                          ) : (
                            <div
                              data-theme={option.id}
                              data-accent={settings.accent}
                              className="h-16 rounded-eb-sm border border-eb-line-2 bg-eb-bg-0 p-2 flex gap-2 overflow-hidden"
                            >
                              <div className="w-6 rounded-eb-xs bg-eb-bg-1 border border-eb-line-1 flex flex-col gap-1 p-1">
                                <span className="h-1.5 w-full rounded-eb-full bg-eb-accent" />
                                <span className="h-1 w-full rounded-eb-full bg-eb-text-3/40" />
                                <span className="h-1 w-full rounded-eb-full bg-eb-text-3/40" />
                              </div>
                              <div className="flex-1 rounded-eb-xs bg-eb-bg-1 border border-eb-line-1 p-1.5 flex flex-col justify-between">
                                <div className="h-1.5 w-14 rounded-eb-full bg-eb-text-1/60" />
                                <div className="flex items-center justify-between gap-2">
                                  <span className="h-1.5 w-10 rounded-eb-full bg-eb-text-3/40" />
                                  <span className="h-2.5 w-7 rounded-eb-xs bg-eb-accent" />
                                </div>
                              </div>
                            </div>
                          )}

                          <div className="flex items-center justify-between gap-2">
                            <span className="text-eb-ui font-medium text-eb-text-1">
                              {t(option.labelKey)}
                            </span>
                            {active ? (
                              <Check
                                size={14}
                                strokeWidth={2}
                                className="text-eb-accent shrink-0"
                                aria-hidden="true"
                              />
                            ) : null}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </SettingSection>

                <SettingSection
                  title={t('settings.appearance.accentTitle')}
                  description={t('settings.appearance.accentDesc')}
                >
                  <div className="py-4 grid grid-cols-2 sm:grid-cols-5 gap-2.5">
                    {ACCENT_PRESETS.map((accentId) => {
                      const active = settings.accent === accentId;
                      return (
                        <button
                          key={accentId}
                          type="button"
                          data-accent={accentId}
                          aria-pressed={active}
                          onClick={() => void updateSettings({ accent: accentId })}
                          className={cn(
                            'p-3 rounded-eb-md border transition-colors duration-120 cursor-pointer flex flex-col items-start gap-2.5',
                            active
                              ? 'border-eb-accent-line bg-eb-accent-soft'
                              : 'border-eb-line-2 bg-eb-bg-2/60 hover:border-eb-line-3',
                          )}
                        >
                          <div className="w-full flex items-center justify-between">
                            <span
                              aria-hidden="true"
                              className="h-5 w-5 rounded-eb-full bg-eb-accent border border-eb-line-2"
                            />
                            {active ? (
                              <Check
                                size={14}
                                strokeWidth={2}
                                className="text-eb-accent"
                                aria-hidden="true"
                              />
                            ) : null}
                          </div>
                          <span className="text-eb-caption font-medium text-eb-text-1">
                            {t(`settings.appearance.accent.${accentId}`)}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </SettingSection>

                <SettingSection title={t('settings.appearance.visualTitle')}>
                  <SettingRow
                    title={t('settings.appearance.blueprintGrid')}
                    description={t('settings.appearance.blueprintGridDesc')}
                    control={
                      <SettingSwitch
                        aria-label={t('settings.appearance.blueprintGrid')}
                        checked={settings.show_blueprint_grid}
                        onCheckedChange={(show_blueprint_grid) =>
                          void updateSettings({ show_blueprint_grid })
                        }
                      />
                    }
                  />

                  <SettingRow
                    title={t('settings.appearance.frostedGlass')}
                    description={t('settings.appearance.frostedGlassDesc')}
                    control={
                      <SettingSwitch
                        aria-label={t('settings.appearance.frostedGlass')}
                        checked={settings.enable_glass}
                        onCheckedChange={(enable_glass) => void updateSettings({ enable_glass })}
                      />
                    }
                  />

                  <SettingRow
                    title={t('settings.appearance.compactDensity')}
                    description={t('settings.appearance.compactDensityDesc')}
                    control={
                      <SettingSwitch
                        aria-label={t('settings.appearance.compactDensity')}
                        checked={settings.compact_mode}
                        onCheckedChange={(compact_mode) => void updateSettings({ compact_mode })}
                      />
                    }
                  />
                </SettingSection>
              </>
            ) : null}

            {activeTab === 'shortcuts' ? (
              <SettingSection
                title={t('settings.shortcuts.sectionTitle')}
                description={t('settings.shortcuts.sectionDesc')}
              >
                {SHORTCUT_ACTION_ORDER.map((action) => {
                  const combo = settings.shortcuts[action] ?? DEFAULT_SHORTCUTS[action] ?? '';
                  const isRecording = recordingAction === action;
                  const isConflict =
                    combo.trim() !== '' && shortcutConflicts.has(combo.trim().toLowerCase());

                  return (
                    <div
                      key={action}
                      className="py-3 flex items-center justify-between gap-4"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="text-eb-ui text-eb-text-1 truncate">
                          {t(`settings.shortcuts.action.${action}`)}
                        </span>
                        {isConflict ? (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-eb-xs bg-eb-bg-2 border border-eb-warning text-eb-caption text-eb-warning shrink-0">
                            <AlertTriangle size={12} strokeWidth={1.75} aria-hidden="true" />
                            <span>{t('settings.shortcuts.conflict')}</span>
                          </span>
                        ) : null}
                      </div>

                      <button
                        type="button"
                        onClick={() =>
                          setRecordingAction((curr) => (curr === action ? null : action))
                        }
                        aria-label={`${t(`settings.shortcuts.action.${action}`)}: ${combo}`}
                        className={cn(
                          'h-7 px-2.5 rounded-eb-sm border transition-colors duration-120 cursor-pointer inline-flex items-center gap-1.5 shrink-0',
                          isRecording
                            ? 'bg-eb-accent-soft border-eb-accent-line text-eb-accent'
                            : 'bg-eb-bg-2 border-eb-line-2 hover:border-eb-line-3 text-eb-text-1',
                        )}
                      >
                        {isRecording ? (
                          <span className="text-eb-caption font-medium">
                            {t('settings.shortcuts.recording')}
                          </span>
                        ) : (
                          <Kbd className="border-none bg-transparent px-0 text-eb-text-1">
                            {combo}
                          </Kbd>
                        )}
                      </button>
                    </div>
                  );
                })}

                <div className="pt-4 flex items-center justify-end">
                  <Button
                    size="md"
                    variant="secondary"
                    onClick={() => void handleResetShortcuts()}
                  >
                    <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
                    <span>{t('settings.shortcuts.resetDefaults')}</span>
                  </Button>
                </div>
              </SettingSection>
            ) : null}

            {activeTab === 'about' ? (
              <>
                <SettingSection title={t('settings.about.sectionTitle')}>
                  <div className="py-4 flex items-start justify-between gap-4">
                    <div className="flex items-start gap-3">
                      <div className="h-10 w-10 rounded-eb-md bg-eb-bg-2 border border-eb-line-2 flex items-center justify-center shrink-0">
                        <svg
                          width="20"
                          height="20"
                          viewBox="0 0 16 16"
                          fill="none"
                          aria-hidden="true"
                        >
                          <path
                            d="M8 1.5L14.5 8L8 14.5L1.5 8L8 1.5Z"
                            stroke="var(--eb-text-1)"
                            strokeWidth="1.4"
                          />
                          <circle cx="8" cy="8" r="2" fill="var(--eb-accent)" />
                        </svg>
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-eb-title font-semibold text-eb-text-1">
                            EngiBridge
                          </span>
                          <span className="px-2 py-0.5 rounded-eb-xs bg-eb-accent-soft border border-eb-accent-line font-mono eb-tabular text-eb-caption text-eb-accent">
                            {t('app.version')}
                          </span>
                        </div>
                        <p className="mt-1 text-eb-ui text-eb-text-2">
                          {t('settings.about.description')}
                        </p>
                      </div>
                    </div>
                  </div>
                </SettingSection>

                <SettingSection title={t('settings.about.kernelsTitle')}>
                  {KERNEL_INVENTORY.map((kernel) => (
                    <div key={kernel.id} className="py-3 flex flex-col gap-0.5">
                      <span className="font-mono text-eb-ui font-medium text-eb-text-1">
                        {t(kernel.nameKey)}
                      </span>
                      <span className="text-eb-caption text-eb-text-2">{t(kernel.descKey)}</span>
                    </div>
                  ))}
                </SettingSection>

                <SettingSection title={t('settings.about.maintenanceTitle')}>
                  <SettingRow
                    title={t('settings.about.openLogs')}
                    description={t('settings.about.openLogsDesc')}
                    control={
                      <Button size="md" variant="secondary" onClick={() => void handleOpenLogs()}>
                        <FolderOpen size={14} strokeWidth={1.5} aria-hidden="true" />
                        <span>{t('settings.about.openLogsBtn')}</span>
                      </Button>
                    }
                  />

                  <SettingRow
                    title={t('settings.about.resetAll')}
                    description={t('settings.about.resetAllDesc')}
                    control={
                      confirmFactoryReset ? (
                        <div className="flex items-center gap-2">
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setConfirmFactoryReset(false)}
                          >
                            {t('common.cancel')}
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            onClick={() => void handleConfirmFactoryReset()}
                          >
                            {t('settings.about.resetAllConfirm')}
                          </Button>
                        </div>
                      ) : (
                        <Button
                          size="md"
                          variant="danger"
                          onClick={() => setConfirmFactoryReset(true)}
                        >
                          <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
                          <span>{t('settings.about.resetAllBtn')}</span>
                        </Button>
                      )
                    }
                  />
                </SettingSection>
              </>
            ) : null}
          </div>
        </ScrollArea>
      </div>
    </div>
  );
}
