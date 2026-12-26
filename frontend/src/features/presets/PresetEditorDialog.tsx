import * as Dialog from '@radix-ui/react-dialog';
import {
  Box,
  Cpu,
  FileText,
  Globe,
  Layers,
  Printer,
  Table,
  X,
  Zap,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import type { CadQuality, Category, FormatInfo, QuickPreset } from '@/api/types';
import {
  Button,
  IconButton,
  ScrollArea,
  SegmentedControl,
  type SegmentOption,
} from '@/components/ui';
import { CATEGORY_COLOR_VAR, categoryLabel, tText } from '@/features/workspace/locale';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';

const ALL_CATEGORIES: readonly Category[] = ['cad', 'mesh', 'cae', 'drawing', 'data'];

const FALLBACK_TARGET_FORMATS: readonly { id: string; label: string; category: Category }[] = [
  { id: 'step', label: 'STEP AP242', category: 'cad' },
  { id: 'iges', label: 'IGES', category: 'cad' },
  { id: 'brep', label: 'BREP', category: 'cad' },
  { id: 'stl', label: 'STL', category: 'mesh' },
  { id: 'glb', label: 'GLB', category: 'mesh' },
  { id: 'obj', label: 'OBJ', category: 'mesh' },
  { id: '3mf', label: '3MF', category: 'mesh' },
  { id: 'ply', label: 'PLY', category: 'mesh' },
  { id: 'vtu', label: 'VTU', category: 'cae' },
  { id: 'vtk', label: 'VTK', category: 'cae' },
  { id: 'inp', label: 'Abaqus INP', category: 'cae' },
  { id: 'msh_gmsh', label: 'Gmsh MSH', category: 'cae' },
  { id: 'pdf', label: 'PDF', category: 'drawing' },
  { id: 'svg', label: 'SVG', category: 'drawing' },
  { id: 'dxf', label: 'DXF', category: 'drawing' },
  { id: 'png', label: 'PNG', category: 'drawing' },
  { id: 'xlsx', label: 'Excel XLSX', category: 'data' },
  { id: 'csv', label: 'CSV', category: 'data' },
  { id: 'json', label: 'JSON', category: 'data' },
  { id: 'parquet', label: 'Parquet', category: 'data' },
  { id: 'hdf5', label: 'HDF5', category: 'data' },
];

const ICON_OPTIONS = [
  { id: 'printer', Icon: Printer },
  { id: 'globe', Icon: Globe },
  { id: 'table', Icon: Table },
  { id: 'file-text', Icon: FileText },
  { id: 'box', Icon: Box },
  { id: 'layers', Icon: Layers },
  { id: 'cpu', Icon: Cpu },
  { id: 'zap', Icon: Zap },
] as const;

const MESH_FORMATS = new Set(['stl', 'glb', 'gltf', 'obj', '3mf', 'ply']);

export type PresetEditorDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialPreset: QuickPreset | null;
  formats: readonly FormatInfo[];
  onSave: (preset: QuickPreset) => void;
};

