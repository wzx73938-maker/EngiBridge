import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { createMockApi } from '@/api/mock';
import { TooltipProvider } from '@/components/ui';
import { useAppStore, type WorkspaceItem } from '@/store/appStore';
import { WorkspacePage } from './WorkspacePage';

afterEach(() => useAppStore.getState().clearWorkspace());

async function row(id: string, cad: boolean, target = 'stl'): Promise<WorkspaceItem> {
  const inspect = await createMockApi({ inspectDelayMs: 0 }).inspect('part.step');
  if (!inspect.source_format) throw new Error('Missing fixture');
  if (!cad) inspect.source_format = { ...inspect.source_format, id: 'vtu', category: 'cae' };
  inspect.targets = inspect.targets.filter((t) => ['stl', 'glb'].includes(t.format.id));
  return { id, fileName: id, sourcePath: id, inspect, inspectError: null,
    sizeBytes: 10, job: null, targetFormat: target,
    options: { cad_quality: 'high', stl_ascii: true } };
}

function show(items: WorkspaceItem[]) {
  useAppStore.setState({ workspaceItems: items });
  render(<TooltipProvider><WorkspacePage onPickFiles={vi.fn()} /></TooltipProvider>);
}

it('uses the queued precision and encoding when returning to the workspace', async () => {
  show([await row('a.step', true)]);
  expect(screen.getByText('高精度').closest('button')).toHaveAttribute('aria-checked', 'true');
  expect(screen.getByText('ASCII').closest('button')).toHaveAttribute('aria-checked', 'true');
});

it('leaves hidden targets alone when applying a filtered batch format', async () => {
  show([await row('a.step', true, 'glb'), await row('b.vtu', false, 'glb')]);
  fireEvent.click(screen.getByText('CAD'));
  fireEvent.click(screen.getByText('stl', { selector: '.eb-ext-label' }));
  expect(useAppStore.getState().workspaceItems.map((i) => i.targetFormat)).toEqual(['stl', 'glb']);
});

it('only changes STL encoding on the filtered rows', async () => {
  show([await row('a.step', true), await row('b.vtu', false)]);
  fireEvent.click(screen.getByText('CAD'));
  fireEvent.click(screen.getByText('Binary'));
  expect(useAppStore.getState().workspaceItems.map((i) => i.options.stl_ascii)).toEqual([false, true]);
});

it('shows mixed precision until one value is explicitly applied', async () => {
  const other = await row('b.step', true);
  other.options.cad_quality = 'draft';
  show([await row('a.step', true), other]);
  expect(screen.getByText('混合')).toBeInTheDocument();
  fireEvent.click(screen.getByText('标准'));
  expect(useAppStore.getState().workspaceItems.map((i) => i.options.cad_quality))
    .toEqual(['standard', 'standard']);
});

it('does not show a perpetual inspection status for unsupported files', async () => {
  const item = await row('a.step', true);
  item.inspect!.targets = [];
  item.targetFormat = null;
  show([item]);
  expect(screen.queryByText('正在识别格式…')).not.toBeInTheDocument();
  expect(screen.getByText('无可用转换目标')).toBeInTheDocument();
});

it('opens the target menu outside the clipped queue and supports keyboard selection', async () => {
  show([await row('a.step', true)]);
  const trigger = screen.getByRole('button', { name: /目标格式/ });
  fireEvent.click(trigger);
  const menu = screen.getByRole('listbox');
  expect(menu.closest('article')).toBeNull();
  const choices = screen.getAllByRole('option');
  const chosen = choices.find((el) => el.getAttribute('aria-selected') === 'true')!;
  expect(chosen).toHaveFocus();
  fireEvent.keyDown(chosen, { key: 'ArrowDown' });
  const other = choices.find((el) => el !== chosen)!;
  expect(other).toHaveFocus();
  fireEvent.click(other);
  expect(trigger).toHaveFocus();
  expect(useAppStore.getState().workspaceItems[0]?.targetFormat).toBe('glb');
});

it('keeps common engineering targets reachable in a long conversion list', async () => {
  const part = await row('part.step', true);
  const targets = part.inspect!.targets;
  const template = targets[0]!;
  for (const id of ['3mf', 'amf', 'avsucd', 'bdf', 'cgns', 'csv', 'dat_table',
    'gltf', 'hdf5', 'iges', 'med', 'obj', 'vtu']) {
    targets.push({ ...template, format: { ...template.format, id } });
  }
  show([part]);
  for (const id of ['stl', 'obj', 'vtu']) {
    expect(screen.getByRole('button', { name: new RegExp('^' + id + ' 1$', 'i') })).toBeInTheDocument();
  }
});

it('shows the output name for a completed job without a redundant progress bar', async () => {
  const item = await row('part.step', true);
  const job = await createMockApi().createJob({ source_path: 'part.step', target_format: 'stl' });
  item.job = { ...job, state: 'succeeded', primary_output: 'D:\\out\\part (2).stl' };
  show([item]);
  expect(screen.getByText('part (2).stl')).toBeInTheDocument();
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();
});

it('exposes precision on CAD volume meshing routes, including VTU output', async () => {
  const item = await row('flange.step', true, 'vtu');
  const opt = item.inspect!.targets[0]!;
  opt.format = { ...opt.format, id: 'vtu', category: 'cae' };
  opt.route.hops = [{ ...opt.route.hops[0]!, converter_id: 'cad.gmsh_volume_mesh' }];
  show([item]);
  fireEvent.click(screen.getByText('轻量'));
  expect(useAppStore.getState().workspaceItems[0]?.options.cad_quality).toBe('draft');
});
