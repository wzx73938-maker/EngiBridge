import {
  AlertTriangle,
  CheckCircle2,
  ArrowRight,
  FolderOpen,
  RotateCcw,
  X,
} from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import type { TargetOption } from '@/api/types';
import { IconButton, Progress, SegmentedControl, StatusDot, Tooltip } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { formatBytes, middleEllipsis } from '@/lib/format';
import { reducedMotionTransition, staggerDelay } from '@/lib/motion';
import { useAppStore, type WorkspaceItem } from '@/store/appStore';
import { CATEGORY_COLOR_VAR, isKnownCategory, tText } from './locale';
import { TargetFormatPicker } from './TargetFormatPicker';

export type WorkspaceItemRowProps = {
  item: WorkspaceItem;
  index: number;
  compact?: boolean;
  onSelectTarget: (id: string, option: TargetOption) => void;
  onRemove: (id: string) => void;
  onReveal: (path: string) => void;
  onRetry: (id: string) => void;
};

type DerivedStatus =
  | 'inspecting'
  | 'idle'
  | 'inspect_error'
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled';

function deriveItemStatus(item: WorkspaceItem): DerivedStatus {
  if (item.job) {
    return item.job.state;
  }
  if (item.inspectError) {
    return 'inspect_error';
  }
  if (!item.inspect) {
    return 'inspecting';
  }
  return 'idle';
}

function normalizeProgress(raw: number): number {
  if (!Number.isFinite(raw) || raw <= 0) {
    return 0;
  }
  const pct = raw <= 1 ? raw * 100 : raw;
  return Math.max(0, Math.min(100, Math.round(pct)));
}

