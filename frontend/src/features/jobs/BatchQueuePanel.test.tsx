import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { BatchItemError, JobOut } from '@/api/types';
import { TooltipProvider } from '@/components/ui';
import { BatchQueuePanel } from './BatchQueuePanel';

const BASE_ROUTE = {
  id: 'r-stl-glb',
  display_path: ['stl', 'glb'],
  hops: [
    {
      converter_id: 'mesh.glb_write',
      source: 'stl',
      target: 'glb',
      fidelity: 'lossless' as const,
      requires: ['py:trimesh'],
    },
  ],
  fidelity: 'lossless' as const,
  cost: 1,
  loss_notes: [],
};

const JOBS: JobOut[] = [
  {
    id: 'j-done',
    state: 'succeeded',
    progress: 1,
    message: '转换完成，已保存至桌面',
    source_path: 'C:\\CAD\\part_01.stl',
    target_format: 'glb',
    route: BASE_ROUTE,
    outputs: ['C:\\Desktop\\part_01.glb'],
    primary_output: 'C:\\Desktop\\part_01.glb',
    error: null,
    created_at: Date.now(),
    finished_at: Date.now(),
  },
  {
    id: 'j-run',
    state: 'running',
    progress: 0.64,
    message: '正在写入目标目录',
    source_path: 'C:\\CAD\\part_02.stl',
    target_format: 'glb',
    route: BASE_ROUTE,
    outputs: [],
    primary_output: null,
    error: null,
    created_at: Date.now(),
    finished_at: null,
  },
  {
    id: 'j-fail',
    state: 'failed',
    progress: 0.2,
    message: '源文件网格拓扑损坏',
    source_path: 'C:\\CAD\\corrupt_03.stl',
    target_format: 'glb',
    route: BASE_ROUTE,
    outputs: [],
    primary_output: null,
    error: {
      code: 'CONVERSION_FAILED',
      message: '网格文件存在损坏面片。',
      hint: '请修复源文件后重试。',
      details: '',
    },
    created_at: Date.now(),
    finished_at: Date.now(),
  },
];

const ERRORS: BatchItemError[] = [
  {
    source_path: 'C:\\CAD\\missing_04.stl',
    error: {
      code: 'FILE_NOT_FOUND',
      message: '文件不存在：missing_04.stl',
      hint: '请确认文件未被移动或删除。',
      details: '',
    },
  },
];

describe('BatchQueuePanel', () => {
  it('renders live per-file progress, individual errors, and reveal/cancel actions', async () => {
    const user = userEvent.setup();
    const onRevealPath = vi.fn();
    const onCancelJob = vi.fn();

    render(
      <TooltipProvider>
        <BatchQueuePanel
          targetFormat="glb"
          jobs={JOBS}
          errors={ERRORS}
          onCancelJob={onCancelJob}
          onCancelAll={vi.fn()}
          onRevealPath={onRevealPath}
          onBackToTargets={vi.fn()}
          onReset={vi.fn()}
        />
      </TooltipProvider>,
    );

    expect(screen.getByText('批量转换为 GLB')).toBeInTheDocument();
    expect(screen.getByText('64%')).toBeInTheDocument();
    expect(screen.getByText('正在写入目标目录')).toBeInTheDocument();
    expect(screen.getByText('网格文件存在损坏面片。')).toBeInTheDocument();
    expect(screen.getByText('文件不存在：missing_04.stl')).toBeInTheDocument();

    // Individual reveal button on completed item
    await user.click(screen.getByRole('button', { name: '打开位置' }));
    expect(onRevealPath).toHaveBeenCalledWith('C:\\Desktop\\part_01.glb');

    // Individual cancel button on running item
    await user.click(screen.getByRole('button', { name: '取消 part_02.stl' }));
    expect(onCancelJob).toHaveBeenCalledWith('j-run');
  });
});
