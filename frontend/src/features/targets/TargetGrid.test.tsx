import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { createMockApi } from '@/api/mock';
import { TooltipProvider } from '@/components/ui';
import { TargetGrid } from './TargetGrid';

describe('TargetGrid and RouteBar', () => {
  it('updates RouteBar on hover, starts conversion on available tile, and blocks unavailable tile', async () => {
    const user = userEvent.setup();
    const api = createMockApi({ inspectDelayMs: 0 });
    const inspection = await api.inspect('C:\\CAD\\turbine_housing_rev04.sldprt');
    const onSelectTarget = vi.fn();
    const onUnavailableClick = vi.fn();
    const onHover = vi.fn();

    render(
      <TooltipProvider>
        <TargetGrid
          targets={inspection.targets}
          selectedCategory="all"
          hoveredTargetId="glb"
          onCategoryChange={vi.fn()}
          onHoverTarget={onHover}
          onSelectTarget={onSelectTarget}
          onUnavailableClick={onUnavailableClick}
        />
      </TooltipProvider>,
    );

    // Multi-hop path and Chinese loss_note for GLB
    expect(screen.getByText('SLDPRT')).toBeInTheDocument();
    expect(screen.getAllByText('STEP').length).toBeGreaterThan(0);
    expect(screen.getByText(/离散为三角面片/)).toBeInTheDocument();

    // Clicking available GLB tile starts conversion
    await user.click(screen.getByRole('button', { name: /GLB.*glTF Binary/i }));
    expect(onSelectTarget).toHaveBeenCalledWith(
      expect.objectContaining({ format: expect.objectContaining({ id: 'glb' }) }),
    );

    // Clicking unavailable DWG tile does NOT start conversion
    await user.click(screen.getByRole('button', { name: /DWG.*AutoCAD DWG/i }));
    expect(onSelectTarget).toHaveBeenCalledTimes(1);
    expect(onUnavailableClick).toHaveBeenCalledTimes(1);
  });

  it('shows contextual CAD quality and STL encoding capsule ONLY for CAD->Mesh / STL routes', async () => {
    const user = userEvent.setup();
    const api = createMockApi({ inspectDelayMs: 0 });
    const stepInspect = await api.inspect('C:\\CAD\\bracket.step');
    const onCadQualityChange = vi.fn();
    const onStlAsciiChange = vi.fn();

    const { rerender } = render(
      <TooltipProvider>
        <TargetGrid
          targets={stepInspect.targets}
          sourceCategory="cad"
          selectedCategory="all"
          hoveredTargetId="stl"
          cadQuality="standard"
          stlAscii={false}
          onCategoryChange={vi.fn()}
          onHoverTarget={vi.fn()}
          onSelectTarget={vi.fn()}
          onCadQualityChange={onCadQualityChange}
          onStlAsciiChange={onStlAsciiChange}
        />
      </TooltipProvider>,
    );

    // STEP -> STL shows BOTH CAD quality (轻量/标准/高精度) and STL encoding (Binary/ASCII)
    expect(screen.getByTestId('param-capsule')).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: '高精度' }));
    expect(onCadQualityChange).toHaveBeenCalledWith('high');
    await user.click(screen.getByRole('radio', { name: 'ASCII' }));
    expect(onStlAsciiChange).toHaveBeenCalledWith(true);

    // STEP -> GLB (CAD -> Mesh, non-STL): shows CAD quality ONLY, no STL encoding
    rerender(
      <TooltipProvider>
        <TargetGrid
          targets={stepInspect.targets}
          sourceCategory="cad"
          selectedCategory="all"
          hoveredTargetId="glb"
          cadQuality="standard"
          stlAscii={false}
          onCategoryChange={vi.fn()}
          onHoverTarget={vi.fn()}
          onSelectTarget={vi.fn()}
          onCadQualityChange={onCadQualityChange}
          onStlAsciiChange={onStlAsciiChange}
        />
      </TooltipProvider>,
    );
    expect(screen.getByTestId('param-capsule')).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: '轻量' })).toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: 'ASCII' })).not.toBeInTheDocument();

    // STEP -> IGES (CAD -> CAD): capsule completely hidden
    rerender(
      <TooltipProvider>
        <TargetGrid
          targets={stepInspect.targets}
          sourceCategory="cad"
          selectedCategory="all"
          hoveredTargetId="iges"
          cadQuality="standard"
          stlAscii={false}
          onCategoryChange={vi.fn()}
          onHoverTarget={vi.fn()}
          onSelectTarget={vi.fn()}
          onCadQualityChange={onCadQualityChange}
          onStlAsciiChange={onStlAsciiChange}
        />
      </TooltipProvider>,
    );
    expect(screen.queryByTestId('param-capsule')).not.toBeInTheDocument();
  });
});
