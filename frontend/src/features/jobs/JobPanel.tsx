import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Copy,
  FolderOpen,
  RotateCcw,
} from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import { useState } from 'react';
import { toast } from 'sonner';
import type { ErrorOut, JobLogPayload, JobOut } from '@/api/types';
import { Button, GlassPanel, Progress, Tooltip } from '@/components/ui';
import { RouteBar } from '@/features/route/RouteBar';
import { middleEllipsis } from '@/lib/format';
import { LogConsole } from './LogConsole';

export type JobPanelProps = {
  stage: 'converting' | 'done' | 'error';
  job: JobOut | null;
  logs: readonly JobLogPayload[];
  error: ErrorOut | null;
  onCancel: () => void;
  onReveal: () => void;
  onBackToTargets: () => void;
  onReset: () => void;
  onRetry: () => void;
};

export function JobPanel({
  stage,
  job,
  logs,
  error,
  onCancel,
  onReveal,
  onBackToTargets,
  onReset,
  onRetry,
}: JobPanelProps) {
  const reduced = useReducedMotion();
  const [detailsOpen, setDetailsOpen] = useState(false);

  if (stage === 'converting' && job) {
    const pct = Math.max(0, Math.min(100, Math.round(job.progress * 100)));
    const stepCount = Math.max(1, job.route.display_path.length - 1);
    const activeStepIndex = Math.min(stepCount - 1, Math.floor(job.progress * stepCount));

    return (
      <GlassPanel className="flex-1 min-w-0 min-h-0 p-6 flex flex-col justify-between gap-6">
        <div className="flex flex-col gap-5">
          <div className="flex items-center justify-between gap-4">
            <div className="flex flex-col gap-1">
              <h2 className="text-eb-panel font-semibold text-eb-text-1">
                正在转换为 {job.target_format.toUpperCase()}
              </h2>
              <p className="text-eb-ui text-eb-text-2">{job.message}</p>
            </div>
            <span className="font-mono eb-tabular text-eb-hero font-semibold text-eb-accent">
              {pct}%
            </span>
          </div>

          <Progress value={pct} label="转换进度" />

          <RouteBar route={job.route} activeStepIndex={activeStepIndex} />

          <LogConsole key="converting-log" logs={logs} defaultExpanded />
        </div>

        <div className="flex items-center justify-end gap-3 pt-4 border-t border-eb-line-1">
          <Button variant="secondary" size="md" onClick={onCancel}>
            取消转换
          </Button>
        </div>
      </GlassPanel>
    );
  }

  if (stage === 'done' && job) {
    const outPath = job.primary_output ?? '';
    const outName = outPath.split(/[/\\]/).pop() ?? outPath;

    const handleCopyPath = async () => {
      try {
        await navigator.clipboard.writeText(outPath);
        toast.success('已复制输出文件路径');
      } catch {
        toast.error('无法访问剪贴板');
      }
    };

    return (
      <GlassPanel className="flex-1 min-w-0 min-h-0 p-6 flex flex-col justify-between gap-6">
        <div className="flex flex-col gap-5">
          <div className="flex items-start gap-4">
            <div
              style={{
                backgroundColor: 'color-mix(in srgb, var(--eb-success) 12%, transparent)',
                borderColor: 'color-mix(in srgb, var(--eb-success) 35%, transparent)',
              }}
              className="h-12 w-12 rounded-eb-md border flex items-center justify-center shrink-0"
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <motion.path
                  d="M5 12.5L9.5 17L19 7.5"
                  stroke="var(--eb-success)"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  initial={reduced ? { pathLength: 1 } : { pathLength: 0 }}
                  animate={{ pathLength: 1 }}
                  transition={reduced ? { duration: 0.1 } : { duration: 0.24, ease: [0.16, 1, 0.3, 1] }}
                />
              </svg>
            </div>

            <div className="min-w-0 flex-1">
              <h2 className="text-eb-panel font-semibold text-eb-text-1">转换完成，已保存至桌面</h2>
              <p className="mt-1 font-mono text-eb-body text-eb-text-1 select-text truncate">
                {outName}
              </p>
              <div className="mt-1 flex items-center gap-2">
                <Tooltip content={outPath} side="top" align="start">
                  <span className="font-mono text-eb-caption text-eb-text-2 select-text truncate">
                    {middleEllipsis(outPath, 54)}
                  </span>
                </Tooltip>
                <Button size="sm" variant="ghost" onClick={() => void handleCopyPath()}>
                  <Copy size={12} strokeWidth={1.5} aria-hidden="true" />
                  <span>复制路径</span>
                </Button>
              </div>
            </div>
          </div>

          {job.route.loss_notes.length > 0 ? (
            <div
              style={{
                backgroundColor: 'color-mix(in srgb, var(--eb-warning) 10%, transparent)',
                borderColor: 'color-mix(in srgb, var(--eb-warning) 30%, transparent)',
              }}
              className="px-4 py-3 rounded-eb-md border flex items-start gap-2.5 text-eb-caption text-eb-text-1"
            >
              <AlertTriangle
                size={16}
                strokeWidth={1.5}
                className="text-eb-warning shrink-0 mt-0.5"
                aria-hidden="true"
              />
              <div className="flex flex-col gap-0.5">
                <span className="font-medium">保真度说明</span>
                <span className="text-eb-text-2">{job.route.loss_notes.join('；')}</span>
              </div>
            </div>
          ) : null}

          <RouteBar route={job.route} hideLossNotes />

          <LogConsole key="done-log" logs={logs} defaultExpanded={false} />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-eb-line-1">
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="md" onClick={onBackToTargets}>
              转为其他格式
            </Button>
            <Button variant="ghost" size="md" onClick={onReset}>
              再转一个
            </Button>
          </div>

          <Button variant="primary" size="lg" onClick={onReveal}>
            <FolderOpen size={16} strokeWidth={1.5} aria-hidden="true" />
            <span>打开所在位置</span>
          </Button>
        </div>
      </GlassPanel>
    );
  }

  const err: ErrorOut = error ?? {
    code: 'INTERNAL',
    message: '转换过程发生未知错误。',
    hint: '请重试或检查源文件完整性。',
    details: '',
  };

  const handleCopyError = async () => {
    const text = `[${err.code}] ${err.message}\n${err.hint}\n${err.details}`.trim();
    try {
      await navigator.clipboard.writeText(text);
      toast.success('已复制错误信息');
    } catch {
      toast.error('无法访问剪贴板');
    }
  };

  return (
    <GlassPanel className="flex-1 min-w-0 min-h-0 p-6 flex flex-col justify-between gap-6">
      <div className="flex flex-col gap-4">
        <div className="flex items-start gap-4">
          <div
            style={{
              backgroundColor: 'color-mix(in srgb, var(--eb-danger) 12%, transparent)',
              borderColor: 'color-mix(in srgb, var(--eb-danger) 35%, transparent)',
            }}
            className="h-12 w-12 rounded-eb-md border flex items-center justify-center shrink-0"
          >
            <AlertTriangle size={22} strokeWidth={1.5} className="text-eb-danger" aria-hidden="true" />
          </div>
          <div className="min-w-0 flex-1">
            <h2 className="text-eb-panel font-semibold text-eb-text-1">{err.message}</h2>
            <p className="mt-1.5 text-eb-ui text-eb-text-2">{err.hint}</p>
            <span className="mt-2 inline-block font-mono text-eb-caption text-eb-text-3">
              错误代码：{err.code}
            </span>
          </div>
        </div>

        {err.details ? (
          <div className="rounded-eb-md border border-eb-line-1 bg-eb-bg-0 overflow-hidden">
            <button
              type="button"
              onClick={() => setDetailsOpen((v) => !v)}
              className="w-full h-9 px-3 flex items-center gap-1.5 text-eb-caption font-medium text-eb-text-2 hover:text-eb-text-1 bg-eb-bg-1 cursor-pointer select-none"
            >
              {detailsOpen ? (
                <ChevronDown size={14} strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <ChevronRight size={14} strokeWidth={1.5} aria-hidden="true" />
              )}
              <span>{detailsOpen ? '收起技术详情' : '展开技术详情'}</span>
            </button>
            {detailsOpen ? (
              <pre className="p-3 m-0 font-mono text-eb-caption text-eb-text-2 whitespace-pre-wrap break-all select-text">
                {err.details}
              </pre>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-eb-line-1">
        <Button variant="ghost" size="md" onClick={() => void handleCopyError()}>
          <Copy size={14} strokeWidth={1.5} aria-hidden="true" />
          <span>复制错误信息</span>
        </Button>

        <div className="flex items-center gap-2">
          <Button variant="secondary" size="md" onClick={onReset}>
            返回拖放区
          </Button>
          <Button variant="primary" size="md" onClick={onRetry}>
            <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>重试</span>
          </Button>
        </div>
      </div>
    </GlassPanel>
  );
}
