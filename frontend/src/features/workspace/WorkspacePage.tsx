import {
  CheckCircle2,
  FileInput,
  FolderOpen,
  Layers,
  Play,
  Plus,
  RotateCcw,
  Square,
  Trash2,
} from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { isMockMode } from '@/api';
import { MOCK_SAMPLE_FILES } from '@/api/mock';
import type { CadQuality, Category, TargetOption } from '@/api/types';
import {
  Button,
  Kbd,
  ScrollArea,
  SegmentedControl,
  Tag,
  Tooltip,
  type SegmentOption,
} from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { reducedMotionTransition, springSnappy } from '@/lib/motion';
import { useAppStore } from '@/store/appStore';
import { CATEGORY_COLOR_VAR, categoryLabel, tText } from './locale';
import { WorkspaceItemRow } from './WorkspaceItemRow';

type CategoryFilter = 'all' | Category;

const CATEGORY_CAPSULES: readonly { id: Category; fallback: string }[] = [
  { id: 'cad', fallback: '.STEP · .IGES · .BREP · .SLDPRT · .CATPART' },
  { id: 'mesh', fallback: '.STL · .OBJ · .PLY · .3MF · .GLB' },
  { id: 'cae', fallback: '.MSH · .VTK · .VTU · .XDMF · .MESH · .INP · .CDB · .CGNS' },
  { id: 'drawing', fallback: '.DXF · .DWG · .SVG · .PDF · .DOCX · .TXT · .PNG · .JPG · .TIFF' },
  { id: 'data', fallback: '.MAT · .CSV · .XLSX · .HDF5 · .PARQUET' },
];

const CORNER_TICKS = [
  { key: 'tl', pos: 'top-4 left-4 border-t-2 border-l-2 rounded-tl-eb-xs', dx: 6, dy: 6 },
  { key: 'tr', pos: 'top-4 right-4 border-t-2 border-r-2 rounded-tr-eb-xs', dx: -6, dy: 6 },
  { key: 'bl', pos: 'bottom-4 left-4 border-b-2 border-l-2 rounded-bl-eb-xs', dx: 6, dy: -6 },
  { key: 'br', pos: 'bottom-4 right-4 border-b-2 border-r-2 rounded-br-eb-xs', dx: -6, dy: -6 },
] as const;

export type WorkspacePageProps = {
  onPickFiles: () => void;
};

type CommonTargetChip = {
  id: string;
  label: string;
  category: Category;
  compatibleCount: number;
  selectedCount: number;
};

