import * as Dialog from '@radix-ui/react-dialog';
import {
  AlertTriangle,
  ArrowRight,
  Clock,
  FolderOpen,
  History,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import type { Category, HistoryRecord } from '@/api/types';
import {
  Button,
  IconButton,
  ScrollArea,
  SegmentedControl,
  Skeleton,
  StatusDot,
  Tooltip,
  type SegmentOption,
} from '@/components/ui';
import {
  CATEGORY_COLOR_VAR,
  categoryLabel,
  formatDurationMs,
  formatTimestamp,
  isKnownCategory,
  tText,
} from '@/features/workspace/locale';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { formatBytes, middleEllipsis } from '@/lib/format';
import { reducedMotionTransition, staggerDelay } from '@/lib/motion';
import { useAppStore } from '@/store/appStore';

type CategoryFilter = 'all' | Category;
type StateFilter = 'all' | 'succeeded' | 'failed' | 'cancelled';

export function HistoryPage() {
  const { lang, t } = useI18n();
  const reduced = useReducedMotion();

  const history = useAppStore((s) => s.history);
  const historyTotal = useAppStore((s) => s.historyTotal);
  const historyLoading = useAppStore((s) => s.historyLoading);
  const historyEnabled = useAppStore((s) => s.settings.history_enabled);
  const compactMode = useAppStore((s) => s.settings.compact_mode);
  const loadHistory = useAppStore((s) => s.loadHistory);
  const deleteHistoryItem = useAppStore((s) => s.deleteHistoryItem);
  const clearAllHistory = useAppStore((s) => s.clearAllHistory);
  const cleanupMissingHistory = useAppStore((s) => s.cleanupMissingHistory);
  const reveal = useAppStore((s) => s.reveal);
  const addFilesToWorkspace = useAppStore((s) => s.addFilesToWorkspace);
  const setWorkspaceItemTarget = useAppStore((s) => s.setWorkspaceItemTarget);
  const setWorkspaceItemOptions = useAppStore((s) => s.setWorkspaceItemOptions);
  const setActivePage = useAppStore((s) => s.setActivePage);

  const [query, setQuery] = useState('');
  const [category, setCategory] = useState<CategoryFilter>('all');
  const [stateFilter, setStateFilter] = useState<StateFilter>('all');
  const [clearDialogOpen, setClearDialogOpen] = useState(false);
  const [busyAction, setBusyAction] = useState<'cleanup' | 'clear' | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadHistory({
        q: query.trim() || undefined,
        category: category === 'all' ? undefined : category,
        state: stateFilter === 'all' ? undefined : stateFilter,
      });
    }, 120);
    return () => window.clearTimeout(timer);
  }, [category, loadHistory, query, stateFilter]);

  const categoryOptions: SegmentOption<CategoryFilter>[] = [
    { value: 'all', label: categoryLabel('all', t, lang) },
    { value: 'cad', label: categoryLabel('cad', t, lang) },
    { value: 'mesh', label: categoryLabel('mesh', t, lang) },
    { value: 'cae', label: categoryLabel('cae', t, lang) },
    { value: 'drawing', label: categoryLabel('drawing', t, lang) },
    { value: 'data', label: categoryLabel('data', t, lang) },
  ];

  const stateOptions: SegmentOption<StateFilter>[] = [
    { value: 'all', label: tText(t, lang, 'history.stateAll', '全部', 'All') },
    { value: 'succeeded', label: tText(t, lang, 'history.stateSucceeded', '成功', 'Succeeded') },
    { value: 'failed', label: tText(t, lang, 'history.stateFailed', '失败', 'Failed') },
    { value: 'cancelled', label: tText(t, lang, 'history.stateCancelled', '已取消', 'Cancelled') },
  ];

  const hasActiveFilters = query.trim().length > 0 || category !== 'all' || stateFilter !== 'all';

  const handleCleanupMissing = async () => {
    setBusyAction('cleanup');
    try {
      const removed = await cleanupMissingHistory();
      toast.success(
        tText(
          t,
          lang,
          'history.cleanedMissing',
          `已清理 ${removed} 条失效输出记录`,
          `Cleaned up ${removed} missing-file record(s)`,
        ),
      );
    } finally {
      setBusyAction(null);
    }
  };

  const handleClearAll = async () => {
    setBusyAction('clear');
    try {
      const removed = await clearAllHistory();
      setClearDialogOpen(false);
      toast.success(
        tText(
          t,
          lang,
          'history.clearedAll',
          `已清空 ${removed} 条转换记录`,
          `Cleared ${removed} conversion record(s)`,
        ),
      );
    } finally {
      setBusyAction(null);
    }
  };

  const handleReveal = async (record: HistoryRecord) => {
    if (!record.primary_output || !record.output_exists) {
      return;
    }
    await reveal(record.primary_output);
    toast.success(
      tText(t, lang, 'common.revealed', '已定位到输出文件', 'Revealed output file'),
      { description: record.primary_output },
    );
  };

  const handleReconvert = async (record: HistoryRecord) => {
    setActivePage('workspace');
    await addFilesToWorkspace([record.source_path]);
    const items = useAppStore.getState().workspaceItems;
    const matched = [...items].reverse().find((item) => item.sourcePath === record.source_path);
    if (matched) {
      setWorkspaceItemTarget(matched.id, record.target_format);
      if (record.options && Object.keys(record.options).length > 0) {
        setWorkspaceItemOptions(matched.id, record.options);
      }
    }
    toast.info(
      tText(
        t,
        lang,
        'history.reconvertAdded',
        '已按原参数加入工作台队列',
        'Added to workspace queue with original options',
      ),
      { description: `${record.source_name} → ${record.target_format.toUpperCase()}` },
    );
  };

  const handleDelete = async (id: string) => {
    await deleteHistoryItem(id);
    toast.success(tText(t, lang, 'history.deleted', '已删除该条记录', 'Record deleted'));
  };

  const stateBadgeMeta = (state: HistoryRecord['state']) => {
    switch (state) {
      case 'succeeded':
        return {
          dot: 'available' as const,
          label: tText(t, lang, 'history.stateSucceeded', '成功', 'Succeeded'),
          textClass: 'text-eb-success',
        };
      case 'failed':
        return {
          dot: 'unavailable' as const,
          label: tText(t, lang, 'history.stateFailed', '失败', 'Failed'),
          textClass: 'text-eb-danger',
        };
      case 'cancelled':
        return {
          dot: 'unavailable' as const,
          label: tText(t, lang, 'history.stateCancelled', '已取消', 'Cancelled'),
          textClass: 'text-eb-text-3',
        };
    }
  };

  return (
    <section
      aria-label={tText(t, lang, 'nav.history', '转换记录', 'History')}
      className="flex-1 min-h-0 flex flex-col gap-4 overflow-hidden"
    >
      {/* Header & Global Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 shrink-0">
        <div className="flex items-baseline gap-2.5">
          <h1 className="text-eb-panel font-semibold tracking-tight text-eb-text-1">
            {tText(t, lang, 'history.title', '转换记录', 'Conversion History')}
          </h1>
          <span className="font-mono eb-tabular text-eb-caption text-eb-text-3">
            {tText(
              t,
              lang,
              'history.totalCount',
              `共 ${historyTotal} 条记录`,
              `${historyTotal} records`,
              { total: historyTotal },
            )}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            loading={busyAction === 'cleanup'}
            disabled={historyTotal === 0 || busyAction !== null}
            onClick={() => void handleCleanupMissing()}
          >
            <Sparkles size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>{tText(t, lang, 'history.cleanupMissing', '清理失效记录', 'Clean Missing')}</span>
          </Button>
          <Button
            variant="danger"
            size="sm"
            disabled={historyTotal === 0 || busyAction !== null}
            onClick={() => setClearDialogOpen(true)}
          >
            <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>{tText(t, lang, 'history.clearAll', '清空全部', 'Clear All')}</span>
          </Button>
        </div>
      </div>

      {/* Disabled Notice */}
      {!historyEnabled ? (
        <div
          style={{
            borderColor: 'color-mix(in srgb, var(--eb-warning) 35%, transparent)',
            backgroundColor: 'color-mix(in srgb, var(--eb-warning) 8%, transparent)',
          }}
          className="px-3.5 py-2 rounded-eb-md border flex items-center justify-between gap-3 shrink-0"
        >
          <span className="text-eb-caption text-eb-warning">
            {tText(t, lang, 'history.disabledNotice', '转换记录功能已在设置中关闭', 'Conversion history is disabled in Settings')}
          </span>
          <Button variant="ghost" size="sm" onClick={() => setActivePage('settings')}>
            {tText(t, lang, 'nav.settings', '设置', 'Settings')}
          </Button>
        </div>
      ) : null}

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center gap-3 p-3 rounded-eb-lg border border-eb-line-1 bg-eb-bg-1 shrink-0">
        <div className="relative flex-1 min-w-52">
          <Search
            size={15}
            strokeWidth={1.5}
            aria-hidden="true"
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-eb-text-3"
          />
          <input
            ref={searchInputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label={tText(t, lang, 'history.searchLabel', '搜索文件名或目标格式', 'Search filename or target format')}
            placeholder={tText(
              t,
              lang,
              'history.searchPlaceholder',
              '搜索文件名或目标格式（如 step / stl / xlsx）…',
              'Search filename or target format (e.g. step / stl / xlsx)…',
            )}
            className="w-full h-9 pl-9 pr-8 rounded-eb-sm border border-eb-line-2 bg-eb-bg-2 text-eb-ui text-eb-text-1 placeholder:text-eb-text-3"
          />
          {query ? (
            <button
              type="button"
              aria-label={tText(t, lang, 'common.clearSearch', '清除搜索', 'Clear search')}
              onClick={() => {
                setQuery('');
                searchInputRef.current?.focus();
              }}
              className="absolute right-2 top-1/2 -translate-y-1/2 h-6 w-6 rounded-eb-xs flex items-center justify-center text-eb-text-3 hover:text-eb-text-1 hover:bg-eb-bg-3 cursor-pointer"
            >
              <X size={14} strokeWidth={1.5} aria-hidden="true" />
            </button>
          ) : null}
        </div>

        <SegmentedControl
          aria-label={tText(t, lang, 'history.filterCategory', '按文件类型筛选', 'Filter by category')}
          layoutId="eb-history-category"
          value={category}
          onValueChange={setCategory}
          options={categoryOptions}
        />

        <SegmentedControl
          aria-label={tText(t, lang, 'history.filterState', '按状态筛选', 'Filter by status')}
          layoutId="eb-history-state"
          value={stateFilter}
          onValueChange={setStateFilter}
          options={stateOptions}
        />
      </div>

      {/* Records List */}
      <ScrollArea className="flex-1 min-h-0 -mr-2 pr-2">
        {historyLoading && history.length === 0 ? (
          <div className="flex flex-col gap-2">
            {Array.from({ length: 5 }, (_, idx) => (
              <Skeleton key={idx} className="h-20 w-full rounded-eb-md" />
            ))}
          </div>
        ) : history.length === 0 ? (
          <div className="h-72 rounded-eb-lg border border-eb-line-1 bg-eb-bg-1 flex flex-col items-center justify-center text-center px-6 gap-3">
            <div className="h-12 w-12 rounded-eb-lg border border-eb-line-2 bg-eb-bg-2 flex items-center justify-center text-eb-text-3">
              <History size={22} strokeWidth={1.5} aria-hidden="true" />
            </div>
            <div className="space-y-1">
              <p className="text-eb-body font-medium text-eb-text-1">
                {hasActiveFilters
                  ? tText(t, lang, 'history.noMatches', '未找到匹配的转换记录', 'No matching conversion records')
                  : tText(t, lang, 'history.empty', '暂无转换记录', 'No conversion history yet')}
              </p>
              <p className="text-eb-caption text-eb-text-3">
                {hasActiveFilters
                  ? tText(t, lang, 'history.noMatchesHint', '尝试调整搜索关键词或切换筛选条件', 'Try adjusting your search query or filters')
                  : tText(t, lang, 'history.emptyHint', '完成文件转换后，任务参数、耗时与输出路径将自动记录在此', 'Completed jobs, durations, and output paths will be recorded here automatically')}
              </p>
            </div>
            {hasActiveFilters ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setQuery('');
                  setCategory('all');
                  setStateFilter('all');
                }}
              >
                {tText(t, lang, 'history.resetFilters', '重置筛选', 'Reset Filters')}
              </Button>
            ) : (
              <Button variant="secondary" size="sm" onClick={() => setActivePage('workspace')}>
                {tText(t, lang, 'history.goWorkspace', '前往转换工作台', 'Go to Workspace')}
              </Button>
            )}
          </div>
        ) : (
          <div className="flex flex-col gap-2 pb-2">
            {history.map((record, index) => {
              const catColor = isKnownCategory(record.source_category)
                ? CATEGORY_COLOR_VAR[record.source_category]
                : 'var(--eb-text-3)';
              const statusMeta = stateBadgeMeta(record.state);
              const isMissingOutput = record.state === 'succeeded' && !record.output_exists;
              const canReveal = Boolean(record.primary_output && record.output_exists);

              return (
                <motion.article
                  key={record.id}
                  data-testid={`history-row-${record.id}`}
                  initial={reduced ? { opacity: 0 } : { opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={
                    reduced
                      ? reducedMotionTransition
                      : { duration: 0.18, delay: staggerDelay(index), ease: [0.16, 1, 0.3, 1] }
                  }
                  className={cn(
                    'rounded-eb-md border border-eb-line-1 bg-eb-bg-1 hover:border-eb-line-2 transition-colors duration-120',
                    compactMode ? 'px-3.5 py-2.5' : 'px-4 py-3',
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    {/* Left: Source file + format conversion route */}
                    <div className="min-w-0 flex-1 flex flex-col gap-1.5">
                      <div className="flex flex-wrap items-center gap-2 min-w-0">
                        <span
                          aria-hidden="true"
                          style={{ backgroundColor: catColor }}
                          className="h-2 w-2 rounded-eb-full shrink-0"
                        />
                        <Tooltip content={record.source_path} side="top">
                          <span className="text-eb-ui font-medium text-eb-text-1 truncate max-w-xs sm:max-w-sm">
                            {middleEllipsis(record.source_name, 40)}
                          </span>
                        </Tooltip>

                        {/* Source -> Target format pills */}
                        <div className="inline-flex items-center gap-1.5 px-2 h-6 rounded-eb-xs bg-eb-bg-2 border border-eb-line-1 shrink-0">
                          <span className="eb-ext-label text-eb-caption text-eb-text-2">
                            {record.source_format}
                          </span>
                          <ArrowRight size={12} strokeWidth={1.5} className="text-eb-text-3" aria-hidden="true" />
                          <span className="eb-ext-label text-eb-caption font-semibold text-eb-text-1">
                            {record.target_format}
                          </span>
                        </div>

                        {record.display_path.length > 2 ? (
                          <span className="font-mono text-eb-caption text-eb-text-3 hidden md:inline">
                            {record.display_path.map((h) => h.toUpperCase()).join(' → ')}
                          </span>
                        ) : null}

                        {isMissingOutput ? (
                          <span
                            style={{
                              color: 'var(--eb-warning)',
                              borderColor: 'color-mix(in srgb, var(--eb-warning) 35%, transparent)',
                              backgroundColor: 'color-mix(in srgb, var(--eb-warning) 10%, transparent)',
                            }}
                            className="inline-flex items-center gap-1 h-5 px-1.5 rounded-eb-xs border text-eb-caption font-medium"
                          >
                            <AlertTriangle size={12} strokeWidth={1.5} aria-hidden="true" />
                            <span>
                              {tText(t, lang, 'history.outputMissing', '输出文件不存在', 'Output missing')}
                            </span>
                          </span>
                        ) : null}
                      </div>

                      {/* Metadata row */}
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-eb-caption text-eb-text-3">
                        <span className={cn('inline-flex items-center gap-1.5 font-medium', statusMeta.textClass)}>
                          <StatusDot status={statusMeta.dot} />
                          <span>{statusMeta.label}</span>
                        </span>

                        <span className="inline-flex items-center gap-1 font-mono eb-tabular">
                          <Clock size={12} strokeWidth={1.5} aria-hidden="true" />
                          <span>{formatTimestamp(record.created_at)}</span>
                        </span>

                        <span className="font-mono eb-tabular">
                          {record.output_size_bytes > 0
                            ? `${formatBytes(record.source_size_bytes)} → ${formatBytes(record.output_size_bytes)}`
                            : formatBytes(record.source_size_bytes)}
                        </span>

                        <span className="font-mono eb-tabular">
                          {formatDurationMs(record.duration_ms)}
                        </span>

                        {record.state === 'failed' && record.error_message ? (
                          <span className="text-eb-danger truncate max-w-md">
                            {record.error_message}
                          </span>
                        ) : null}
                      </div>
                    </div>

                    {/* Right: Row Actions */}
                    <div className="flex items-center gap-1.5 shrink-0">
                      <Tooltip
                        content={
                          canReveal
                            ? tText(t, lang, 'history.openLocation', '打开所在位置', 'Reveal in folder')
                            : tText(t, lang, 'history.fileUnavailable', '输出文件不可用', 'Output file unavailable')
                        }
                      >
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={!canReveal}
                          onClick={() => void handleReveal(record)}
                        >
                          <FolderOpen size={14} strokeWidth={1.5} aria-hidden="true" />
                          <span>{tText(t, lang, 'history.revealBtn', '打开位置', 'Reveal')}</span>
                        </Button>
                      </Tooltip>

                      <Tooltip
                        content={tText(
                          t,
                          lang,
                          'history.reconvertTip',
                          '按相同目标格式与参数重新加入工作台',
                          'Queue again in workspace with same target & options',
                        )}
                      >
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => void handleReconvert(record)}
                        >
                          <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
                          <span>{tText(t, lang, 'history.reconvertBtn', '按原参数重转', 'Re-convert')}</span>
                        </Button>
                      </Tooltip>

                      <Tooltip content={tText(t, lang, 'history.deleteRecord', '删除记录', 'Delete record')}>
                        <IconButton
                          variant="danger"
                          size="sm"
                          aria-label={tText(t, lang, 'history.deleteRecord', '删除记录', 'Delete record')}
                          onClick={() => void handleDelete(record.id)}
                        >
                          <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                        </IconButton>
                      </Tooltip>
                    </div>
                  </div>
                </motion.article>
              );
            })}
          </div>
        )}
      </ScrollArea>

      {/* Clear All Confirmation Dialog */}
      <Dialog.Root open={clearDialogOpen} onOpenChange={setClearDialogOpen}>
        <Dialog.Portal>
          <Dialog.Overlay
            style={{ backgroundColor: 'color-mix(in srgb, var(--eb-bg-0) 68%, transparent)' }}
            className="fixed inset-0 z-50 backdrop-blur-xs"
          />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-50 -translate-x-1/2 -translate-y-1/2 w-[calc(100vw-32px)] max-w-sm rounded-eb-lg border border-eb-line-2 bg-eb-bg-1 shadow-eb-3 p-5">
            <Dialog.Title className="text-eb-title font-semibold text-eb-text-1">
              {tText(t, lang, 'history.clearConfirmTitle', '确认清空全部记录？', 'Clear all conversion history?')}
            </Dialog.Title>
            <Dialog.Description className="mt-2 text-eb-ui text-eb-text-2">
              {tText(
                t,
                lang,
                'history.clearConfirmDesc',
                '此操作仅移除历史列表记录，不会删除已生成的输出文件。',
                'This only clears the history log and will not delete any converted output files on disk.',
              )}
            </Dialog.Description>
            <div className="mt-5 flex items-center justify-end gap-2">
              <Button variant="ghost" onClick={() => setClearDialogOpen(false)}>
                {tText(t, lang, 'common.cancel', '取消', 'Cancel')}
              </Button>
              <Button
                variant="danger"
                loading={busyAction === 'clear'}
                onClick={() => void handleClearAll()}
              >
                {tText(t, lang, 'history.confirmClear', '确认清空', 'Clear All')}
              </Button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </section>
  );
}
