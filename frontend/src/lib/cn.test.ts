import { expect, it } from 'vitest';
import { cn } from './cn';

it('keeps EngiBridge font size and text color independent', () => {
  expect(cn('text-eb-on-accent text-eb-caption', 'text-eb-body'))
    .toBe('text-eb-on-accent text-eb-body');
  expect(cn('text-eb-ui text-eb-text-3', 'text-eb-text-1'))
    .toBe('text-eb-ui text-eb-text-1');
});
