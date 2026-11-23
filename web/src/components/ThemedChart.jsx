import React, { useEffect, useMemo, useRef } from 'react';
import ReactECharts from 'echarts-for-react';
import { useTheme } from '../context/ThemeContext';
import { withChartTheme } from '../utils/chartTheme';

export default function ThemedChart({
  option,
  style,
  height = 320,
  renderer = 'canvas',
  notMerge = true,
  onEvents,
  chartKey,
  ...rest
}) {
  const { isDark } = useTheme();
  const ref = useRef(null);
  const themedOption = useMemo(() => withChartTheme(option, isDark), [option, isDark]);

  useEffect(() => {
    const instance = ref.current?.getEchartsInstance?.();
    if (!instance) return;
    const dom = instance.getDom();
    if (!dom || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => {
      if (!instance.isDisposed()) instance.resize();
    });
    observer.observe(dom);
    return () => observer.disconnect();
  }, [chartKey]);

  return (
    <ReactECharts
      key={chartKey}
      ref={ref}
      option={themedOption}
      notMerge={notMerge}
      onEvents={onEvents}
      opts={{ renderer }}
      style={{ width: '100%', height, ...style }}
      {...rest}
    />
  );
}
