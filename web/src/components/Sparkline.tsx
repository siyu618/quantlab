import { useMemo } from 'react';
import { useAppState } from '../state/AppState';

export function Sparkline({ values, width = 84, height = 26, positive }: { values: (number | null)[]; width?: number; height?: number; positive?: boolean }) {
  const { resolvedTheme } = useAppState();
  const pts = values.filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
  const path = useMemo(() => {
    if (pts.length < 2) return null;
    const min = Math.min(...pts);
    const max = Math.max(...pts);
    const span = max - min || 1;
    return pts.map((v, i) => `${i === 0 ? 'M' : 'L'}${(i / (pts.length - 1)) * (width - 2) + 1},${height - 2 - ((v - min) / span) * (height - 4)}`).join(' ');
  }, [pts, width, height]);
  if (!path) return <span className="text-[11px] text-muted">—</span>;
  const up = positive ?? (pts[pts.length - 1] >= pts[0]);
  const color = up ? (resolvedTheme === 'dark' ? '#f87171' : '#b91c1c') : (resolvedTheme === 'dark' ? '#34d399' : '#15803d');
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="sparkline" className="overflow-visible">
      <path d={path} fill="none" stroke="var(--spark-color, currentColor)" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" style={{ color }} />
    </svg>
  );
}
