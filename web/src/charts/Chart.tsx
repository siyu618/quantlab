import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { BarChart, HeatmapChart, LineChart, ScatterChart, CandlestickChart } from 'echarts/charts';
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
  VisualMapComponent,
  TitleComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

echarts.use([
  LineChart, BarChart, HeatmapChart, ScatterChart, CandlestickChart,
  GridComponent, TooltipComponent, LegendComponent, DataZoomComponent,
  VisualMapComponent, MarkLineComponent, TitleComponent, CanvasRenderer,
]);

export interface ChartProps {
  option: any;
  height?: number | string;
  className?: string;
  onEvents?: Record<string, (params: any) => void>;
  ariaLabel?: string;
}

export default function Chart({ option, height = 280, className = '', onEvents, ariaLabel }: ChartProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const eventsRef = useRef(onEvents);
  eventsRef.current = onEvents;

  useEffect(() => {
    if (!ref.current) return;
    const chart = echarts.init(ref.current, undefined, { renderer: 'canvas' });
    chartRef.current = chart;
    const ro = new ResizeObserver(() => {
      try { chart.resize(); } catch { /* ignore */ }
    });
    ro.observe(ref.current);
    return () => {
      ro.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    try {
      chart.setOption(option, { notMerge: true });
    } catch {
      // ignore transient option errors
    }
  }, [option]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !onEvents) return;
    const entries = Object.entries(onEvents);
    entries.forEach(([evt, handler]) => chart.on(evt, handler));
    return () => {
      entries.forEach(([evt, handler]) => {
        try { chart.off(evt, handler); } catch { /* ignore */ }
      });
    };
  }, [onEvents]);

  return (
    <div
      ref={ref}
      role="img"
      aria-label={ariaLabel || 'chart'}
      className={className}
      style={{ width: '100%', height: typeof height === 'number' ? `${height}px` : height, minHeight: 120 }}
    />
  );
}
