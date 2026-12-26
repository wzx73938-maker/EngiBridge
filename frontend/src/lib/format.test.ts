import { describe, expect, it } from 'vitest';
import { cn } from './cn';
import { formatBytes, middleEllipsis } from './format';
import { MAX_STAGGER_ITEMS, springLayout, springSnappy, staggerChildren, staggerDelay } from './motion';

describe('formatBytes', () => {
  it('formats bytes with a space between value and unit', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1024)).toBe('1.0 KB');
    expect(formatBytes(1536)).toBe('1.5 KB');
    expect(formatBytes(12.4 * 1024 * 1024)).toBe('12.4 MB');
    expect(formatBytes(2.5 * 1024 * 1024 * 1024)).toBe('2.50 GB');
  });

  it('guards negative or non-finite numbers safely', () => {
    expect(formatBytes(-10)).toBe('0 B');
    expect(formatBytes(Number.NaN)).toBe('0 B');
    expect(formatBytes(Number.POSITIVE_INFINITY)).toBe('0 B');
  });
});

describe('middleEllipsis', () => {
  it('returns short names unchanged', () => {
    expect(middleEllipsis('bracket.step', 24)).toBe('bracket.step');
  });

  it('preserves file extension when truncating long filenames', () => {
    const result = middleEllipsis('turbine_blade_assembly_rev04_final_export.sldprt', 24);
    expect(result.length).toBeLessThanOrEqual(24);
    expect(result).toContain('…');
    expect(result.endsWith('.sldprt')).toBe(true);
    expect(result.startsWith('turbine')).toBe(true);
  });

  it('truncates long file paths while preserving the trailing filename and extension', () => {
    const fullPath =
      'C:\\Users\\Engineer\\Documents\\Projects\\AeroHousing\\CAD\\housing_main_v12.step';
    const result = middleEllipsis(fullPath, 36);
    expect(result.length).toBeLessThanOrEqual(36);
    expect(result).toContain('…');
    expect(result.endsWith('.step')).toBe(true);
  });

  it('truncates strings without extensions cleanly', () => {
    const result = middleEllipsis('very_long_identifier_without_extension', 16);
    expect(result.length).toBeLessThanOrEqual(16);
    expect(result).toContain('…');
  });
});

describe('cn', () => {
  it('merges conditional and conflicting Tailwind classes', () => {
    const isHidden = false;
    expect(cn('px-4 py-2', isHidden && 'hidden', 'px-6')).toBe('py-2 px-6');
  });
});

describe('motion presets', () => {
  it('matches the design-system spring and stagger constants', () => {
    expect(springSnappy).toEqual({ type: 'spring', stiffness: 420, damping: 32, mass: 0.8 });
    expect(springLayout).toEqual({ type: 'spring', stiffness: 300, damping: 30 });
    expect(staggerChildren).toBe(0.024);
    expect(staggerDelay(0)).toBe(0);
    expect(staggerDelay(3)).toBeCloseTo(0.072, 5);
    expect(staggerDelay(MAX_STAGGER_ITEMS + 5)).toBeCloseTo(MAX_STAGGER_ITEMS * staggerChildren, 5);
  });
});
