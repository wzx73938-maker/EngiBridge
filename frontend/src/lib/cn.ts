import { clsx, type ClassValue } from 'clsx';
import { extendTailwindMerge } from 'tailwind-merge';

const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      text: ['eb-caption', 'eb-ui', 'eb-body', 'eb-title', 'eb-panel', 'eb-hero', 'eb-display'],
      radius: ['eb-xs', 'eb-sm', 'eb-md', 'eb-lg', 'eb-xl', 'eb-full'],
    },
  },
});

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
