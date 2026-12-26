import { FileInput, FolderOpen } from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import { MOCK_SAMPLE_FILES } from '@/api/mock';
import type { Category, FormatInfo } from '@/api/types';
import { Button, Kbd, Tag, Tooltip } from '@/components/ui';
import { cn } from '@/lib/cn';
import { reducedMotionTransition, springSnappy } from '@/lib/motion';

export type DropZoneProps = {
  dragging: boolean;
  formats: readonly FormatInfo[];
  showSamples?: boolean;
  onSelectFile: () => void;
  onPickSample?: (path: string) => void;
};

const CATEGORY_CAPSULES: readonly { id: Category; label: string; fallback: string }[] = [
  { id: 'cad', label: 'CAD', fallback: '.STEP · .IGES · .BREP · .SLDPRT · .CATPART' },
  { id: 'mesh', label: '网格', fallback: '.STL · .OBJ · .PLY · .3MF · .GLB' },
  { id: 'cae', label: '仿真', fallback: '.MSH · .VTK · .VTU · .INP · .CDB · .CGNS' },
  { id: 'drawing', label: '图纸', fallback: '.DXF · .DWG · .SVG · .PDF · .PNG' },
  { id: 'data', label: '数据', fallback: '.MAT · .CSV · .XLSX · .HDF5 · .PARQUET' },
];

const CORNER_TICKS = [
  {
    key: 'tl',
    pos: 'top-4 left-4 border-t-2 border-l-2 rounded-tl-eb-xs',
    dx: 6,
    dy: 6,
  },
  {
    key: 'tr',
    pos: 'top-4 right-4 border-t-2 border-r-2 rounded-tr-eb-xs',
    dx: -6,
    dy: 6,
  },
  {
    key: 'bl',
    pos: 'bottom-4 left-4 border-b-2 border-l-2 rounded-bl-eb-xs',
    dx: 6,
    dy: -6,
  },
  {
    key: 'br',
    pos: 'bottom-4 right-4 border-b-2 border-r-2 rounded-br-eb-xs',
    dx: -6,
    dy: -6,
  },
] as const;

export function DropZone({
  dragging,
  formats,
  showSamples = false,
  onSelectFile,
  onPickSample,
}: DropZoneProps) {
  const reduced = useReducedMotion();

  const formatListFor = (category: Category, fallback: string): string => {
    const exts = formats
      .filter((f) => f.category === category)
      .flatMap((f) => f.extensions)
      .map((ext) => ext.toUpperCase());
    if (exts.length === 0) {
      return fallback;
    }
    return Array.from(new Set(exts)).join(' · ');
  };

  return (
    <section
      aria-label="工程文件拖放区"
      data-dragging={dragging ? 'true' : 'false'}
      className={cn(
        'relative flex-1 min-h-0 flex flex-col items-center justify-center overflow-hidden',
        'rounded-eb-xl border transition-colors duration-200 ease-eb-out select-none',
        dragging
          ? 'border-eb-accent-line bg-eb-accent-soft'
          : 'border-eb-line-2 bg-eb-bg-1',
      )}
    >
      {/* Blueprint grid backdrop */}
      <motion.div
        aria-hidden="true"
        animate={
          reduced
            ? { opacity: dragging ? 0.9 : 0.72 }
            : { scale: dragging ? 1.01 : 1, opacity: dragging ? 0.92 : 0.75 }
        }
        transition={reduced ? reducedMotionTransition : springSnappy}
        className="pointer-events-none absolute inset-0 eb-blueprint-grid"
      />

      {/* Four corner L-shaped calibration ticks */}
      {CORNER_TICKS.map((tick) => (
        <motion.span
          key={tick.key}
          aria-hidden="true"
          animate={
            reduced
              ? { opacity: dragging ? 1 : 0.45 }
              : {
                  x: dragging ? tick.dx : 0,
                  y: dragging ? tick.dy : 0,
                  opacity: dragging ? 1 : 0.45,
                }
          }
          transition={reduced ? reducedMotionTransition : springSnappy}
          className={cn(
            'pointer-events-none absolute h-4 w-4 transition-colors duration-200',
            tick.pos,
            dragging ? 'border-eb-accent' : 'border-eb-line-3',
          )}
        />
      ))}

      {/* Central focal interaction */}
      <div className="relative z-10 flex flex-col items-center text-center px-6 max-w-2xl">
        <div
          className={cn(
            'h-16 w-16 rounded-eb-lg border flex items-center justify-center mb-6',
            'transition-colors duration-200 ease-eb-out',
            dragging
              ? 'bg-eb-accent-soft border-eb-accent-line text-eb-accent'
              : 'bg-eb-bg-2 border-eb-line-2 text-eb-text-1',
          )}
        >
          <FileInput size={32} strokeWidth={1.5} aria-hidden="true" />
        </div>

        <h1 className="text-eb-hero font-semibold tracking-tight text-eb-text-1">
          {dragging ? '松开以识别' : '拖入工程文件'}
        </h1>

        <p className="mt-2 text-eb-ui text-eb-text-2 text-balance">
          支持 40+ 种 CAD / 网格 / CAE 仿真 / 图纸 / 数据格式 · 结果一键直出桌面
        </p>

        <div className="mt-6 flex items-center gap-3">
          <Button variant="secondary" size="lg" onClick={onSelectFile}>
            <FolderOpen size={16} strokeWidth={1.5} aria-hidden="true" />
            <span>选择文件</span>
            <Kbd className="ml-1">Ctrl+O</Kbd>
          </Button>
        </div>

        {/* Category capsules with format tooltips */}
        <div className="mt-8 flex flex-wrap items-center justify-center gap-2">
          {CATEGORY_CAPSULES.map((cat) => (
            <Tooltip
              key={cat.id}
              content={formatListFor(cat.id, cat.fallback)}
              side="bottom"
            >
              <span tabIndex={0} className="rounded-eb-full">
                <Tag category={cat.id}>{cat.label}</Tag>
              </span>
            </Tooltip>
          ))}
        </div>
      </div>

      {/* Browser mock quick-sample strip */}
      {showSamples && onPickSample ? (
        <div className="relative z-10 mt-8 px-6 flex flex-wrap items-center justify-center gap-2">
          <span className="text-eb-caption text-eb-text-3 mr-1">示例文件：</span>
          {MOCK_SAMPLE_FILES.map((sample) => (
            <button
              key={sample.path}
              type="button"
              onClick={() => onPickSample(sample.path)}
              className={cn(
                'inline-flex items-center gap-2 h-7 px-3 rounded-eb-sm border border-eb-line-1',
                'bg-eb-bg-2 text-eb-caption text-eb-text-2 hover:bg-eb-bg-3 hover:text-eb-text-1 hover:border-eb-line-2',
                'transition-colors duration-120 ease-eb-out cursor-pointer',
              )}
            >
              <span className="eb-ext-label text-eb-text-1">{sample.ext}</span>
              <span>{sample.label}</span>
            </button>
          ))}
        </div>
      ) : null}
    </section>
  );
}