export function PresetEditorDialog({
  open,
  onOpenChange,
  initialPreset,
  formats,
  onSave,
}: PresetEditorDialogProps) {
  const { lang, t } = useI18n();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [targetFormat, setTargetFormat] = useState('stl');
  const [categories, setCategories] = useState<Category[]>(['cad', 'mesh']);
  const [icon, setIcon] = useState('zap');
  const [cadQuality, setCadQuality] = useState<CadQuality>('standard');
  const [stlAscii, setStlAscii] = useState(false);

  useEffect(() => {
    if (!open) {
      return;
    }
    if (initialPreset) {
      setName(initialPreset.name);
      setDescription(initialPreset.description);
      setTargetFormat(initialPreset.target_format);
      setCategories(
        initialPreset.source_categories.length > 0 ? [...initialPreset.source_categories] : ['cad'],
      );
      setIcon(initialPreset.icon || 'zap');
      const q = initialPreset.options?.cad_quality;
      setCadQuality(q === 'draft' || q === 'standard' || q === 'high' ? q : 'standard');
      setStlAscii(Boolean(initialPreset.options?.stl_ascii));
    } else {
      setName('');
      setDescription('');
      setTargetFormat('stl');
      setCategories(['cad', 'mesh']);
      setIcon('zap');
      setCadQuality('standard');
      setStlAscii(false);
    }
  }, [initialPreset, open]);

  const targetChoices =
    formats.length > 0
      ? formats.map((f) => ({ id: f.id, label: f.label, category: f.category }))
      : FALLBACK_TARGET_FORMATS;

  const isMeshTarget = MESH_FORMATS.has(targetFormat);
  const isStlTarget = targetFormat === 'stl';

  const cadQualityOptions: SegmentOption<CadQuality>[] = [
    { value: 'draft', label: tText(t, lang, 'quality.draft', '轻量', 'Draft') },
    { value: 'standard', label: tText(t, lang, 'quality.standard', '标准', 'Standard') },
    { value: 'high', label: tText(t, lang, 'quality.high', '高精度', 'High') },
  ];

  const stlEncodingOptions: SegmentOption<'binary' | 'ascii'>[] = [
    { value: 'binary', label: 'Binary' },
    { value: 'ascii', label: 'ASCII' },
  ];

  const toggleCategory = (cat: Category) => {
    setCategories((prev) => {
      if (prev.includes(cat)) {
        return prev.length > 1 ? prev.filter((c) => c !== cat) : prev;
      }
      return [...prev, cat];
    });
  };

  const canSave = name.trim().length > 0 && targetFormat.trim().length > 0 && categories.length > 0;

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!canSave) {
      return;
    }
    const options: Record<string, unknown> = {};
    if (isMeshTarget) {
      options.cad_quality = cadQuality;
    }
    if (isStlTarget) {
      options.stl_ascii = stlAscii;
    }
    const next: QuickPreset = {
      id: initialPreset?.id ?? `custom-${Date.now()}`,
      name: name.trim(),
      description:
        description.trim() ||
        tText(
          t,
          lang,
          'presets.defaultDesc',
          `一键批量转换为 ${targetFormat.toUpperCase()}`,
          `One-click batch convert to ${targetFormat.toUpperCase()}`,
        ),
      target_format: targetFormat,
      source_categories: categories,
      options,
      builtin: false,
      icon,
    };
    onSave(next);
    onOpenChange(false);
  };

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay
          style={{ backgroundColor: 'color-mix(in srgb, var(--eb-bg-0) 68%, transparent)' }}
          className="fixed inset-0 z-50 backdrop-blur-xs"
        />
        <Dialog.Content
          className={cn(
            'fixed left-1/2 top-1/2 z-50 -translate-x-1/2 -translate-y-1/2',
            'w-[calc(100vw-32px)] max-w-lg max-h-[85vh] flex flex-col',
            'rounded-eb-lg border border-eb-line-2 bg-eb-bg-1 shadow-eb-3 overflow-hidden',
          )}
        >
          <div className="flex items-center justify-between gap-4 px-5 py-4 border-b border-eb-line-1 shrink-0">
            <div>
              <Dialog.Title className="text-eb-title font-semibold text-eb-text-1">
                {initialPreset
                  ? tText(t, lang, 'presets.editTitle', '编辑快捷预设', 'Edit Quick Preset')
                  : tText(t, lang, 'presets.createTitle', '新建快捷预设', 'New Quick Preset')}
              </Dialog.Title>
              <Dialog.Description className="mt-0.5 text-eb-caption text-eb-text-2">
                {tText(
                  t,
                  lang,
                  'presets.editorHint',
                  '配置目标格式与常用参数后，即可点击或拖放文件直接批量转换',
                  'Configure target format and options for instant click or drag-and-drop batch conversion',
                )}
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <IconButton aria-label={tText(t, lang, 'common.close', '关闭', 'Close')} size="sm">
                <X size={16} strokeWidth={1.5} aria-hidden="true" />
              </IconButton>
            </Dialog.Close>
          </div>

          <form onSubmit={handleSubmit} className="flex-1 min-h-0 flex flex-col">
            <ScrollArea className="flex-1 min-h-0">
              <div className="p-5 flex flex-col gap-4">
                {/* Preset Name */}
                <label className="flex flex-col gap-1.5">
                  <span className="text-eb-caption font-medium text-eb-text-2">
                    {tText(t, lang, 'presets.fieldName', '预设名称', 'Preset Name')}
                  </span>
                  <input
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder={tText(
                      t,
                      lang,
                      'presets.namePlaceholder',
                      '例如：客户交付 STEP AP242',
                      'e.g. Client Delivery STEP AP242',
                    )}
                    className="h-9 px-3 rounded-eb-sm border border-eb-line-2 bg-eb-bg-2 text-eb-ui text-eb-text-1 placeholder:text-eb-text-3"
                    autoFocus
                  />
                </label>

                {/* Description */}
                <label className="flex flex-col gap-1.5">
                  <span className="text-eb-caption font-medium text-eb-text-2">
                    {tText(t, lang, 'presets.fieldDesc', '说明（可选）', 'Description (optional)')}
                  </span>
                  <input
                    type="text"
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder={tText(
                      t,
                      lang,
                      'presets.descPlaceholder',
                      '简述该预设的用途或参数特性',
                      'Briefly describe the purpose of this preset',
                    )}
                    className="h-9 px-3 rounded-eb-sm border border-eb-line-2 bg-eb-bg-2 text-eb-ui text-eb-text-1 placeholder:text-eb-text-3"
                  />
                </label>

                {/* Icon selector */}
                <div className="flex flex-col gap-1.5">
                  <span className="text-eb-caption font-medium text-eb-text-2">
                    {tText(t, lang, 'presets.fieldIcon', '图标', 'Icon')}
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    {ICON_OPTIONS.map(({ id, Icon }) => {
                      const active = icon === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          onClick={() => setIcon(id)}
                          aria-label={id}
                          aria-pressed={active}
                          className={cn(
                            'h-8 w-8 rounded-eb-sm border flex items-center justify-center cursor-pointer transition-colors duration-120',
                            active
                              ? 'border-eb-accent-line bg-eb-accent-soft text-eb-accent'
                              : 'border-eb-line-2 bg-eb-bg-2 text-eb-text-2 hover:bg-eb-bg-3 hover:text-eb-text-1',
                          )}
                        >
                          <Icon size={16} strokeWidth={1.5} aria-hidden="true" />
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Source categories */}
                <div className="flex flex-col gap-1.5">
                  <span className="text-eb-caption font-medium text-eb-text-2">
                    {tText(t, lang, 'presets.fieldCategories', '适用源文件类型', 'Applicable Source Categories')}
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    {ALL_CATEGORIES.map((cat) => {
                      const active = categories.includes(cat);
                      return (
                        <button
                          key={cat}
                          type="button"
                          onClick={() => toggleCategory(cat)}
                          aria-pressed={active}
                          className={cn(
                            'inline-flex items-center gap-1.5 h-7 px-2.5 rounded-eb-full border text-eb-caption font-medium cursor-pointer transition-colors duration-120 select-none',
                            active
                              ? 'border-eb-accent-line bg-eb-accent-soft text-eb-text-1'
                              : 'border-eb-line-2 bg-eb-bg-2 text-eb-text-3 hover:text-eb-text-2',
                          )}
                        >
                          <span
                            aria-hidden="true"
                            style={{ backgroundColor: CATEGORY_COLOR_VAR[cat] }}
                            className="h-1.5 w-1.5 rounded-eb-full"
                          />
                          <span>{categoryLabel(cat, t, lang)}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Target Format Pill Grid */}
                <div className="flex flex-col gap-1.5">
                  <span className="text-eb-caption font-medium text-eb-text-2">
                    {tText(t, lang, 'presets.fieldTarget', '目标输出格式', 'Target Output Format')}
                  </span>
                  <div className="grid grid-cols-3 sm:grid-cols-4 gap-2 p-2.5 rounded-eb-md border border-eb-line-1 bg-eb-bg-0">
                    {targetChoices.map((fmt) => {
                      const active = targetFormat === fmt.id;
                      return (
                        <button
                          key={fmt.id}
                          type="button"
                          onClick={() => setTargetFormat(fmt.id)}
                          aria-pressed={active}
                          className={cn(
                            'flex items-center gap-1.5 h-8 px-2 rounded-eb-sm border text-left cursor-pointer transition-colors duration-120 select-none',
                            active
                              ? 'border-eb-accent-line bg-eb-accent-soft text-eb-text-1'
                              : 'border-eb-line-1 bg-eb-bg-1 text-eb-text-2 hover:border-eb-line-2 hover:bg-eb-bg-2 hover:text-eb-text-1',
                          )}
                        >
                          <span
                            aria-hidden="true"
                            style={{ backgroundColor: CATEGORY_COLOR_VAR[fmt.category] }}
                            className="h-1.5 w-1.5 rounded-eb-full shrink-0"
                          />
                          <span className="eb-ext-label text-eb-caption font-semibold truncate">
                            {fmt.id}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Contextual Mesh / STL Options */}
                {isMeshTarget || isStlTarget ? (
                  <div className="p-3 rounded-eb-md border border-eb-line-1 bg-eb-bg-2 flex flex-wrap items-center gap-4">
                    {isMeshTarget ? (
                      <div className="flex items-center gap-2">
                        <span className="text-eb-caption text-eb-text-2">
                          {tText(t, lang, 'workspace.cadQuality', '离散精度', 'CAD Quality')}
                        </span>
                        <SegmentedControl
                          aria-label={tText(t, lang, 'workspace.cadQuality', 'CAD 离散精度', 'CAD Quality')}
                          layoutId="eb-preset-cad-quality"
                          value={cadQuality}
                          onValueChange={setCadQuality}
                          options={cadQualityOptions}
                        />
                      </div>
                    ) : null}

                    {isStlTarget ? (
                      <div className="flex items-center gap-2">
                        <span className="text-eb-caption text-eb-text-2">
                          {tText(t, lang, 'workspace.stlEncoding', 'STL 编码', 'STL Encoding')}
                        </span>
                        <SegmentedControl
                          aria-label={tText(t, lang, 'workspace.stlEncoding', 'STL 编码', 'STL Encoding')}
                          layoutId="eb-preset-stl-encoding"
                          value={stlAscii ? 'ascii' : 'binary'}
                          onValueChange={(v) => setStlAscii(v === 'ascii')}
                          options={stlEncodingOptions}
                        />
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            </ScrollArea>

            <div className="flex items-center justify-end gap-2 px-5 py-3.5 border-t border-eb-line-1 bg-eb-bg-1 shrink-0">
              <Button variant="ghost" onClick={() => onOpenChange(false)}>
                {tText(t, lang, 'common.cancel', '取消', 'Cancel')}
              </Button>
              <Button type="submit" variant="primary" disabled={!canSave}>
                {initialPreset
                  ? tText(t, lang, 'presets.saveChanges', '保存更改', 'Save Changes')
                  : tText(t, lang, 'presets.create', '创建预设', 'Create Preset')}
              </Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
