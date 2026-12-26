import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { ErrorOut, JobLogPayload, JobOut } from '@/api/types';
import { TooltipProvider } from '@/components/ui';
import { JobPanel } from './JobPanel';

const SAMPLE_JOB: JobOut = {
  id: 'job-1',
  state: 'running',
  progress: 0.42,
  message: '离散化曲面 3/8',
  source_path: 'C:\\CAD\\part.sldprt',
  target_format: 'glb',
  route: {
    id: 'r1',
    display_path: ['sldprt', 'step', 'glb'],
    hops: [
      {
        converter_id: 'bridges.sw_export_step',
        source: 'sldprt',
        target: 'step',
        fidelity: 'lossless',
        requires: ['app:solidworks'],
      },
      {
        converter_id: 'mesh.glb_write',
        source: 'step',
        target: 'glb',
        fidelity: 'approximate',
        requires: ['py:trimesh'],
      },
    ],
    fidelity: 'approximate',
    cost: 12,
    loss_notes: ['实体曲面离散为三角面片（弦高公差 0.1 mm）'],
  },
  outputs: [],
  primary_output: null,
  error: null,
  created_at: Date.now(),
  finished_at: null,
};

const SAMPLE_LOGS: JobLogPayload[] = [
  { job_id: 'job-1', level: 'info', message: '初始化工作进程', ts: Date.now() },
];

describe('JobPanel', () => {
  it('renders converting state with progress, logs, and cancel action', async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn();

    render(
      <TooltipProvider>
        <JobPanel
          stage="converting"
          job={SAMPLE_JOB}
          logs={SAMPLE_LOGS}
          error={null}
          onCancel={onCancel}
          onReveal={vi.fn()}
          onBackToTargets={vi.fn()}
          onReset={vi.fn()}
          onRetry={vi.fn()}
        />
      </TooltipProvider>,
    );

    expect(screen.getByText('42%')).toBeInTheDocument();
    expect(screen.getByText('离散化曲面 3/8')).toBeInTheDocument();
    expect(screen.getByText('初始化工作进程')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '取消转换' }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it('renders done state with reveal primary button and loss warnings', async () => {
    const user = userEvent.setup();
    const onReveal = vi.fn();
    const doneJob: JobOut = {
      ...SAMPLE_JOB,
      state: 'succeeded',
      progress: 1,
      primary_output: 'C:\\Users\\Engineer\\Desktop\\part.glb',
      outputs: ['C:\\Users\\Engineer\\Desktop\\part.glb'],
      finished_at: Date.now(),
    };

    render(
      <TooltipProvider>
        <JobPanel
          stage="done"
          job={doneJob}
          logs={SAMPLE_LOGS}
          error={null}
          onCancel={vi.fn()}
          onReveal={onReveal}
          onBackToTargets={vi.fn()}
          onReset={vi.fn()}
          onRetry={vi.fn()}
        />
      </TooltipProvider>,
    );

    expect(screen.getByText(/已保存至桌面/)).toBeInTheDocument();
    expect(screen.getByText(/实体曲面离散为三角面片/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /打开所在位置/ }));
    expect(onReveal).toHaveBeenCalledTimes(1);
  });

  it('renders error state with hint, expandable details, and retry', async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    const err: ErrorOut = {
      code: 'CONVERSION_FAILED',
      message: '几何边界损坏。',
      hint: '请在原软件中修复后重试。',
      details: 'BRepCheck_Analyzer: Face #14 invalid',
    };

    render(
      <TooltipProvider>
        <JobPanel
          stage="error"
          job={null}
          logs={[]}
          error={err}
          onCancel={vi.fn()}
          onReveal={vi.fn()}
          onBackToTargets={vi.fn()}
          onReset={vi.fn()}
          onRetry={onRetry}
        />
      </TooltipProvider>,
    );

    expect(screen.getByText('几何边界损坏。')).toBeInTheDocument();
    expect(screen.getByText('请在原软件中修复后重试。')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /展开技术详情/ }));
    expect(screen.getByText(/Face #14 invalid/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
