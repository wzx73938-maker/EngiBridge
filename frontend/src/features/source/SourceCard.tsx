import { AlertCircle, FileCheck2, Layers, RefreshCcw } from 'lucide-react';
import type { Category, DetectionMethod, InspectResponse } from '@/api/types';
import { Button, GlassPanel, Tag, Tooltip } from '@/components/ui';
import { formatBytes, middleEllipsis } from '@/lib/format';

export type SourceCardProps = {
  inspection: InspectResponse;
  batchPaths?: readonly string[];
  batchInvalidCount?: number;
  disabled?: boolean;
  onChangeFile: () => void;
};

const CATEGORY_LABEL: Record<Category, string> = {
  cad: '三维 CAD',
  mesh: '三维网格',
  cae: '仿真网格',
  drawing: '二维图纸',
  data: '工程数据',
};

const METHOD_LABEL: Record<DetectionMethod, string> = {
  magic: '文件头魔数',
  extension: '扩展名匹配',
  heuristic: '启发式识别',
  none: '未识别',
};

function baseName(rawPath: string): string {
  return rawPath.split(/[/\\]/).pop() ?? rawPath;
}

export function SourceCard({
  inspection,
  batchPaths = [],
  batchInvalidCount = 0,
  disabled = false,
  onChangeFile,
}: SourceCardProps) {
  const fmt = inspection.source_format;
  const primaryExt = ((fmt?.extensions[0] ?? '').replace(/^\./, '') || fmt?.id || 'FILE').toUpperCase();
  const confidencePct = `${Math.round(inspection.detection.confidence * 100)}%`;
  const isBatch = batchPaths.length >= 2;
  const visibleBatchNames = batchPaths.slice(0, 4).map(baseName);
  const extraCount = Math.max(0, batchPaths.length - visibleBatchNames.length);

  return (
    <GlassPanel className="w-72 lg:w-80 shrink-0 p-5 flex flex-col justify-between gap-6">
      <div className="flex flex-col gap-4 min-h-0 overflow-hidden">
        <div className="flex items-start justify-between gap-2">
          <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-eb-md bg-eb-bg-2 border border-eb-line-2">
            <span className="eb-ext-label text-eb-panel font-semibold text-eb-text-1 leading-none">
              {primaryExt}
            </span>
          </div>
          <div className="flex items-center gap-1.5 flex-wrap justify-end">
            {isBatch ? (
              <span
                data-testid="batch-count-pill"
                className="inline-flex items-center gap-1.5 h-6 px-2 rounded-eb-full bg-eb-accent-soft border border-eb-accent-line font-mono eb-tabular text-eb-caption font-medium text-eb-accent select-none"
              >
                <Layers size={12} strokeWidth={1.5} aria-hidden="true" />
                <span>批量 · {batchPaths.length} 个文件</span>
              </span>
            ) : null}
            {fmt ? <Tag category={fmt.category}>{CATEGORY_LABEL[fmt.category]}</Tag> : null}
          </div>
        </div>

        <div className="flex flex-col gap-1 min-w-0">
          {isBatch ? (
            <>
              <h2 className="text-eb-title font-semibold text-eb-text-1">
                已载入 {batchPaths.length} 个待转换文件
              </h2>
              <p className="text-eb-caption text-eb-text-2">
                {fmt?.label ?? '工程文件'} · 点击右侧目标格式启动批量队列
              </p>
            </>
          ) : (
            <>
              <Tooltip content={inspection.file_name} side="top" align="start">
                <h2 className="text-eb-title font-semibold text-eb-text-1 font-mono truncate cursor-default">
                  {middleEllipsis(inspection.file_name, 20)}
                </h2>
              </Tooltip>
              <p className="text-eb-caption text-eb-text-2">
                {fmt?.label ?? '未知格式'} · {fmt?.description ?? ''}
              </p>
            </>
          )}
        </div>

        {isBatch ? (
          <div className="flex flex-col gap-1.5 py-2.5 border-y border-eb-line-1">
            <span className="text-eb-caption text-eb-text-3">队列文件列表</span>
            <ul className="flex flex-col gap-1 m-0 p-0 list-none">
              {visibleBatchNames.map((name, idx) => (
                <li
                  key={`${batchPaths[idx]}-${idx}`}
                  className="font-mono text-eb-caption text-eb-text-2 truncate"
                >
                  {middleEllipsis(name, 26)}
                </li>
              ))}
              {extraCount > 0 ? (
                <li className="font-mono eb-tabular text-eb-caption text-eb-text-3">
                  另有 {extraCount} 个文件
                </li>
              ) : null}
            </ul>
            {batchInvalidCount > 0 ? (
              <div className="mt-1 flex items-start gap-1.5 text-eb-caption text-eb-warning">
                <AlertCircle size={14} strokeWidth={1.5} className="shrink-0 mt-0.5" aria-hidden="true" />
                <span>其中 {batchInvalidCount} 个文件无法识别，将在提交时跳过</span>
              </div>
            ) : null}
          </div>
        ) : null}

        {/* Key measurements */}
        <dl className="grid grid-cols-2 gap-3 py-3 border-y border-eb-line-1">
          <div className="flex flex-col gap-0.5">
            <dt className="text-eb-caption text-eb-text-3">{isBatch ? '有效总体积' : '文件体积'}</dt>
            <dd className="font-mono eb-tabular text-eb-ui font-medium text-eb-text-1">
              {formatBytes(inspection.size_bytes)}
            </dd>
          </div>
          <div className="flex flex-col gap-0.5">
            <dt className="text-eb-caption text-eb-text-3">识别置信度</dt>
            <dd className="font-mono eb-tabular text-eb-ui font-medium text-eb-text-1">
              {confidencePct}
            </dd>
          </div>
          <div className="col-span-2 flex flex-col gap-0.5">
            <dt className="text-eb-caption text-eb-text-3">识别方式</dt>
            <dd className="inline-flex items-center gap-1.5 text-eb-caption text-eb-text-2">
              <FileCheck2 size={14} strokeWidth={1.5} className="text-eb-success shrink-0" aria-hidden="true" />
              <span>{METHOD_LABEL[inspection.detection.method]}</span>
            </dd>
          </div>
        </dl>

        {/* Ecosystems */}
        {fmt && fmt.ecosystems.length > 0 ? (
          <div className="flex flex-col gap-2">
            <span className="text-eb-caption text-eb-text-3">所属软件生态</span>
            <div className="flex flex-wrap gap-1.5">
              {fmt.ecosystems.map((eco) => (
                <Tag key={eco}>{eco}</Tag>
              ))}
            </div>
          </div>
        ) : null}

        {!isBatch && inspection.detection.notes ? (
          <p className="text-eb-caption text-eb-text-3 leading-relaxed">
            {inspection.detection.notes}
          </p>
        ) : null}
      </div>

      <Button variant="secondary" size="md" disabled={disabled} onClick={onChangeFile} className="w-full">
        <RefreshCcw size={14} strokeWidth={1.5} aria-hidden="true" />
        <span>{isBatch ? '清空队列' : '更换文件'}</span>
      </Button>
    </GlassPanel>
  );
}