export function WorkspacePage({ onPickFiles }: WorkspacePageProps) {
  const { lang, t } = useI18n();
  const reduced = useReducedMotion();

  const workspaceItems = useAppStore((s) => s.workspaceItems);
  const activeBatch = useAppStore((s) => s.activeBatch);
  const isDraggingOver = useAppStore((s) => s.isDraggingOver);
  const settings = useAppStore((s) => s.settings);
  const formats = useAppStore((s) => s.formats);
  const outputDir = useAppStore((s) => s.outputDir);

  const addFilesToWorkspace = useAppStore((s) => s.addFilesToWorkspace);
  const removeWorkspaceItem = useAppStore((s) => s.removeWorkspaceItem);
  const clearWorkspace = useAppStore((s) => s.clearWorkspace);
  const clearCompletedWorkspaceItems = useAppStore((s) => s.clearCompletedWorkspaceItems);
  const setWorkspaceItemTarget = useAppStore((s) => s.setWorkspaceItemTarget);
  const setWorkspaceItemOptions = useAppStore((s) => s.setWorkspaceItemOptions);
  const setAllCompatibleTargets = useAppStore((s) => s.setAllCompatibleTargets);
  const startWorkspaceBatch = useAppStore((s) => s.startWorkspaceBatch);
  const cancelWorkspaceBatch = useAppStore((s) => s.cancelWorkspaceBatch);
  const retryFailedWorkspaceItems = useAppStore((s) => s.retryFailedWorkspaceItems);
  const reveal = useAppStore((s) => s.reveal);

  const [categoryFilter, setCategoryFilter] = useState<CategoryFilter>('all');
  const [batchCadQuality, setBatchCadQuality] = useState<CadQuality>(
    settings.default_cad_quality,
  );
  const [batchStlAscii, setBatchStlAscii] = useState<boolean>(settings.default_stl_ascii);

  useEffect(() => {
    setBatchCadQuality(settings.default_cad_quality);
    setBatchStlAscii(settings.default_stl_ascii);
  }, [settings.default_cad_quality, settings.default_stl_ascii]);

  const formatListFor = (category: Category, fallback: string): string => {
    const exts = formats
      .filter((f) => f.category === category)
      .flatMap((f) => f.extensions)
      .map((ext) => ext.toUpperCase());
    return exts.length > 0 ? Array.from(new Set(exts)).join(' · ') : fallback;
  };

  const visibleItems = useMemo(() => {
    if (categoryFilter === 'all') {
      return workspaceItems;
    }
    return workspaceItems.filter(
      (item) => item.inspect?.source_format?.category === categoryFilter,
    );
  }, [categoryFilter, workspaceItems]);

  const categorySegmentOptions: SegmentOption<CategoryFilter>[] = useMemo(() => {
    const cats: CategoryFilter[] = ['all', 'cad', 'mesh', 'cae', 'drawing', 'data'];
    return cats.map((cat) => ({
      value: cat,
      label: categoryLabel(cat, t, lang),
      count:
        cat === 'all'
          ? workspaceItems.length
          : workspaceItems.filter((it) => it.inspect?.source_format?.category === cat).length,
    }));
  }, [lang, t, workspaceItems]);

  // Compute common available targets across currently visible items
  const commonTargets: CommonTargetChip[] = useMemo(() => {
    const map = new Map<string, CommonTargetChip>();
    for (const item of visibleItems) {
      const targets = item.inspect?.targets ?? [];
      for (const opt of targets) {
        if (!opt.available) {
          continue;
        }
        const existing = map.get(opt.format.id);
        const isSelected = item.targetFormat === opt.format.id;
        if (existing) {
          existing.compatibleCount += 1;
          if (isSelected) {
            existing.selectedCount += 1;
          }
        } else {
          map.set(opt.format.id, {
            id: opt.format.id,
            label: opt.format.label,
            category: opt.format.category,
            compatibleCount: 1,
            selectedCount: isSelected ? 1 : 0,
          });
        }
      }
    }
    return Array.from(map.values())
      .sort((a, b) => b.compatibleCount - a.compatibleCount || a.id.localeCompare(b.id))
      .slice(0, 10);
  }, [visibleItems]);

  // Determine whether contextual CAD->Mesh or STL options capsule should be shown
  const { showCadQuality, showStlEncoding } = useMemo(() => {
    let cadToMesh = false;
    let stlTarget = false;
    for (const item of visibleItems) {
      const srcCat = item.inspect?.source_format?.category;
      const targetOpt = item.inspect?.targets.find((opt) => opt.format.id === item.targetFormat);
      if (srcCat === 'cad' && targetOpt?.format.category === 'mesh') {
        cadToMesh = true;
      }
      if (item.targetFormat === 'stl') {
        stlTarget = true;
      }
    }
    return { showCadQuality: cadToMesh, showStlEncoding: stlTarget };
  }, [visibleItems]);

  const counts = useMemo(() => {
    let ready = 0;
    let running = 0;
    let succeeded = 0;
    let failed = 0;
    let inspecting = 0;
    for (const item of workspaceItems) {
      if (item.job) {
        if (item.job.state === 'queued' || item.job.state === 'running') {
          running += 1;
        } else if (item.job.state === 'succeeded') {
          succeeded += 1;
        } else {
          failed += 1;
        }
      } else if (item.inspectError) {
        failed += 1;
      } else if (!item.inspect) {
        inspecting += 1;
      } else if (item.targetFormat && item.inspect.source_format) {
        ready += 1;
      }
    }
    return { ready, running, succeeded, failed, inspecting };
  }, [workspaceItems]);

  const isBatchRunning =
    counts.running > 0 || activeBatch?.state === 'running' || activeBatch?.state === 'queued';

  const handleApplyCadQuality = (quality: CadQuality) => {
    setBatchCadQuality(quality);
    for (const item of workspaceItems) {
      const srcCat = item.inspect?.source_format?.category;
      const targetOpt = item.inspect?.targets.find((opt) => opt.format.id === item.targetFormat);
      if (srcCat === 'cad' && targetOpt?.format.category === 'mesh') {
        setWorkspaceItemOptions(item.id, { ...item.options, cad_quality: quality });
      }
    }
  };

  const handleApplyStlAscii = (ascii: boolean) => {
    setBatchStlAscii(ascii);
    for (const item of workspaceItems) {
      if (item.targetFormat === 'stl') {
        setWorkspaceItemOptions(item.id, { ...item.options, stl_ascii: ascii });
      }
    }
  };

  const handleSelectItemTarget = (id: string, option: TargetOption) => {
    setWorkspaceItemTarget(id, option.format.id);
    const targetIsStl = option.format.id === 'stl';
    const item = workspaceItems.find((it) => it.id === id);
    const isCadToMesh =
      item?.inspect?.source_format?.category === 'cad' && option.format.category === 'mesh';
    if (isCadToMesh || targetIsStl) {
      setWorkspaceItemOptions(id, {
        ...(item?.options ?? {}),
        cad_quality: batchCadQuality,
        stl_ascii: batchStlAscii,
      });
    }
  };

  const handleRevealPath = async (targetPath: string) => {
    await reveal(targetPath);
    toast.success(
      tText(t, lang, 'common.revealed', '已定位到输出位置', 'Opened in file explorer'),
      { description: targetPath },
    );
  };

  const handleLoadMixedSamples = () => {
    const mixedPaths = MOCK_SAMPLE_FILES.filter((s) =>
      ['STEP', 'MAT', 'DXF', 'MSH'].includes(s.ext),
    ).map((s) => s.path);
    void addFilesToWorkspace(mixedPaths);
  };

  const cadQualityOptions: SegmentOption<CadQuality>[] = [
    { value: 'draft', label: tText(t, lang, 'workspace.qualityDraft', '轻量', 'Draft') },
    { value: 'standard', label: tText(t, lang, 'workspace.qualityStandard', '标准', 'Standard') },
    { value: 'high', label: tText(t, lang, 'workspace.qualityHigh', '高精度', 'High') },
  ];

  const stlEncodingOptions: SegmentOption<'binary' | 'ascii'>[] = [
    { value: 'binary', label: tText(t, lang, 'workspace.stlBinary', 'Binary', 'Binary') },
    { value: 'ascii', label: tText(t, lang, 'workspace.stlAscii', 'ASCII', 'ASCII') },
  ];

  // Empty State: Precision Instrument Blueprint Dropzone
  if (workspaceItems.length === 0) {
    return (
      <section
        aria-label={tText(t, lang, 'workspace.title', '转换工作台', 'Conversion Workspace')}
        data-dragging={isDraggingOver ? 'true' : 'false'}
        className={cn(
          'relative flex-1 min-h-0 flex flex-col items-center justify-center overflow-hidden',
          'rounded-eb-xl border transition-colors duration-200 ease-eb-out select-none',
          isDraggingOver
            ? 'border-eb-accent-line bg-eb-accent-soft'
            : 'border-eb-line-2 bg-eb-bg-1',
        )}
      >
        <motion.div
          aria-hidden="true"
          animate={
            reduced
              ? { opacity: isDraggingOver ? 0.9 : 0.72 }
              : { scale: isDraggingOver ? 1.01 : 1, opacity: isDraggingOver ? 0.92 : 0.75 }
          }
          transition={reduced ? reducedMotionTransition : springSnappy}
          className="pointer-events-none absolute inset-0 eb-blueprint-grid"
        />

        {CORNER_TICKS.map((tick) => (
          <motion.span
            key={tick.key}
            aria-hidden="true"
            animate={
              reduced
                ? { opacity: isDraggingOver ? 1 : 0.45 }
                : {
                    x: isDraggingOver ? tick.dx : 0,
                    y: isDraggingOver ? tick.dy : 0,
                    opacity: isDraggingOver ? 1 : 0.45,
                  }
            }
            transition={reduced ? reducedMotionTransition : springSnappy}
            className={cn(
              'pointer-events-none absolute h-4 w-4 transition-colors duration-200',
              tick.pos,
              isDraggingOver ? 'border-eb-accent' : 'border-eb-line-3',
            )}
          />
        ))}

        <div className="relative z-10 flex flex-col items-center text-center px-6 max-w-2xl">
          <div
            className={cn(
              'h-16 w-16 rounded-eb-lg border flex items-center justify-center mb-6 transition-colors duration-200 ease-eb-out',
              isDraggingOver
                ? 'bg-eb-accent-soft border-eb-accent-line text-eb-accent'
                : 'bg-eb-bg-2 border-eb-line-2 text-eb-text-1',
            )}
          >
            <FileInput size={32} strokeWidth={1.5} aria-hidden="true" />
          </div>

          <h1 className="text-eb-hero font-semibold tracking-tight text-eb-text-1">
            {isDraggingOver
              ? tText(t, lang, 'workspace.dropTitleActive', '松开以加入转换队列', 'Release to add to queue')
              : tText(t, lang, 'workspace.dropTitle', '拖入工程文件', 'Drop Engineering Files')}
          </h1>

          <p className="mt-2 text-eb-ui text-eb-text-2 text-balance">
            {tText(
              t,
              lang,
              'workspace.dropSubtitle',
              '支持 40+ 种 CAD / 网格 / CAE 仿真 / 工程图纸 / 科学计算数据格式 · 多文件异构并发直出',
              'Supports 40+ CAD / Mesh / CAE / Drawing / Scientific Data formats · Multi-file concurrent batching',
            )}
          </p>

          <div className="mt-6 flex items-center gap-3">
            <Button variant="primary" size="lg" onClick={onPickFiles}>
              <FolderOpen size={16} strokeWidth={1.5} aria-hidden="true" />
              <span>{tText(t, lang, 'workspace.selectFiles', '选择文件', 'Select Files')}</span>
              <Kbd className="ml-1 bg-eb-bg-0/20 border-eb-on-accent/20 text-eb-on-accent">
                Ctrl+O
              </Kbd>
            </Button>
          </div>

          <div className="mt-8 flex flex-wrap items-center justify-center gap-2">
            {CATEGORY_CAPSULES.map((cat) => (
              <Tooltip
                key={cat.id}
                content={formatListFor(cat.id, cat.fallback)}
                side="bottom"
              >
                <span tabIndex={0} className="rounded-eb-full">
                  <Tag category={cat.id}>{categoryLabel(cat.id, t, lang)}</Tag>
                </span>
              </Tooltip>
            ))}
          </div>
        </div>

        {/* Browser Mock Quick Sample Strip (single + mixed multi-file batch) */}
        {isMockMode ? (
          <div className="relative z-10 mt-8 px-6 flex flex-col items-center gap-2.5">
            <div className="flex flex-wrap items-center justify-center gap-2">
              <span className="text-eb-caption text-eb-text-3 mr-1">
                {tText(t, lang, 'workspace.sampleLabel', '示例文件：', 'Sample files:')}
              </span>
              {MOCK_SAMPLE_FILES.map((sample) => (
                <button
                  key={sample.path}
                  type="button"
                  onClick={() => void addFilesToWorkspace([sample.path])}
                  className={cn(
                    'inline-flex items-center gap-1.5 h-7 px-2.5 rounded-eb-sm border border-eb-line-1',
                    'bg-eb-bg-2 text-eb-caption text-eb-text-2 hover:bg-eb-bg-3 hover:text-eb-text-1 hover:border-eb-line-2',
                    'transition-colors duration-120 ease-eb-out cursor-pointer',
                  )}
                >
                  <span className="eb-ext-label text-eb-text-1">{sample.ext}</span>
                  <span>{sample.label}</span>
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={handleLoadMixedSamples}
              className={cn(
                'inline-flex items-center gap-1.5 h-7 px-3 rounded-eb-full border border-eb-accent-line',
                'bg-eb-accent-soft text-eb-caption font-medium text-eb-accent hover:bg-eb-accent/20',
                'transition-colors duration-120 ease-eb-out cursor-pointer',
              )}
            >
              <Layers size={13} strokeWidth={1.5} aria-hidden="true" />
              <span>
                {tText(
                  t,
                  lang,
                  'workspace.loadMixedBatchSample',
                  '载入混合多文件并发示例（STEP + MAT + DXF + MSH）',
                  'Load Mixed Multi-File Batch Sample (STEP + MAT + DXF + MSH)',
                )}
              </span>
            </button>
          </div>
        ) : null}
      </section>
    );
  }

  // Loaded Queue State (1 or N files unified cleanly)
  return (
    <section
      aria-label={tText(t, lang, 'workspace.title', '转换工作台', 'Conversion Workspace')}
      className="flex-1 min-h-0 flex flex-col gap-4 overflow-hidden"
    >
      {/* Top Batch Unified Target Bar */}
      <div className="rounded-eb-lg border border-eb-line-1 bg-eb-bg-1 p-3.5 flex flex-col gap-3 shrink-0">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-baseline gap-2.5">
            <h1 className="text-eb-title font-semibold text-eb-text-1">
              {tText(t, lang, 'workspace.title', '转换工作台', 'Conversion Workspace')}
            </h1>
            <span className="font-mono eb-tabular text-eb-caption text-eb-text-3">
              {tText(
                t,
                lang,
                'workspace.itemCount',
                `${workspaceItems.length} 个文件`,
                `${workspaceItems.length} file(s)`,
                { count: workspaceItems.length },
              )}
            </span>
          </div>

          <SegmentedControl
            aria-label={tText(t, lang, 'workspace.filterCategory', '按文件类别筛选队列', 'Filter queue by category')}
            layoutId="eb-workspace-category"
            value={categoryFilter}
            onValueChange={setCategoryFilter}
            options={categorySegmentOptions}
          />
        </div>

        {/* Common Targets 1-click bar + Contextual Param Capsule */}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-2.5 border-t border-eb-line-1">
          <div className="flex flex-wrap items-center gap-1.5 min-w-0">
            <span className="text-eb-caption text-eb-text-3 mr-1 select-none shrink-0">
              {tText(t, lang, 'workspace.batchTargetLabel', '批量统一目标', 'Batch target')}:
            </span>
            {commonTargets.length === 0 ? (
              <span className="text-eb-caption text-eb-text-3">
                {tText(t, lang, 'workspace.inspecting', '正在识别格式…', 'Inspecting formats…')}
              </span>
            ) : (
              commonTargets.map((chip) => {
                const allSelected =
                  chip.compatibleCount > 0 && chip.selectedCount === chip.compatibleCount;
                return (
                  <Tooltip
                    key={chip.id}
                    content={`${chip.label} · ${tText(
                      t,
                      lang,
                      'workspace.compatibleCount',
                      `兼容队列中 ${chip.compatibleCount} 个文件`,
                      `Compatible with ${chip.compatibleCount} file(s)`,
                    )}`}
                  >
                    <button
                      type="button"
                      disabled={isBatchRunning}
                      onClick={() => {
                        setAllCompatibleTargets(chip.id);
                        toast.info(
                          tText(
                            t,
                            lang,
                            'workspace.appliedTarget',
                            `已将兼容项设为 ${chip.id.toUpperCase()}`,
                            `Set compatible files to ${chip.id.toUpperCase()}`,
                          ),
                        );
                      }}
                      className={cn(
                        'inline-flex items-center gap-1.5 h-7 px-2.5 rounded-eb-sm border text-eb-caption cursor-pointer select-none',
                        'transition-colors duration-120 ease-eb-out disabled:opacity-45 disabled:cursor-not-allowed',
                        allSelected
                          ? 'border-eb-accent-line bg-eb-accent-soft text-eb-text-1'
                          : 'border-eb-line-2 bg-eb-bg-2 text-eb-text-2 hover:bg-eb-bg-3 hover:text-eb-text-1 hover:border-eb-line-3',
                      )}
                    >
                      <span
                        aria-hidden="true"
                        style={{ backgroundColor: CATEGORY_COLOR_VAR[chip.category] }}
                        className="h-1.5 w-1.5 rounded-eb-full shrink-0"
                      />
                      <span className="eb-ext-label font-semibold">{chip.id}</span>
                      <span className="font-mono eb-tabular text-eb-text-3">
                        {chip.compatibleCount}
                      </span>
                    </button>
                  </Tooltip>
                );
              })
            )}
          </div>

          {showCadQuality || showStlEncoding ? (
            <div
              data-testid="workspace-param-capsule"
              className="flex flex-wrap items-center gap-3 px-2.5 py-1 rounded-eb-md border border-eb-line-1 bg-eb-bg-0 shrink-0"
            >
              {showCadQuality ? (
                <div className="flex items-center gap-2">
                  <span className="text-eb-caption text-eb-text-3 select-none">
                    {tText(t, lang, 'workspace.cadQuality', 'CAD 离散精度', 'CAD Quality')}
                  </span>
                  <SegmentedControl
                    aria-label={tText(t, lang, 'workspace.cadQuality', 'CAD 离散精度', 'CAD Quality')}
                    layoutId="eb-workspace-cad-quality"
                    value={batchCadQuality}
                    onValueChange={handleApplyCadQuality}
                    options={cadQualityOptions}
                  />
                </div>
              ) : null}

              {showStlEncoding ? (
                <div className="flex items-center gap-2">
                  <span className="text-eb-caption text-eb-text-3 select-none">
                    {tText(t, lang, 'workspace.stlEncoding', 'STL 编码', 'STL Encoding')}
                  </span>
                  <SegmentedControl
                    aria-label={tText(t, lang, 'workspace.stlEncoding', 'STL 编码', 'STL Encoding')}
                    layoutId="eb-workspace-stl-encoding"
                    value={batchStlAscii ? 'ascii' : 'binary'}
                    onValueChange={(v) => handleApplyStlAscii(v === 'ascii')}
                    options={stlEncodingOptions}
                  />
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>

      {/* Queue Rows List */}
      <ScrollArea className="flex-1 min-h-0 -mr-2 pr-2" viewportClassName="*:w-full *:table-fixed">
        {visibleItems.length === 0 ? (
          <div className="h-48 rounded-eb-lg border border-eb-line-1 bg-eb-bg-1 flex flex-col items-center justify-center gap-3 text-center px-6">
            <p className="text-eb-ui text-eb-text-2">
              {tText(t, lang, 'workspace.emptyFilter', '当前分类筛选下暂无文件', 'No files in this category filter')}
            </p>
            <Button variant="secondary" size="sm" onClick={() => setCategoryFilter('all')}>
              {tText(t, lang, 'category.all', '全部', 'All')}
            </Button>
          </div>
        ) : (
          <div className="flex flex-col gap-2 pb-2">
            <AnimatePresence initial={false}>
              {visibleItems.map((item, idx) => (
                <WorkspaceItemRow
                  key={item.id}
                  item={item}
                  index={idx}
                  compact={settings.compact_mode}
                  onSelectTarget={handleSelectItemTarget}
                  onRemove={removeWorkspaceItem}
                  onReveal={(path) => void handleRevealPath(path)}
                  onRetry={(id) => void retryFailedWorkspaceItems(id)}
                />
              ))}
            </AnimatePresence>
          </div>
        )}
      </ScrollArea>

      {/* Bottom Sticky Action Bar */}
      <div className="rounded-eb-lg border border-eb-line-2 bg-eb-bg-1 px-4 py-3 flex flex-wrap items-center justify-between gap-3 shrink-0">
        {/* Status Summary */}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-eb-caption text-eb-text-2 font-mono eb-tabular">
          <span>
            {tText(
              t,
              lang,
              'workspace.readyConcurrencySummary',
              `已就绪 ${counts.ready} 个文件 · 并发数 ${settings.max_concurrency}`,
              `${counts.ready} ready · concurrency ${settings.max_concurrency}`,
            )}
          </span>
          {counts.running > 0 ? (
            <span className="text-eb-accent font-medium">
              {tText(t, lang, 'workspace.runningCount', `进行中 ${counts.running}`, `Running ${counts.running}`)}
            </span>
          ) : null}
          {counts.succeeded > 0 ? (
            <span className="inline-flex items-center gap-1 text-eb-success font-medium">
              <CheckCircle2 size={13} strokeWidth={1.5} aria-hidden="true" />
              <span>
                {tText(t, lang, 'workspace.doneCount', `已完成 ${counts.succeeded}`, `Done ${counts.succeeded}`)}
              </span>
            </span>
          ) : null}
          {counts.failed > 0 ? (
            <span className="text-eb-danger font-medium">
              {tText(t, lang, 'workspace.failedCount', `失败 ${counts.failed}`, `Failed ${counts.failed}`)}
            </span>
          ) : null}
        </div>

        {/* Action Controls */}
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" size="sm" onClick={onPickFiles}>
            <Plus size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>{tText(t, lang, 'workspace.addFiles', '追加文件', 'Add Files')}</span>
          </Button>

          {counts.succeeded > 0 ? (
            <Button variant="ghost" size="sm" onClick={clearCompletedWorkspaceItems}>
              <span>{tText(t, lang, 'workspace.clearCompleted', '清空已完成', 'Clear Done')}</span>
            </Button>
          ) : null}

          {counts.failed > 0 && !isBatchRunning ? (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => void retryFailedWorkspaceItems()}
            >
              <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>{tText(t, lang, 'workspace.retryFailed', '重试失败项', 'Retry Failed')}</span>
            </Button>
          ) : null}

          <Tooltip content={outputDir}>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => void handleRevealPath(outputDir)}
            >
              <FolderOpen size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>{tText(t, lang, 'workspace.openOutputDir', '打开输出目录', 'Open Output Dir')}</span>
            </Button>
          </Tooltip>

          {!isBatchRunning ? (
            <Tooltip content={tText(t, lang, 'workspace.clearQueue', '清空队列', 'Clear Queue')}>
              <Button variant="ghost" size="sm" onClick={clearWorkspace}>
                <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                <span className="hidden sm:inline">
                  {tText(t, lang, 'workspace.clearQueue', '清空队列', 'Clear')}
                </span>
              </Button>
            </Tooltip>
          ) : null}

          {isBatchRunning ? (
            <Button
              variant="danger"
              size="md"
              onClick={() => void cancelWorkspaceBatch()}
            >
              <Square size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>{tText(t, lang, 'workspace.cancelAll', '取消全部', 'Cancel All')}</span>
            </Button>
          ) : (
            <Button
              variant="primary"
              size="md"
              disabled={counts.ready === 0 || counts.inspecting > 0}
              onClick={() => void startWorkspaceBatch()}
            >
              <Play size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>
                {tText(t, lang, 'workspace.convertAllConcurrently', '全部同时转换', 'Convert All Concurrently')}
              </span>
            </Button>
          )}
        </div>
      </div>
    </section>
  );
}
