import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import {
  GlassPanel,
  Progress,
  ScrollArea,
  SegmentedControl,
  Sheet,
  Tooltip,
  TooltipProvider,
} from './index';

describe('UI overlays and containers (part 2)', () => {
  it('SegmentedControl supports keyboard arrow switching and onValueChange', async () => {
    const user = userEvent.setup();
    const onValueChange = vi.fn();
    render(
      <SegmentedControl
        aria-label="格式分类"
        value="all"
        onValueChange={onValueChange}
        options={[
          { value: 'all', label: '全部', count: 12 },
          { value: 'cad', label: 'CAD', count: 4 },
          { value: 'mesh', label: '网格', count: 8 },
        ]}
      />,
    );

    const allBtn = screen.getByRole('radio', { name: /全部/ });
    allBtn.focus();
    await user.keyboard('{ArrowRight}');
    expect(onValueChange).toHaveBeenCalledWith('cad');
  });

  it('Sheet opens with accessible title and closes on Escape', async () => {
    const user = userEvent.setup();
    const onOpenChange = vi.fn();
    render(
      <Sheet open onOpenChange={onOpenChange} title="本机引擎状态" description="已检测到的转换引擎">
        <p>引擎内容</p>
      </Sheet>,
    );

    expect(screen.getByRole('dialog', { name: '本机引擎状态' })).toBeInTheDocument();
    expect(screen.getByText('引擎内容')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('Progress exposes role="progressbar" and aria-valuenow', () => {
    const { rerender } = render(<Progress value={42} label="转换进度" />);
    const bar = screen.getByRole('progressbar', { name: '转换进度' });
    expect(bar).toHaveAttribute('aria-valuenow', '42');
    expect(bar).toHaveAttribute('aria-valuemin', '0');
    expect(bar).toHaveAttribute('aria-valuemax', '100');

    rerender(<Progress indeterminate label="识别中" />);
    expect(screen.getByRole('progressbar', { name: '识别中' })).not.toHaveAttribute('aria-valuenow');
  });

  it('GlassPanel, ScrollArea, and Tooltip render without error', () => {
    render(
      <TooltipProvider>
        <GlassPanel>
          <ScrollArea className="h-24">
            <Tooltip content="提示文案">
              <button type="button">触发器</button>
            </Tooltip>
          </ScrollArea>
        </GlassPanel>
      </TooltipProvider>,
    );
    expect(screen.getByRole('button', { name: '触发器' })).toBeInTheDocument();
  });
});
