import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { EngineOut } from '@/api/types';
import { TooltipProvider } from '@/components/ui';
import { StatusBar } from '@/features/shell/StatusBar';
import { EngineDrawer } from './EngineDrawer';

const SAMPLE_ENGINES: EngineOut[] = [
  {
    id: 'py:OCP',
    name: 'OpenCASCADE (OCP)',
    kind: 'py',
    available: true,
    version: '7.7.2',
    location: '.venv',
    detail: 'B-Rep 内核',
    install_hint: null,
  },
  {
    id: 'app:solidworks',
    name: 'SOLIDWORKS',
    kind: 'app',
    available: true,
    version: '2024',
    location: 'C:\\SW',
    detail: 'COM 已就绪',
    install_hint: null,
  },
  {
    id: 'cli:oda',
    name: 'ODA File Converter',
    kind: 'cli',
    available: false,
    version: '',
    location: '',
    detail: '未检测到可执行文件',
    install_hint: {
      title: '安装 ODA File Converter（免费）',
      url: 'https://www.opendesign.com',
      free_alternative: '可改用 DXF',
    },
  },
];

describe('StatusBar and EngineDrawer', () => {
  it('renders available engine counts in StatusBar and triggers drawer open', async () => {
    const user = userEvent.setup();
    const onOpenEngines = vi.fn();
    render(
      <TooltipProvider>
        <StatusBar engines={SAMPLE_ENGINES} onOpenEngines={onOpenEngines} version="0.1.0" />
      </TooltipProvider>,
    );

    expect(screen.getByText(/引擎 2\/3 可用/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /引擎 2\/3 可用/ }));
    expect(onOpenEngines).toHaveBeenCalledTimes(1);
  });

  it('groups engines in EngineDrawer and invokes rescan', async () => {
    const user = userEvent.setup();
    const onRescan = vi.fn();
    render(
      <EngineDrawer
        open
        onOpenChange={vi.fn()}
        engines={SAMPLE_ENGINES}
        loading={false}
        onRescan={onRescan}
      />,
    );

    expect(screen.getByText('内置开源引擎')).toBeInTheDocument();
    expect(screen.getByText('商业 CAD 软件')).toBeInTheDocument();
    expect(screen.getByText('命令行工具')).toBeInTheDocument();
    expect(screen.getByText('安装 ODA File Converter（免费）')).toBeInTheDocument();
    expect(screen.getByText(/可改用 DXF/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /重新检测/ }));
    expect(onRescan).toHaveBeenCalledTimes(1);
  });
});
