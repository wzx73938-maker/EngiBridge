import { AlertTriangle, FolderOpen, X } from 'lucide-react';
import type { BatchItemError, JobOut } from '@/api/types';
import { Button, GlassPanel, Progress, ScrollArea, StatusDot, Tooltip } from '@/components/ui';
import { cn } from '@/lib/cn';
import { middleEllipsis } from '@/lib/format';

export type BatchQueuePanelProps = {
  targetFormat: string;
  jobs: readonly JobOut[];
  errors: readonly BatchItemError[];
  onCancelJob: (jobId: string) => void;
  onCancelAll: () => void;
  onRevealPath: (path: string) => void;
  onBackToTargets: () => void;
  onReset: () => void;
};

function baseName(rawPath: string): string {
  return rawPath.split(/[/\\]/).pop() ?? rawPath;
}

export function BatchQueuePanel({
  targetFormat,
  jobs,
  errors,
  onCancelJob,
  onCancelAll,
  onRevealPath,
  onBackToTargets,
  onReset,
}: BatchQueuePanelProps) {
  const totalCount = jobs.length + errors.length;
  const succeededJobs = jobs.filter((j) => j.state === 'succeeded');
  const failedJobs = jobs.filter((j) => j.state === 'failed');
  const cancelledJobs = jobs.filter((j) => j.state === 'cancelled');
  const activeJobs = jobs.filter((j) => j.state === 'queued' || j.state === 'running');
  const failedTotal = failedJobs.length + errors.length;
  const isRunning = activeJobs.length > 0;

  const progressSum =
    jobs.reduce((acc, j) => {
      if (j.state === 'succeeded' || j.state === 'failed' || j.state === 'cancelled') {
        return acc + 1;
      }
      return acc + Math.max(0, Math.min(1, j.progress));
    }, 0) + errors.length;
  const overallPct = totalCount > 0 ? Math.round((progressSum / totalCount) * 100) : 0;
  const firstOutput = succeededJobs[0]?.primary_output ?? null;

  return (
    <GlassPanel
      aria-label="批量转换队列"
      className="flex-1 min-w-0 min-h-0 p-6 flex flex-col justify-between gap-4"
    >
      <div className="flex flex-col gap-3 shrink-0">
        <div className="flex items-start justify-between gap-4">
          <div className="flex flex-col gap-1 min-w-0">
            <h2 className="text-eb-panel font-semibold text-eb-text-1">
              {isRunning
                ? `批量转换为 ${targetFormat.toUpperCase()}`
                : `批量转换结束 · ${targetFormat.toUpperCase()}`}
            </h2>
            <p className="font-mono eb-tabular text-eb-caption text-eb-text-2">
              共 {totalCount} 项 · 成功 {succeededJobs.length}
              {activeJobs.length > 0 ? ` · 进行中 ${activeJobs.length}` : ''}
              {failedTotal > 0 ? ` · 失败 ${failedTotal}` : ''}
              {cancelledJobs.length > 0 ? ` · 已取消 ${cancelledJobs.length}` : ''}
            </p>
          </div>
          <span
            className={cn(
              'font-mono eb-tabular text-eb-hero font-semibold shrink-0',
              isRunning ? 'text-eb-accent' : failedTotal > 0 && succeededJobs.length === 0 ? 'text-eb-danger' : 'text-eb-success',
            )}
          >
            {overallPct}%
          </span>
        </div>

        <Progress value={overallPct} label="批量转换总进度" />
      </div>

      <ScrollArea className="flex-1 min-h-0 -mr-2 pr-2">
        <div className="flex flex-col gap-2.5 pb-1">
          {jobs.map((job) => {
            const fileName = baseName(job.source_path);
            const pct = Math.max(0, Math.min(100, Math.round(job.progress * 100)));
            const isActive = job.state === 'queued' || job.state === 'running';
            const isDone = job.state === 'succeeded';
            const isFailed = job.state === 'failed';
            const isCancelled = job.state === 'cancelled';

            return (
              <div
                key={job.id}
                data-testid={`batch-job-row-${job.id}`}
                style={
                  isFailed
                    ? {
                        borderColor: 'color-mix(in srgb, var(--eb-danger) 35%, transparent)',
                      }
                    : undefined
                }
                className="p-3 rounded-eb-md bg-eb-bg-2 border border-eb-line-1 flex flex-col gap-2"
              >
                <div className="flex items-center justify-between gap-3 min-w-0">
                  <div className="flex items-center gap-2 min-w-0">
                    {isFailed ? (
                      <span
                        aria-hidden="true"
                        className="inline-block h-2 w-2 rounded-eb-full shrink-0 bg-eb-danger"
                      />
                    ) : (
                      <StatusDot
                        status={isDone ? 'available' : isActive ? 'scanning' : 'unavailable'}
                      />
                    )}
                    <Tooltip content={job.source_path} side="top" align="start">
                      <span className="font-mono text-eb-ui font-medium text-eb-text-1 truncate cursor-default">
                        {middleEllipsis(fileName, 36)}
                      </span>
                    </Tooltip>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    {isActive ? (
                      <>
                        <span className="font-mono eb-tabular text-eb-caption font-medium text-eb-accent">
                          {pct}%
                        </span>
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={`取消 ${fileName}`}
                          onClick={() => onCancelJob(job.id)}
                        >
                          <X size={14} strokeWidth={1.5} aria-hidden="true" />
                          <span>取消</span>
                        </Button>
                      </>
                    ) : null}

                    {isDone && job.primary_output ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          if (job.primary_output) {
                            onRevealPath(job.primary_output);
                          }
                        }}
                      >
                        <FolderOpen size={14} strokeWidth={1.5} aria-hidden="true" />
                        <span>打开位置</span>
                      </Button>
                    ) : null}

                    {isFailed ? (
                      <span className="text-eb-caption font-medium text-eb-danger">失败</span>
                    ) : null}

                    {isCancelled ? (
                      <span className="text-eb-caption text-eb-text-3">已取消</span>
                    ) : null}
                  </div>
                </div>

                {isActive ? (
                  <div className="flex flex-col gap-1.5">
                    <Progress value={pct} label={`${fileName} 转换进度`} />
                    <span className="text-eb-caption text-eb-text-2">{job.message}</span>
                  </div>
                ) : null}

                {isDone && job.primary_output ? (
                  <span className="font-mono text-eb-caption text-eb-text-2 select-text truncate">
                    {middleEllipsis(job.primary_output, 62)}
                  </span>
                ) : null}

                {isFailed ? (
                  <div className="flex items-start gap-2 text-eb-caption text-eb-text-2">
                    <AlertTriangle
                      size={14}
                      strokeWidth={1.5}
                      className="text-eb-danger shrink-0 mt-0.5"
                      aria-hidden="true"
                    />
                    <div className="flex flex-col gap-0.5 min-w-0">
                      <span className="text-eb-danger font-medium">
                        {job.error?.message ?? job.message}
                      </span>
                      {job.error?.hint ? <span>{job.error.hint}</span> : null}
                    </div>
                  </div>
                ) : null}
              </div>
            );
          })}

          {errors.map((item, idx) => {
            const fileName = baseName(item.source_path);
            return (
              <div
                key={`${item.source_path}-${idx}`}
                data-testid={`batch-error-row-${idx}`}
                style={{
                  borderColor: 'color-mix(in srgb, var(--eb-danger) 35%, transparent)',
                }}
                className="p-3 rounded-eb-md bg-eb-bg-2 border flex flex-col gap-1.5"
              >
                <div className="flex items-center justify-between gap-3 min-w-0">
                  <div className="flex items-center gap-2 min-w-0">
                    <span
                      aria-hidden="true"
                      className="inline-block h-2 w-2 rounded-eb-full shrink-0 bg-eb-danger"
                    />
                    <Tooltip content={item.source_path} side="top" align="start">
                      <span className="font-mono text-eb-ui font-medium text-eb-text-1 truncate cursor-default">
                        {middleEllipsis(fileName, 36)}
                      </span>
                    </Tooltip>
                  </div>
                  <span className="text-eb-caption font-medium text-eb-danger shrink-0">
                    预检跳过
                  </span>
                </div>
                <div className="flex items-start gap-2 text-eb-caption text-eb-text-2">
                  <AlertTriangle
                    size={14}
                    strokeWidth={1.5}
                    className="text-eb-danger shrink-0 mt-0.5"
                    aria-hidden="true"
                  />
                  <div className="flex flex-col gap-0.5 min-w-0">
                    <span className="text-eb-danger font-medium">{item.error.message}</span>
                    {item.error.hint ? <span>{item.error.hint}</span> : null}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </ScrollArea>

      <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-eb-line-1 shrink-0">
        <div className="flex items-center gap-2">
          <Button variant="secondary" size="md" disabled={isRunning} onClick={onBackToTargets}>
            转为其他格式
          </Button>
          <Button variant="ghost" size="md" disabled={isRunning} onClick={onReset}>
            再转一批
          </Button>
        </div>

        {isRunning ? (
          <Button variant="secondary" size="md" onClick={onCancelAll}>
            取消全部
          </Button>
        ) : firstOutput ? (
          <Button variant="primary" size="lg" onClick={() => onRevealPath(firstOutput)}>
            <FolderOpen size={16} strokeWidth={1.5} aria-hidden="true" />
            <span>打开首个输出位置</span>
          </Button>
        ) : null}
      </div>
    </GlassPanel>
  );
}
