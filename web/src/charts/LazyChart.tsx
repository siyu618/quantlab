import { Suspense, lazy } from 'react';
import type { ChartProps } from './Chart';

const Chart = lazy(() => import('./Chart'));

export default function LazyChart(props: ChartProps) {
  return (
    <Suspense
      fallback={
        <div className="flex items-center justify-center text-[12px] text-muted" style={{ height: typeof props.height === 'number' ? `${props.height}px` : props.height }}>
          <span className="skeleton w-full h-full" style={{ minHeight: 120 }} />
        </div>
      }
    >
      <Chart {...props} />
    </Suspense>
  );
}
