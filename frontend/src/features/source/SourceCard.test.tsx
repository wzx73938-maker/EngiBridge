import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { InspectResponse } from '@/api/types';
import { TooltipProvider } from '@/components/ui';
import { SourceCard } from './SourceCard';

const SAMPLE_INSPECTION: InspectResponse = {
  source_path: 'C:\\CAD\\turbine_housing_assembly_rev04_final.sldprt',
  file_name: 'turbine_housing_assembly_rev04_final.sldprt',
  size_bytes: 18_420_736,
  detection: {
    format_id: 'sldprt',
    confidence: 0.99,
    method: 'magic',
    candidates: ['sldprt'],
    notes: '检测到 SOLIDWORKS 特征流',
  },
  source_format: {
    id: 'sldprt',
    label: 'SOLIDWORKS 零件',
    extensions: ['.sldprt'],
    category: 'cad',
    ecosystems: ['SolidWorks'],
    description: 'SOLIDWORKS 原生单零件工程模型',
  },
  targets: [],
};

describe('SourceCard', () => {
  it('displays format badge, size, confidence, ecosystems, and change button', async () => {
    const user = userEvent.setup();
    const onChangeFile = vi.fn();
    render(
      <TooltipProvider>
        <SourceCard inspection={SAMPLE_INSPECTION} onChangeFile={onChangeFile} />
      </TooltipProvider>,
    );

    expect(screen.getByText('SLDPRT')).toBeInTheDocument();
    expect(screen.getByText('17.6 MB')).toBeInTheDocument();
    expect(screen.getByText('99%')).toBeInTheDocument();
    expect(screen.getByText('SolidWorks')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '更换文件' }));
    expect(onChangeFile).toHaveBeenCalledTimes(1);
  });
});
