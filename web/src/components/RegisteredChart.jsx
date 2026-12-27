import React, { forwardRef, useMemo } from 'react';
import { withAtrPanel } from '../utils/atrPanel';
import ReactEChartsCore from 'echarts-for-react/esm/core';
import * as echarts from 'echarts/core';
import { LabelLayout } from 'echarts/features';
import { BarChart, CandlestickChart, LineChart, PieChart, ScatterChart } from 'echarts/charts';
import {
  DataZoomComponent, GraphicComponent, GridComponent, LegendComponent,
  MarkAreaComponent, MarkLineComponent, MarkPointComponent, TitleComponent, TooltipComponent,
} from 'echarts/components';
import { CanvasRenderer, SVGRenderer } from 'echarts/renderers';

echarts.use([
  LabelLayout,
  BarChart, CandlestickChart, LineChart, PieChart, ScatterChart,
  DataZoomComponent, GraphicComponent, GridComponent, LegendComponent,
  MarkAreaComponent, MarkLineComponent, MarkPointComponent, TitleComponent, TooltipComponent,
  CanvasRenderer, SVGRenderer,
]);

export default forwardRef(function RegisteredChart({ option, atr, ...props }, ref) {
  const rendered = useMemo(() => withAtrPanel(option, atr), [option, atr]);
  return <ReactEChartsCore {...props} option={rendered} ref={ref} echarts={echarts} />;
});
