import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { createMockApi } from '@/api/mock';
import { TooltipProvider } from '@/components/ui';
import type { WorkspaceItem } from '@/store/appStore';
import { WorkspaceItemRow } from './WorkspaceItemRow';

function renderRow(item: WorkspaceItem) {
  render(
    <TooltipProvider>
      <WorkspaceItemRow item={item} index={0} onSelectTarget={vi.fn()}
        onReveal={vi.fn()} onRemove={vi.fn()} onRetry={vi.fn()} />
    </TooltipProvider>,
  );
}

it('shows the executed fallback and loss warning instead of the initial preview', async () => {
  const api = createMockApi({ inspectDelayMs: 0 });
  const inspect = await api.inspect('part.step');
  const target = inspect.targets.find((t) => t.format.id === 'stl');
  if (!target) throw new Error('Missing STL fixture');
  const job = await api.createJob({ source_path: 'part.step', target_format: 'stl' });
  job.route = { ...job.route, display_path: ['step', 'brep', 'stl'],
    fidelity: 'approximate', loss_notes: ['曲面离散'] };
  target.route = { ...target.route, display_path: ['step', 'stl'], fidelity: 'lossless', loss_notes: [] };
  renderRow({ id: '1', sourcePath: 'part.step', fileName: 'part.step', sizeBytes: 10,
    inspect, inspectError: null, targetFormat: 'stl', options: {}, job });
  expect(screen.getByText('brep')).toBeInTheDocument();
  expect(screen.getByLabelText('有损转换提示')).toBeInTheDocument();
});

it('explains why an output-only PNG has no target', async () => {
  const inspect = await createMockApi({ inspectDelayMs: 0 }).inspect('part.step');
  if (!inspect.source_format) throw new Error('Missing fixture');
  inspect.source_format = { ...inspect.source_format, id: 'png' };
  inspect.targets = [];
  renderRow({ id: '2', sourcePath: 'part.png', fileName: 'part.png', sizeBytes: 10,
    inspect, inspectError: null, targetFormat: null, options: {}, job: null });
  expect(screen.getByText(/仅支持.*输出/)).toBeInTheDocument();
});

it.each([['docx', '智能编辑', '原样保版'], ['png', '300 DPI', '600 DPI']])(
  'shows settings specific to PDF → %s', async (format, first, second) => {
    const inspect = await createMockApi({ inspectDelayMs: 0 }).inspect('part.step');
    if (!inspect.source_format) throw new Error('Missing fixture');
    inspect.source_format = { ...inspect.source_format, id: 'pdf' };
    const option = inspect.targets[0]!;
    option.format = { ...option.format, id: format };
    renderRow({ id: '3', sourcePath: 'part.pdf', fileName: 'part.pdf', sizeBytes: 10,
      inspect, inspectError: null, targetFormat: format, options: {}, job: null });
    expect(screen.getByText(first)).toBeInTheDocument();
    expect(screen.getByText(second)).toBeInTheDocument();
  },
);

it.each([['png', 'dxf'], ['jpg', 'svg'], ['tiff', 'dxf']])(
  'offers physical size and contrast for %s → %s', async (source, target) => {
    const inspect = await createMockApi({ inspectDelayMs: 0 }).inspect('part.step');
    if (!inspect.source_format) throw new Error('Missing fixture');
    inspect.source_format = { ...inspect.source_format, id: source };
    const option = inspect.targets[0]!;
    option.format = { ...option.format, id: target };
    renderRow({ id: '4', sourcePath: 'plate.png', fileName: 'plate.png', sizeBytes: 10,
      inspect, inspectError: null, targetFormat: target, options: {}, job: null });
    expect(screen.getByLabelText('轮廓宽度 (mm)')).toHaveValue(null);
    expect(screen.getByLabelText('黑白阈值')).toHaveValue(128);
    expect(screen.getByText('平滑圆弧')).toBeInTheDocument();
    expect(screen.getByText('像素原边')).toBeInTheDocument();
    expect(screen.getByText('中心线')).toBeInTheDocument();
    expect(screen.getByLabelText('切缝宽度 (mm)')).toHaveValue(null);
    expect(screen.getByText('浅色轮廓')).toBeInTheDocument();
  },
);

it('disables kerf and explains open paths in centerline mode', async () => {
  const inspect = await createMockApi({ inspectDelayMs: 0 }).inspect('part.step');
  if (!inspect.source_format) throw new Error('Missing fixture');
  inspect.source_format = { ...inspect.source_format, id: 'png' };
  inspect.targets[0]!.format = { ...inspect.targets[0]!.format, id: 'svg' };
  renderRow({ id: '5', sourcePath: 'line.png', fileName: 'line.png', sizeBytes: 10,
    inspect, inspectError: null, targetFormat: 'svg', options: { trace_mode: 'centerline' }, job: null });
  expect(screen.getByLabelText('切缝宽度 (mm)')).toBeDisabled();
  expect(screen.getByText(/开放路径/)).toBeInTheDocument();
});
