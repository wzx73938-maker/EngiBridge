import * as Dialog from '@radix-ui/react-dialog';
import {
  ArrowDownToLine,
  Box,
  Cpu,
  FileText,
  Globe,
  Layers,
  Lock,
  Pencil,
  Play,
  Plus,
  Printer,
  Table,
  Trash2,
  Zap,
} from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { api, isMockMode } from '@/api';
import { MOCK_SAMPLE_FILES } from '@/api/mock';
import type { FormatInfo, QuickPreset } from '@/api/types';
import { Button, IconButton, ScrollArea, Tag, Tooltip } from '@/components/ui';
import {
  categoryLabel,
  extractDroppedPaths,
  tText,
} from '@/features/workspace/locale';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { reducedMotionTransition, springSnappy, staggerDelay } from '@/lib/motion';
import { useAppStore } from '@/store/appStore';
import { PresetEditorDialog } from './PresetEditorDialog';

function renderPresetIcon(iconName: string) {
  const props = { size: 20, strokeWidth: 1.5, 'aria-hidden': true as const };
  switch (iconName) {
    case 'printer':
      return <Printer {...props} />;
    case 'globe':
      return <Globe {...props} />;
    case 'table':
      return <Table {...props} />;
    case 'file-text':
      return <FileText {...props} />;
    case 'box':
      return <Box {...props} />;
    case 'layers':
      return <Layers {...props} />;
    case 'cpu':
      return <Cpu {...props} />;
    default:
      return <Zap {...props} />;
  }
}

