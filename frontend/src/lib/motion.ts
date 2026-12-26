/**
 * Authoritative Motion presets for EngiBridge (aligned with 20-ui-aesthetics.md).
 */
export const springSnappy = {
  type: 'spring',
  stiffness: 420,
  damping: 32,
  mass: 0.8,
} as const;

export const springLayout = {
  type: 'spring',
  stiffness: 300,
  damping: 30,
} as const;

export const staggerChildren = 0.024;
export const MAX_STAGGER_ITEMS = 8;

export function staggerDelay(index: number): number {
  const clamped = Math.max(0, Math.min(index, MAX_STAGGER_ITEMS));
  return clamped * staggerChildren;
}

export const reducedMotionTransition = {
  duration: 0.12,
} as const;