export function WorkspaceItemRow({
  item,
  index,
  compact = false,
  onSelectTarget,
  onRemove,
  onReveal,
  onRetry,
}: WorkspaceItemRowProps) {
  const { lang, t } = useI18n();
  const reduced = useReducedMotion();

  const setOptions = useAppStore((s) => s.setWorkspaceItemOptions);
  const centerline = item.options.trace_mode === 'centerline';
  const status = deriveItemStatus(item);
  const sourceFormat = item.inspect?.source_format ?? null;
  const targets = item.inspect?.targets ?? [];
  const availableTargets = targets.filter((opt) => opt.available);
  const selectedOption = targets.find((opt) => opt.format.id === item.targetFormat) ?? null;
  const missingHint = (() => {
    if (sourceFormat && targets.length === 0) {
      return tText(
        t, lang, 'workspace.outputOnly',
        `${sourceFormat.id.toUpperCase()} 目前仅支持作为输出格式，请选择其他源文件。`,
        `${sourceFormat.id.toUpperCase()} is output-only. Choose a different source file.`,
      );
    }
    if (availableTargets.length > 0 || targets.length === 0) {
      return null;
    }
    const hint = targets[0]?.install_hints?.[0];
    if (hint) {
      return hint.free_alternative ? `${hint.title} · ${hint.free_alternative}` : hint.title;
    }
    const missing = targets[0]?.missing_engines ?? [];
    if (missing.length > 0) {
      return tText(
        t,
        lang,
        'workspace.missingEngineHint',
        `缺少本机引擎：${missing.join(', ')}`,
        `Missing local engine: ${missing.join(', ')}`,
      );
    }
    return null;
  })();

  const isInspecting = status === 'inspecting';
  const isRunning = status === 'queued' || status === 'running';
  const isSucceeded = status === 'succeeded';
  const isFailed = status === 'failed' || status === 'inspect_error';
  const isCancelled = status === 'cancelled';

  const catColor = isKnownCategory(sourceFormat?.category)
    ? CATEGORY_COLOR_VAR[sourceFormat.category]
    : 'var(--eb-text-3)';

  const progressPct = isSucceeded ? 100 : normalizeProgress(item.job?.progress ?? 0);
  const route = item.job?.route ?? selectedOption?.route;
  const routeHops = route?.display_path ?? [];
  const lossNotes = route?.loss_notes ?? [];
  const isLossy = route?.fidelity !== 'lossless' && lossNotes.length > 0;

  const outputPath = item.job?.primary_output ?? item.job?.outputs?.[0] ?? null;
  const errorText = item.inspectError ?? item.job?.error?.message ?? null;
  const stageMessage = item.job?.message || '';

  const statusMeta = (() => {
    switch (status) {
      case 'inspecting':
        return {
          dot: 'scanning' as const,
          label: tText(t, lang, 'workspace.status.inspecting', '识别中', 'Inspecting'),
          colorClass: 'text-eb-accent',
        };
      case 'queued':
        return {
          dot: 'scanning' as const,
          label: tText(t, lang, 'workspace.status.queued', '排队中', 'Queued'),
          colorClass: 'text-eb-text-2',
        };
      case 'running':
        return {
          dot: 'scanning' as const,
          label: tText(t, lang, 'workspace.status.running', '转换中', 'Converting'),
          colorClass: 'text-eb-accent',
        };
      case 'succeeded':
        return {
          dot: 'available' as const,
          label: tText(t, lang, 'workspace.status.succeeded', '已完成', 'Done'),
          colorClass: 'text-eb-success',
        };
      case 'failed':
        return {
          dot: 'unavailable' as const,
          label: tText(t, lang, 'workspace.status.failed', '失败', 'Failed'),
          colorClass: 'text-eb-danger',
        };
      case 'inspect_error':
        return {
          dot: 'unavailable' as const,
          label: tText(t, lang, 'workspace.inspectFailed', '无法识别', 'Unrecognized'),
          colorClass: 'text-eb-danger',
        };
      case 'cancelled':
        return {
          dot: 'unavailable' as const,
          label: tText(t, lang, 'workspace.status.cancelled', '已取消', 'Cancelled'),
          colorClass: 'text-eb-text-3',
        };
      default:
        return {
          dot: sourceFormat ? ('available' as const) : ('unavailable' as const),
          label: tText(t, lang, 'workspace.status.idle', '就绪', 'Ready'),
          colorClass: 'text-eb-text-2',
        };
    }
  })();

  const showProgressBar =
    isInspecting || isRunning || status === 'failed' || isCancelled;

  return (
    <motion.article
      layout="position"
      data-testid={`workspace-item-${item.id}`}
      data-status={status}
      initial={reduced ? { opacity: 0 } : { opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0 }}
      transition={
        reduced
          ? reducedMotionTransition
          : { duration: 0.16, delay: staggerDelay(index), ease: [0.16, 1, 0.3, 1] }
      }
      className={cn(
        'rounded-eb-lg border bg-eb-bg-1 transition-colors duration-120',
        isRunning
          ? 'border-eb-accent-line'
          : isFailed
            ? 'border-eb-danger/40'
            : 'border-eb-line-1 hover:border-eb-line-2',
        compact ? 'px-3 py-2' : 'px-5 py-4',
      )}
    >
      {/* Primary Row */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Left: Category dot + source ext + filename + size */}
        <div className="min-w-0 flex-1 flex items-center gap-3">
          <span
            aria-hidden="true"
            style={{ backgroundColor: catColor }}
            className="h-1.5 w-1.5 rounded-eb-full shrink-0"
          />

          <span className="inline-flex items-center h-10 px-3 rounded-eb-md border border-eb-line-2 bg-eb-bg-2 eb-ext-label text-eb-caption font-semibold text-eb-text-1 shrink-0">
            {sourceFormat?.id ?? (isInspecting ? '...' : '?')}
          </span>

          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 min-w-0">
              <Tooltip content={item.sourcePath} side="top">
                <span className="text-eb-body font-medium text-eb-text-1 truncate">
                  {middleEllipsis(item.fileName, 40)}
                </span>
              </Tooltip>
              {item.sizeBytes > 0 ? (
                <span className="font-mono eb-tabular text-eb-caption text-eb-text-3 shrink-0">
                  {formatBytes(item.sizeBytes)}
                </span>
              ) : null}
            </div>

            {/* Route hops + Loss warning OR Error text OR Offline missing-engine guidance */}
            {errorText ? (
              <p className="mt-1 text-eb-caption text-eb-danger wrap-anywhere">{errorText}</p>
            ) : missingHint ? (
              <Tooltip content={missingHint} side="top">
                <p className="mt-0.5 inline-flex items-center gap-1.5 text-eb-caption text-eb-warning max-w-full">
                  <AlertTriangle size={12} strokeWidth={1.5} className="shrink-0" aria-hidden="true" />
                  <span className="truncate">{missingHint}</span>
                </p>
              </Tooltip>
            ) : routeHops.length >= 2 ? (
              <div className="mt-1 flex items-center gap-2 text-eb-caption text-eb-text-2">
                <span className="inline-flex flex-wrap items-center gap-1 font-mono">
                  {routeHops.map((hop, idx) => (
                    <span key={`${hop}-${idx}`} className="inline-flex items-center gap-1">
                      <span className="uppercase">{hop}</span>
                      {idx < routeHops.length - 1 ? (
                        <ArrowRight size={11} strokeWidth={1.5} aria-hidden="true" />
                      ) : null}
                    </span>
                  ))}
                </span>

                {isLossy ? (
                  <Tooltip content={lossNotes.join('；')} side="top">
                    <span
                      tabIndex={0}
                      className="inline-flex items-center gap-1 text-eb-warning cursor-help rounded-eb-xs"
                      aria-label={tText(
                        t,
                        lang,
                        'workspace.lossWarning',
                        '有损转换提示',
                        'Lossy conversion note',
                      )}
                    >
                      <AlertTriangle size={12} strokeWidth={1.5} aria-hidden="true" />
                    </span>
                  </Tooltip>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>

        {/* Right: Independent Target Picker + Quick Row Actions */}
        <div className="flex items-center gap-2 shrink-0">
          <TargetFormatPicker
            targets={targets}
            selectedFormatId={item.targetFormat}
            disabled={isInspecting || isRunning || targets.length === 0}
            onSelect={(opt) => onSelectTarget(item.id, opt)}
            ariaLabel={`${item.fileName} ${tText(t, lang, 'workspace.selectTarget', '目标格式', 'Target format')}`}
          />

          <div className="flex items-center gap-1">
            {isSucceeded && outputPath ? (
              <Tooltip
                content={tText(t, lang, 'workspace.openOutput', '打开位置', 'Reveal in folder')}
              >
                <IconButton
                  variant="secondary"
                  size="sm"
                  aria-label={tText(t, lang, 'workspace.openOutput', '打开位置', 'Reveal in folder')}
                  onClick={() => onReveal(outputPath)}
                >
                  <FolderOpen size={14} strokeWidth={1.5} aria-hidden="true" />
                </IconButton>
              </Tooltip>
            ) : null}

            {status === 'failed' || isCancelled ? (
              <Tooltip content={tText(t, lang, 'common.retry', '重试', 'Retry')}>
                <IconButton
                  variant="secondary"
                  size="sm"
                  aria-label={tText(t, lang, 'common.retry', '重试', 'Retry')}
                  onClick={() => onRetry(item.id)}
                >
                  <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
                </IconButton>
              </Tooltip>
            ) : null}

            <Tooltip content={tText(t, lang, 'workspace.removeItem', '移除该项', 'Remove item')}>
              <IconButton
                variant="danger"
                size="sm"
                disabled={isRunning}
                aria-label={tText(t, lang, 'workspace.removeItem', '移除该项', 'Remove item')}
                onClick={() => onRemove(item.id)}
              >
                <X size={14} strokeWidth={1.5} aria-hidden="true" />
              </IconButton>
            </Tooltip>
          </div>
        </div>
      </div>

      {!isRunning && sourceFormat?.id === 'pdf' && item.targetFormat === 'docx' ? (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-eb-caption text-eb-text-2">
          <SegmentedControl
            aria-label={lang !== 'en-US' ? 'Word 转换模式' : 'Word conversion mode'}
            layoutId={`word-${item.id}`}
            value={item.options.docx_mode === 'layout' ? 'layout' : 'smart'}
            onValueChange={(mode) => setOptions(item.id, { docx_mode: mode })}
            options={[
              { value: 'smart', label: lang !== 'en-US' ? '智能编辑' : 'Smart edit' },
              { value: 'layout', label: lang !== 'en-US' ? '原样保版' : 'Keep layout' },
            ]}
          />
          <span>{item.options.docx_mode === 'layout'
            ? (lang !== 'en-US' ? '每页嵌入高清图片，文字不可直接编辑' : 'Page images, no editable text')
            : (lang !== 'en-US' ? '正文可编辑，扫描和复杂页面保留为图片' : 'Editable text, scans and complex pages as images')}</span>
        </div>
      ) : null}

      {!isRunning && ['png', 'jpg', 'tiff'].includes(sourceFormat?.id ?? '')
        && ['dxf', 'svg'].includes(item.targetFormat ?? '') ? (
        <div className="mt-2 flex flex-wrap items-center gap-3 text-eb-caption text-eb-text-2">
          <SegmentedControl
            aria-label={lang !== 'en-US' ? '提取前景' : 'Foreground'}
            layoutId={`trace-${item.id}`}
            value={item.options.trace_invert ? 'light' : 'dark'}
            onValueChange={(value) => setOptions(item.id, { trace_invert: value === 'light' })}
            options={[
              { value: 'dark', label: lang !== 'en-US' ? '深色轮廓' : 'Dark shapes' },
              { value: 'light', label: lang !== 'en-US' ? '浅色轮廓' : 'Light shapes' },
            ]}
          />
          <SegmentedControl
            aria-label={lang !== 'en-US' ? '轮廓模式' : 'Contour mode'}
            layoutId={`geometry-${item.id}`}
            value={centerline ? 'centerline' : item.options.trace_mode === 'pixel' ? 'pixel' : 'smooth'}
            onValueChange={(value) => setOptions(item.id, {
              trace_mode: value, ...(value === 'centerline' ? { trace_kerf_mm: '' } : {}),
            })}
            options={[
              { value: 'smooth', label: lang !== 'en-US' ? '平滑圆弧' : 'Smooth arcs' },
              { value: 'centerline', label: lang !== 'en-US' ? '中心线' : 'Centerline' },
              { value: 'pixel', label: lang !== 'en-US' ? '像素原边' : 'Pixel edges' },
            ]}
          />
          <label className="flex items-center gap-2">
            {lang !== 'en-US' ? '轮廓宽度 (mm)' : 'Outline width (mm)'}
            <input
              type="number" min="0.001" max="1000000" step="any" placeholder="DPI"
              className="h-8 w-24 px-2 rounded-eb-sm border border-eb-line-2 bg-eb-bg-2 text-eb-ui text-eb-text-1 placeholder:text-eb-text-3"
              value={String(item.options.trace_width_mm ?? '')}
              onChange={(e) => setOptions(item.id, { trace_width_mm: e.target.value })}
            />
          </label>
          <label className="flex items-center gap-2">
            {lang !== 'en-US' ? '黑白阈值' : 'Threshold'}
            <input
              type="number" min="1" max="254"
              className="h-8 w-20 px-2 rounded-eb-sm border border-eb-line-2 bg-eb-bg-2 text-eb-ui text-eb-text-1"
              value={String(item.options.trace_threshold ?? 128)}
              onChange={(e) => setOptions(item.id, { trace_threshold: e.target.value })}
            />
          </label>
          <label className="flex items-center gap-2">
            {lang !== 'en-US' ? '切缝宽度 (mm)' : 'Kerf width (mm)'}
            <input
              type="number" min="0" max="1000000" step="any" placeholder="0" disabled={centerline}
              className="h-8 w-20 px-2 rounded-eb-sm border border-eb-line-2 bg-eb-bg-2 text-eb-ui text-eb-text-1 placeholder:text-eb-text-3 disabled:opacity-50"
              value={centerline ? '' : String(item.options.trace_kerf_mm ?? '')}
              onChange={(e) => setOptions(item.id, { trace_kerf_mm: e.target.value })}
            />
          </label>
          <span className="w-full">{lang !== 'en-US'
            ? '宽度不含留白，留空按原图 DPI，缺失按 96 DPI。'
            : 'Width excludes margins. Leave blank for image DPI (default 96). '}
            {centerline
              ? (lang !== 'en-US' ? '沿笔画中间走单线，可能有开放路径，不补偿切缝。'
                : 'Traces stroke centers. Paths may be open. Kerf is off.')
              : (lang !== 'en-US' ? '细线选中心线。填完整切缝宽度，外扩、内缩各一半。请勿重复补偿。'
                : 'Use Centerline for strokes. Enter full kerf for half-width offsets. Do not compensate twice.')}
          </span>
        </div>
      ) : null}

      {!isRunning && ['pdf', 'docx', 'txt', 'dxf', 'svg'].includes(sourceFormat?.id ?? '')
        && ['png', 'jpg', 'tiff'].includes(item.targetFormat ?? '') ? (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-eb-caption text-eb-text-2">
          <SegmentedControl
            aria-label={lang !== 'en-US' ? '图片分辨率' : 'Image resolution'}
            layoutId={`dpi-${item.id}`}
            value={String(item.options.dpi ?? 300)}
            onValueChange={(value) => setOptions(item.id, { dpi: Number(value) })}
            options={['150', '300', '600'].map((value) => ({ value, label: `${value} DPI` }))}
          />
          <span>{['dxf', 'svg'].includes(sourceFormat?.id ?? '')
            ? (lang !== 'en-US' ? '预览图按画布缩放，不用于定尺寸' : 'Scaled preview, not to physical size')
            : (lang !== 'en-US' ? '每页一张图片' : 'One image per page')}</span>
        </div>
      ) : null}

      {isSucceeded && outputPath ? (
        <Tooltip content={outputPath} side="top">
          <div className="mt-2 flex min-w-0 items-center gap-2 text-eb-caption">
            <CheckCircle2 className="text-eb-success shrink-0" size={16} strokeWidth={1.5} aria-hidden="true" />
            <span className="shrink-0 text-eb-text-2">{statusMeta.label}</span>
            <span tabIndex={0} className="truncate font-mono select-text">
              {outputPath.split(/[\\/]/).pop()}
            </span>
          </div>
        </Tooltip>
      ) : null}

      {/* Progress & Stage Footer */}
      {showProgressBar ? (
        <div className={cn('flex items-center gap-3', compact ? 'mt-2' : 'mt-2.5')}>
          <div className="flex-1 min-w-0">
            <Progress
              value={progressPct}
              indeterminate={isInspecting || status === 'queued'}
              label={`${item.fileName} ${progressPct}%`}
            />
          </div>
          <div className="flex items-center gap-2 shrink-0 text-eb-caption">
            <span
              className={cn(
                'inline-flex items-center gap-1.5 font-medium',
                statusMeta.colorClass,
              )}
            >
              <StatusDot status={statusMeta.dot} />
              <span className="max-w-44 truncate">{stageMessage || statusMeta.label}</span>
            </span>
            {!isInspecting ? (
              <span className="font-mono eb-tabular text-eb-text-2 w-9 text-right">
                {progressPct}%
              </span>
            ) : null}
          </div>
        </div>
      ) : null}
    </motion.article>
  );
}
