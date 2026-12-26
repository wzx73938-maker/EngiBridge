import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { useAppStore } from '@/store/appStore';
import { App } from './App';

describe('App integration', () => {
  beforeEach(() => {
    useAppStore.getState().resetToIdle();
  });

  it('renders EngiBridge shell and idle DropZone', async () => {
    render(<App />);
    expect(screen.getByText('EngiBridge')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '拖入工程文件' })).toBeInTheDocument();
    expect(await screen.findByText(/引擎 \d+\/\d+ 可用/)).toBeInTheDocument();
  });
});
