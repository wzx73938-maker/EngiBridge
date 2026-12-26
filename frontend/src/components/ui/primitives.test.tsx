import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { FolderOpen } from 'lucide-react';
import { describe, expect, it, vi } from 'vitest';
import { Button } from './Button';
import { FidelityBadge } from './FidelityBadge';
import { IconButton } from './IconButton';
import { Kbd } from './Kbd';
import { Skeleton } from './Skeleton';
import { StatusDot } from './StatusDot';
import { Tag } from './Tag';

describe('UI primitives (part 1)', () => {
  it('Button handles click, disabled, and loading states', async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    const { rerender } = render(<Button onClick={onClick}>打开所在位置</Button>);

    const btn = screen.getByRole('button', { name: '打开所在位置' });
    await user.click(btn);
    expect(onClick).toHaveBeenCalledTimes(1);

    rerender(
      <Button loading onClick={onClick}>
        打开所在位置
      </Button>,
    );
    expect(screen.getByRole('button', { name: '打开所在位置' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '打开所在位置' })).toHaveAttribute('aria-busy', 'true');

    rerender(
      <Button disabled onClick={onClick}>
        打开所在位置
      </Button>,
    );
    expect(screen.getByRole('button', { name: '打开所在位置' })).toBeDisabled();
  });

  it('IconButton requires accessible aria-label', () => {
    render(
      <IconButton aria-label="打开引擎面板">
        <FolderOpen size={16} strokeWidth={1.5} aria-hidden="true" />
      </IconButton>,
    );
    expect(screen.getByRole('button', { name: '打开引擎面板' })).toBeInTheDocument();
  });

  it('Tag renders category dot and label', () => {
    render(<Tag category="cad">CAD 实体</Tag>);
    expect(screen.getByText('CAD 实体')).toBeInTheDocument();
  });

  it('FidelityBadge renders all 5 fidelity levels in Chinese', () => {
    const cases = [
      ['lossless', '无损'],
      ['metadata_loss', '元数据损失'],
      ['structure_loss', '结构简化'],
      ['approximate', '近似'],
      ['rasterize', '栅格化'],
    ] as const;

    for (const [fidelity, label] of cases) {
      const { unmount } = render(<FidelityBadge fidelity={fidelity} />);
      expect(screen.getByText(label)).toBeInTheDocument();
      unmount();
    }
  });

  it('StatusDot, Kbd, and Skeleton render cleanly', () => {
    const { container } = render(
      <div>
        <StatusDot status="available" label="已就绪" />
        <Kbd>Ctrl+O</Kbd>
        <Skeleton className="h-6 w-24" />
      </div>,
    );
    expect(screen.getByLabelText('已就绪')).toBeInTheDocument();
    expect(screen.getByText('Ctrl+O')).toBeInTheDocument();
    expect(container.querySelector('[aria-hidden="true"]')).toBeInTheDocument();
  });
});
