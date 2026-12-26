import type { CadQuality, Category, TargetOption } from '@/api/types';
import { Button, ScrollArea, SegmentedControl, Skeleton, type SegmentOption } from '@/components/ui';
import { RouteBar } from '@/features/route/RouteBar';
import type { CategoryFilter } from '@/store/appStore';
import { TargetTile } from './TargetTile';

export type TargetGridProps = {
  targets: readonly TargetOption[];
  sourceCategory?: Category;
  loading?: boolean;
  selectedCategory: CategoryFilter;
  hoveredTargetId: string | null;
  cadQuality?: CadQuality;
  stlAscii?: boolean;
  onCategoryChange: (category: CategoryFilter) => void;
  onHoverTarget: (id: string) => void;
  onSelectTarget: (option: TargetOption) => void;
  onUnavailableClick?: (option: TargetOption) => void;
  onCadQualityChange?: (quality: CadQuality) => void;
  onStlAsciiChange?: (ascii: boolean) => void;
};

const CATEGORIES: readonly { value: CategoryFilter; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'cad', label: 'CAD' },
  { value: 'mesh', label: '网格' },
  { value: 'cae', label: '仿真' },
  { value: 'drawing', label: '图纸' },
  { value: 'data', label: '数据' },
];

const CAD_QUALITY_OPTIONS: readonly SegmentOption<CadQuality>[] = [
  { value: 'draft', label: '轻量' },
  { value: 'standard', label: '标准' },
  { value: 'high', label: '高精度' },
];

const STL_ENCODING_OPTIONS: readonly SegmentOption<'binary' | 'ascii'>[] = [
  { value: 'binary', label: 'Binary' },
  { value: 'ascii', label: 'ASCII' },
];

export function TargetGrid({
  targets,
  sourceCategory,
  loading = false,
  selectedCategory,
  hoveredTargetId,
  cadQuality = 'standard',
  stlAscii = false,
  onCategoryChange,
  onHoverTarget,
  onSelectTarget,
  onUnavailableClick,
  onCadQualityChange,
  onStlAsciiChange,
}: TargetGridProps) {
  const countByCategory = (cat: CategoryFilter): number =>
    cat === 'all' ? targets.length : targets.filter((t) => t.format.category === (cat as Category)).length;

  const segmentOptions: SegmentOption<CategoryFilter>[] = CATEGORIES.map((c) => ({
    value: c.value,
    label: c.label,
    count: countByCategory(c.value),
  }));

  const visibleTargets =
    selectedCategory === 'all'
      ? targets
      : targets.filter((t) => t.format.category === selectedCategory);

  const previewTarget =
    visibleTargets.find((t) => t.format.id === hoveredTargetId) ??
    targets.find((t) => t.format.id === hoveredTargetId) ??
    visibleTargets[0] ??
    null;

  const showCadQuality =
    !loading &&
    sourceCategory === 'cad' &&
    previewTarget?.format.category === 'mesh' &&
    Boolean(onCadQualityChange);

  const showStlEncoding =
    !loading &&
    previewTarget?.format.id === 'stl' &&
    Boolean(onStlAsciiChange);

  const showParamCapsule = showCadQuality || showStlEncoding;

  return (
    <section aria-label="目标格式列表" className="flex-1 min-w-0 min-h-0 flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3 shrink-0">
        <div className="flex items-baseline gap-2">
          <h2 className="text-eb-title font-semibold text-eb-text-1">选择目标格式</h2>
          <span className="font-mono eb-tabular text-eb-caption text-eb-text-3">
            {loading ? '识别中…' : `${targets.filter((t) => t.available).length} 项立即可转`}
          </span>
        </div>

        <SegmentedControl
          aria-label="目标格式分类筛选"
          value={selectedCategory}
          onValueChange={onCategoryChange}
          options={segmentOptions}
        />
      </div>

      <ScrollArea className="flex-1 min-h-0 -mr-2 pr-2">
        {loading ? (
          <div
            style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(168px, 1fr))' }}
            className="grid gap-3"
          >
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className="h-28" />
            ))}
          </div>
        ) : visibleTargets.length === 0 ? (
          <div className="h-48 rounded-eb-lg border border-eb-line-1 bg-eb-bg-1 flex flex-col items-center justify-center gap-3 text-center px-6">
            <p className="text-eb-ui text-eb-text-2">当前分类下暂无可达目标格式</p>
            <Button size="sm" variant="secondary" onClick={() => onCategoryChange('all')}>
              查看全部目标
            </Button>
          </div>
        ) : (
          <div
            style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(168px, 1fr))' }}
            className="grid gap-3 pb-1"
          >
            {visibleTargets.map((option, index) => (
              <TargetTile
                key={option.format.id}
                option={option}
                index={index}
                highlighted={previewTarget?.format.id === option.format.id}
                onHover={onHoverTarget}
                onSelect={onSelectTarget}
                onUnavailableClick={onUnavailableClick}
              />
            ))}
          </div>
        )}
      </ScrollArea>

      <div className="flex flex-wrap lg:flex-nowrap items-stretch gap-3 shrink-0">
        <RouteBar
          route={previewTarget?.route ?? null}
          available={previewTarget?.available ?? true}
          missingEngines={previewTarget?.missing_engines ?? []}
          className="flex-1 min-w-0"
        />

        {showParamCapsule ? (
          <div
            data-testid="param-capsule"
            aria-label="网格导出参数"
            className="px-3 py-2 rounded-eb-md bg-eb-bg-1 border border-eb-line-1 flex flex-wrap items-center gap-3 shrink-0 self-stretch"
          >
            {showCadQuality && onCadQualityChange ? (
              <div className="flex items-center gap-2">
                <span className="text-eb-caption text-eb-text-3 whitespace-nowrap select-none">
                  离散精度
                </span>
                <SegmentedControl
                  aria-label="CAD 离散精度"
                  layoutId="eb-cad-quality"
                  value={cadQuality}
                  onValueChange={onCadQualityChange}
                  options={CAD_QUALITY_OPTIONS}
                />
              </div>
            ) : null}

            {showStlEncoding && onStlAsciiChange ? (
              <div className="flex items-center gap-2">
                <span className="text-eb-caption text-eb-text-3 whitespace-nowrap select-none">
                  STL 编码
                </span>
                <SegmentedControl
                  aria-label="STL 编码格式"
                  layoutId="eb-stl-encoding"
                  value={stlAscii ? 'ascii' : 'binary'}
                  onValueChange={(next) => onStlAsciiChange(next === 'ascii')}
                  options={STL_ENCODING_OPTIONS}
                />
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
