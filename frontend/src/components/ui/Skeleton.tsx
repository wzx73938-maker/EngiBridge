import { cn } from '@/lib/cn';

export type SkeletonProps = {
  className?: string;
};

export function Skeleton({ className }: SkeletonProps) {
  return (
    <div
      aria-hidden="true"
      className={cn('eb-shimmer rounded-eb-md border border-eb-line-1', className)}
    />
  );
}