export function PresetsPage() {
  const { lang, t } = useI18n();
  const reduced = useReducedMotion();

  const presets = useAppStore((s) => s.settings.presets);
  const updateSettings = useAppStore((s) => s.updateSettings);
  const applyPresetToPaths = useAppStore((s) => s.applyPresetToPaths);
  const openFileDialog = useAppStore((s) => s.openFileDialog);

  const [formats, setFormats] = useState<FormatInfo[]>([]);
  const [dragHoverId, setDragHoverId] = useState<string | null>(null);
  const [editorOpen, setEditorOpen] = useState(false);
  const [editingPreset, setEditingPreset] = useState<QuickPreset | null>(null);
  const [deletingPreset, setDeletingPreset] = useState<QuickPreset | null>(null);
  const [pendingPickerPreset, setPendingPickerPreset] = useState<QuickPreset | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    let mounted = true;
    void api.listFormats().then((list) => {
      if (mounted) {
        setFormats(list);
      }
    });
    return () => {
      mounted = false;
    };
  }, []);

  const runPresetOnPaths = async (preset: QuickPreset, paths: string[]) => {
    if (paths.length === 0) {
      return;
    }
    await applyPresetToPaths(preset, paths);
    toast.success(
      tText(
        t,
        lang,
        'presets.triggered',
        `已按「${preset.name}」启动 ${paths.length} 个文件批转`,
        `Started batch conversion for ${paths.length} file(s) with "${preset.name}"`,
      ),
    );
  };

  const handleCardClick = async (preset: QuickPreset) => {
    const picked = await openFileDialog();
    if (picked.length > 0) {
      await runPresetOnPaths(preset, picked);
      return;
    }
    setPendingPickerPreset(preset);
    fileInputRef.current?.click();
  };

  const handleSampleRun = (preset: QuickPreset) => {
    const matched = MOCK_SAMPLE_FILES.filter((sample) =>
      preset.source_categories.includes(sample.category),
    );
    const chosen = matched.length > 0 ? matched : MOCK_SAMPLE_FILES.slice(0, 1);
    void runPresetOnPaths(
      preset,
      chosen.map((s) => s.path),
    );
  };

  const handleSavePreset = async (saved: QuickPreset) => {
    const exists = presets.some((p) => p.id === saved.id);
    const nextPresets = exists
      ? presets.map((p) => (p.id === saved.id ? saved : p))
      : [...presets, saved];
    await updateSettings({ presets: nextPresets });
    toast.success(
      exists
        ? tText(t, lang, 'presets.updated', '已更新快捷预设', 'Quick preset updated')
        : tText(t, lang, 'presets.created', '已创建快捷预设', 'Quick preset created'),
      { description: saved.name },
    );
  };

  const handleConfirmDelete = async () => {
    if (!deletingPreset) {
      return;
    }
    const target = deletingPreset;
    const nextPresets = presets.filter((p) => p.id !== target.id);
    await updateSettings({ presets: nextPresets });
    setDeletingPreset(null);
    toast.success(tText(t, lang, 'presets.deleted', '已删除自定义预设', 'Custom preset deleted'), {
      description: target.name,
    });
  };

  const formatOptionBadges = (preset: QuickPreset): string[] => {
    const badges: string[] = [];
    const quality = preset.options?.cad_quality;
    if (quality === 'high') {
      badges.push(tText(t, lang, 'quality.high', '高精度', 'High'));
    } else if (quality === 'draft') {
      badges.push(tText(t, lang, 'quality.draft', '轻量', 'Draft'));
    } else if (quality === 'standard') {
      badges.push(tText(t, lang, 'quality.standard', '标准', 'Standard'));
    }
    if (preset.target_format === 'stl') {
      badges.push(preset.options?.stl_ascii ? 'ASCII' : 'Binary');
    }
    return badges;
  };

  return (
    <section
      aria-label={tText(t, lang, 'nav.presets', '快捷操作', 'Quick Presets')}
      className="flex-1 min-h-0 flex flex-col gap-4 overflow-hidden"
    >
      {/* Hidden browser picker fallback for preset click */}
      <input
        ref={fileInputRef}
        type="file"
        multiple
        tabIndex={-1}
        aria-hidden="true"
        className="sr-only"
        onChange={(event) => {
          const paths = extractDroppedPaths(event.target.files);
          if (paths.length > 0 && pendingPickerPreset) {
            void runPresetOnPaths(pendingPickerPreset, paths);
          }
          setPendingPickerPreset(null);
          event.target.value = '';
        }}
      />

      {/* Page Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 shrink-0">
        <div>
          <h1 className="text-eb-panel font-semibold tracking-tight text-eb-text-1">
            {tText(t, lang, 'presets.title', '快捷操作与预设', 'Quick Actions & Presets')}
          </h1>
          <p className="mt-1 text-eb-caption text-eb-text-2">
            {tText(
              t,
              lang,
              'presets.subtitle',
              '点击卡片选择文件，或将 1 个/多个工程文件直接拖放至卡片上，立即按预设参数并发直出桌面',
              'Click a card to select files or drag-and-drop files directly onto any preset card for instant concurrent batch conversion',
            )}
          </p>
        </div>

        <Button
          variant="primary"
          size="md"
          onClick={() => {
            setEditingPreset(null);
            setEditorOpen(true);
          }}
        >
          <Plus size={16} strokeWidth={1.5} aria-hidden="true" />
          <span>{tText(t, lang, 'presets.newButton', '新建快捷预设', 'New Preset')}</span>
        </Button>
      </div>

      {/* Preset Cards Grid */}
      <ScrollArea className="flex-1 min-h-0 -mr-2 pr-2">
        {presets.length === 0 ? (
          <div className="h-64 rounded-eb-lg border border-eb-line-1 bg-eb-bg-1 flex flex-col items-center justify-center text-center px-6 gap-3">
            <p className="text-eb-body text-eb-text-2">
              {tText(t, lang, 'presets.empty', '暂无快捷预设', 'No quick presets configured')}
            </p>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setEditingPreset(null);
                setEditorOpen(true);
              }}
            >
              <Plus size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>{tText(t, lang, 'presets.newButton', '新建快捷预设', 'New Preset')}</span>
            </Button>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pb-2">
            {presets.map((preset, index) => {
              const isDropTarget = dragHoverId === preset.id;
              const optBadges = formatOptionBadges(preset);

              return (
                <motion.div
                  key={preset.id}
                  data-testid={`preset-card-${preset.id}`}
                  data-drag-over={isDropTarget ? 'true' : 'false'}
                  role="button"
                  tabIndex={0}
                  initial={reduced ? { opacity: 0 } : { opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  whileHover={reduced ? undefined : { y: -1 }}
                  transition={
                    reduced
                      ? reducedMotionTransition
                      : { ...springSnappy, delay: staggerDelay(index) }
                  }
                  onClick={() => void handleCardClick(preset)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      void handleCardClick(preset);
                    }
                  }}
                  onDragEnter={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    setDragHoverId(preset.id);
                  }}
                  onDragOver={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    if (e.dataTransfer) {
                      e.dataTransfer.dropEffect = 'copy';
                    }
                    if (dragHoverId !== preset.id) {
                      setDragHoverId(preset.id);
                    }
                  }}
                  onDragLeave={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                      setDragHoverId((prev) => (prev === preset.id ? null : prev));
                    }
                  }}
                  onDrop={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    setDragHoverId(null);
                    const paths = extractDroppedPaths(e.dataTransfer?.files);
                    if (paths.length > 0) {
                      void runPresetOnPaths(preset, paths);
                    }
                  }}
                  className={cn(
                    'group relative rounded-eb-lg border p-5 flex flex-col gap-4 select-none cursor-pointer',
                    'transition-colors duration-120 ease-eb-out',
                    isDropTarget
                      ? 'border-eb-accent-line bg-eb-accent-soft'
                      : 'border-eb-line-1 bg-eb-bg-1 hover:border-eb-line-3 hover:bg-eb-bg-2',
                  )}
                >
                  {/* Top Row: Icon + Target Format + Builtin / Actions */}
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-3 min-w-0">
                      <div
                        className={cn(
                          'h-10 w-10 rounded-eb-md border flex items-center justify-center shrink-0 transition-colors duration-120',
                          isDropTarget
                            ? 'bg-eb-accent-soft border-eb-accent-line text-eb-accent'
                            : 'bg-eb-bg-2 border-eb-line-2 text-eb-text-1 group-hover:border-eb-line-3',
                        )}
                      >
                        {renderPresetIcon(preset.icon)}
                      </div>
                      <div className="min-w-0">
                        <h2 className="text-eb-title font-semibold text-eb-text-1 truncate">
                          {preset.name}
                        </h2>
                        <div className="mt-1 flex items-center gap-1.5">
                          <span className="inline-flex items-center h-5 px-1.5 rounded-eb-xs border border-eb-line-2 bg-eb-bg-2 eb-ext-label text-eb-caption font-semibold text-eb-text-1">
                            → {preset.target_format}
                          </span>
                          {optBadges.map((b) => (
                            <span
                              key={b}
                              className="inline-flex items-center h-5 px-1.5 rounded-eb-xs bg-eb-bg-2 text-eb-caption text-eb-text-3 font-mono"
                            >
                              {b}
                            </span>
                          ))}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-1 shrink-0">
                      {preset.builtin ? (
                        <span className="inline-flex items-center gap-1 h-6 px-2 rounded-eb-full border border-eb-line-1 bg-eb-bg-2 text-eb-caption text-eb-text-3">
                          <Lock size={11} strokeWidth={1.5} aria-hidden="true" />
                          <span>{tText(t, lang, 'presets.builtin', '内置', 'Built-in')}</span>
                        </span>
                      ) : (
                        <>
                          <Tooltip content={tText(t, lang, 'presets.edit', '编辑预设', 'Edit preset')}>
                            <IconButton
                              size="sm"
                              aria-label={tText(t, lang, 'presets.edit', '编辑预设', 'Edit preset')}
                              onClick={(e) => {
                                e.stopPropagation();
                                setEditingPreset(preset);
                                setEditorOpen(true);
                              }}
                            >
                              <Pencil size={14} strokeWidth={1.5} aria-hidden="true" />
                            </IconButton>
                          </Tooltip>
                          <Tooltip content={tText(t, lang, 'presets.delete', '删除预设', 'Delete preset')}>
                            <IconButton
                              variant="danger"
                              size="sm"
                              aria-label={tText(t, lang, 'presets.delete', '删除预设', 'Delete preset')}
                              onClick={(e) => {
                                e.stopPropagation();
                                setDeletingPreset(preset);
                              }}
                            >
                              <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                            </IconButton>
                          </Tooltip>
                        </>
                      )}
                    </div>
                  </div>

                  {/* Description */}
                  <p className="text-eb-ui text-eb-text-2 leading-relaxed">
                    {preset.description}
                  </p>

                  {/* Categories + Drop Footer */}
                  <div className="mt-auto pt-3 border-t border-eb-line-1 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {preset.source_categories.map((cat) => (
                        <Tag key={cat} category={cat}>
                          {categoryLabel(cat, t, lang)}
                        </Tag>
                      ))}
                    </div>

                    <div className="flex items-center gap-2">
                      {isMockMode ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleSampleRun(preset);
                          }}
                        >
                          <Play size={12} strokeWidth={1.5} aria-hidden="true" />
                          <span>{tText(t, lang, 'presets.trySample', '示例试跑', 'Try Sample')}</span>
                        </Button>
                      ) : null}

                      <span
                        className={cn(
                          'inline-flex items-center gap-1 text-eb-caption',
                          isDropTarget ? 'text-eb-accent font-medium' : 'text-eb-text-3',
                        )}
                      >
                        <ArrowDownToLine size={13} strokeWidth={1.5} aria-hidden="true" />
                        <span>
                          {isDropTarget
                            ? tText(t, lang, 'presets.dropNow', '松开立即按此预设转换', 'Release to convert now')
                            : tText(t, lang, 'presets.dropHint', '点击选文件或拖放至此', 'Click or drop files here')}
                        </span>
                      </span>
                    </div>
                  </div>
                </motion.div>
              );
            })}
          </div>
        )}
      </ScrollArea>

      {/* Create / Edit Modal */}
      <PresetEditorDialog
        open={editorOpen}
        onOpenChange={setEditorOpen}
        initialPreset={editingPreset}
        formats={formats}
        onSave={(preset) => void handleSavePreset(preset)}
      />

      {/* Delete Confirmation Dialog */}
      <Dialog.Root
        open={Boolean(deletingPreset)}
        onOpenChange={(open) => {
          if (!open) {
            setDeletingPreset(null);
          }
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay
            style={{ backgroundColor: 'color-mix(in srgb, var(--eb-bg-0) 68%, transparent)' }}
            className="fixed inset-0 z-50 backdrop-blur-xs"
          />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-50 -translate-x-1/2 -translate-y-1/2 w-[calc(100vw-32px)] max-w-sm rounded-eb-lg border border-eb-line-2 bg-eb-bg-1 shadow-eb-3 p-5">
            <Dialog.Title className="text-eb-title font-semibold text-eb-text-1">
              {tText(t, lang, 'presets.deleteConfirmTitle', '删除自定义预设？', 'Delete custom preset?')}
            </Dialog.Title>
            <Dialog.Description className="mt-2 text-eb-ui text-eb-text-2">
              {deletingPreset
                ? tText(
                    t,
                    lang,
                    'presets.deleteConfirmDesc',
                    `确定要删除快捷预设「${deletingPreset.name}」吗？`,
                    `Are you sure you want to delete "${deletingPreset.name}"?`,
                  )
                : ''}
            </Dialog.Description>
            <div className="mt-5 flex items-center justify-end gap-2">
              <Button variant="ghost" onClick={() => setDeletingPreset(null)}>
                {tText(t, lang, 'common.cancel', '取消', 'Cancel')}
              </Button>
              <Button variant="danger" onClick={() => void handleConfirmDelete()}>
                {tText(t, lang, 'common.delete', '删除', 'Delete')}
              </Button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </section>
  );
}
