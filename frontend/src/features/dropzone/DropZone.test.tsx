import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '@/components/ui';
import { DropZone } from './DropZone';

describe('DropZone', () => {
  it('switches headline from idle to dragging state', () => {
    const { rerender } = render(
      <TooltipProvider>
        <DropZone
          dragging={false}
          formats={[]}
          onSelectFile={vi.fn()}
          onPickSample={vi.fn()}
        />
      </TooltipProvider>,
    );

    expect(screen.getByRole('heading', { name: '拖入工程文件' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /选择文件/ })).toBeInTheDocument();

    rerender(
      <TooltipProvider>
        <DropZone
          dragging
          formats={[]}
          onSelectFile={vi.fn()}
          onPickSample={vi.fn()}
        />
      </TooltipProvider>,
    );

    expect(screen.getByRole('heading', { name: '松开以识别' })).toBeInTheDocument();
  });

  it('invokes sample selection in mock preview mode', async () => {
    const user = userEvent.setup();
    const onPickSample = vi.fn();
    render(
      <TooltipProvider>
        <DropZone
          dragging={false}
          formats={[]}
          showSamples
          onSelectFile={vi.fn()}
          onPickSample={onPickSample}
        />
      </TooltipProvider>,
    );

    await user.click(screen.getByRole('button', { name: /涡轮壳体零件/ }));
    expect(onPickSample).toHaveBeenCalledWith(expect.stringContaining('.sldprt'));
  });
});
