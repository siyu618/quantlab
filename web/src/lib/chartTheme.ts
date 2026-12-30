import { useMemo } from 'react';
import { useAppState } from '../state/AppState';

export interface ChartTheme {
  grid: string;
  text: string;
  axis: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipText: string;
  up: string;
  down: string;
  brand: string;
  surface: string;
  palette: string[];
}

function cssVar(name: string, fallback: string): string {
  if (typeof window === 'undefined') return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

function rgbTriplet(name: string, fallback: string): string {
  const raw = cssVar(name, '');
  if (!raw) return fallback;
  const parts = raw.split(/\s+/).map((x) => Number(x));
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return raw;
  return `rgb(${parts[0]}, ${parts[1]}, ${parts[2]})`;
}

export function useChartTheme(): ChartTheme {
  const { resolvedTheme, colorConvention, chartPalette } = useAppState();
  return useMemo<ChartTheme>(() => ({
    grid: cssVar('--chart-grid', resolvedTheme === 'dark' ? '#1e293b' : '#e5e7eb'),
    text: cssVar('--chart-text', resolvedTheme === 'dark' ? '#94a3b8' : '#475569'),
    axis: cssVar('--chart-axis', resolvedTheme === 'dark' ? '#334155' : '#cbd5e1'),
    tooltipBg: cssVar('--chart-tooltip-bg', resolvedTheme === 'dark' ? '#0f172a' : '#ffffff'),
    tooltipBorder: cssVar('--chart-tooltip-border', resolvedTheme === 'dark' ? '#334155' : '#cbd5e1'),
    tooltipText: cssVar('--chart-tooltip-text', resolvedTheme === 'dark' ? '#e2e8f0' : '#0f172a'),
    up: rgbTriplet('--c-up', resolvedTheme === 'dark' ? '#f87171' : '#b91c1c'),
    down: rgbTriplet('--c-down', resolvedTheme === 'dark' ? '#34d399' : '#15803d'),
    brand: rgbTriplet('--c-brand', resolvedTheme === 'dark' ? '#60a5fa' : '#2563eb'),
    surface: rgbTriplet('--c-surface', resolvedTheme === 'dark' ? '#0f172a' : '#ffffff'),
    palette: chartPalette,
  }), [resolvedTheme, colorConvention, chartPalette]);
}

export function baseTooltip(theme: ChartTheme) {
  return {
    trigger: 'axis' as const,
    backgroundColor: theme.tooltipBg,
    borderColor: theme.tooltipBorder,
    borderWidth: 1,
    textStyle: { color: theme.tooltipText, fontSize: 12, fontFamily: 'Inter, PingFang SC, sans-serif' },
    axisPointer: { type: 'line' as const, lineStyle: { color: theme.axis, type: 'dashed' as const } },
    extraCssText: 'box-shadow: 0 4px 16px rgba(0,0,0,0.12); border-radius: 6px;',
  };
}

export function baseAxis(theme: ChartTheme) {
  return {
    axisLine: { lineStyle: { color: theme.axis } },
    axisTick: { show: false },
    axisLabel: { color: theme.text, fontSize: 11, fontFamily: 'Inter, PingFang SC, sans-serif' },
    splitLine: { lineStyle: { color: theme.grid, type: 'solid' as const } },
  };
}
