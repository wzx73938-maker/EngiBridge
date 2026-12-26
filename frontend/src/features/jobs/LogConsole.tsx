import { ChevronDown, ChevronRight, Copy } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import type { JobLogPayload, LogLevel } from '@/api/types';
import { Button } from '@/components/ui';
import { cn } from '@/lib/cn';

export type LogConsoleProps = {
  logs: readonly JobLogPayload[];
  defaultExpanded?: boolean;
  className?: string;
};

const LEVEL_COLOR: Record<LogLevel, string> = {
  debug: 'text-eb-text-3',
  info: 'text-eb-text-2',
  warning: 'text-eb-warning',
  error: 'text-eb-danger',
};

export function LogConsole({ logs, defaultExpanded = true, className }: LogConsoleProps) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (expanded && bottomRef.current && typeof bottomRef.current.scrollIntoView === 'function') {
      bottomRef.current.scrollIntoView({ block: 'end' });
    }
  }, [expanded, logs.length]);

  const handleCopy = async () => {
    const content = logs.map((l) => `[${l.level.toUpperCase()}] ${l.message}`).join('\n');
    try {
      await navigator.clipboard.writeText(content);
      toast.success('已复制转换日志');
    } catch {
      toast.error('无法访问剪贴板');
    }
  };

  return (
    <div
      className={cn(
        'rounded-eb-md border border-eb-line-1 bg-eb-bg-0 flex flex-col overflow-hidden',
        className,
      )}
    >
      <div className="h-9 px-3 flex items-center justify-between border-b border-eb-line-1 bg-eb-bg-1 select-none">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="inline-flex items-center gap-1.5 text-eb-caption font-medium text-eb-text-2 hover:text-eb-text-1 cursor-pointer"
        >
          {expanded ? (
            <ChevronDown size={14} strokeWidth={1.5} aria-hidden="true" />
          ) : (
            <ChevronRight size={14} strokeWidth={1.5} aria-hidden="true" />
          )}
          <span>执行日志</span>
          <span className="font-mono eb-tabular text-eb-text-3">({logs.length})</span>
        </button>

        <Button size="sm" variant="ghost" disabled={logs.length === 0} onClick={() => void handleCopy()}>
          <Copy size={12} strokeWidth={1.5} aria-hidden="true" />
          <span>复制日志</span>
        </Button>
      </div>

      {expanded ? (
        <div className="max-h-44 overflow-y-auto p-3 font-mono text-eb-caption select-text">
          {logs.length === 0 ? (
            <p className="text-eb-text-3">等待工作进程输出日志…</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {logs.map((entry, idx) => (
                <li key={`${entry.ts}-${idx}`} className="flex items-start gap-2 leading-relaxed">
                  <span className="text-eb-text-3 eb-tabular shrink-0">
                    {String(idx + 1).padStart(2, '0')}
                  </span>
                  <span className={cn('break-all', LEVEL_COLOR[entry.level])}>{entry.message}</span>
                </li>
              ))}
            </ul>
          )}
          <div ref={bottomRef} />
        </div>
      ) : null}
    </div>
  );
}
