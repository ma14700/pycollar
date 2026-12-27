// ECharts candles are [open, close, low, high]. Never seed from the zoom window.
export function wilderAtr(bars, period = 14) {
  let previous = null, count = 0, sum = 0, atr = null;
  return bars.map(bar => {
    const [, close, low, high] = bar?.value ?? bar ?? [];
    if (![close, low, high].every(Number.isFinite) || high < low) {
      previous = atr = null;
      count = sum = 0;
      return null;
    }
    const tr = Math.max(high, previous ?? high) - Math.min(low, previous ?? low);
    previous = close;
    if (count < period) {
      sum += tr;
      if (++count === period) atr = sum / period;
    } else {
      atr += (tr - atr) / period;
    }
    return atr;
  });
}

const list = value => Array.isArray(value) ? value : [value];

export function withAtrPanel(option, stored) {
  const candle = option?.series?.find?.(s => s.type === 'candlestick');
  if (!candle?.data?.length || option.series.some(s => s.id === 'wilder-atr')) return option;
  const period = Number.isInteger(stored?.period) && stored.period > 0 ? stored.period : 14;
  const values = stored?.values?.length === candle.data.length
    ? stored.values : wilderAtr(candle.data, period);
  const name = 'ATR(' + period + ')';
  const color = '#129fa8';
  const grid = list(option.grid).map(g => ({ ...g }));
  const xAxis = [...list(option.xAxis)];
  const yAxis = [...list(option.yAxis)];
  const index = grid.length;
  const last = grid.at(-1);
  const dates = xAxis.at(-1);
  // Keep original series/axis indices intact, including the optional equity panel.
  const equity = index === 3;
  const slider = option.dataZoom?.find(z => z.type === 'slider');
  const bottom = last.bottom ?? (slider?.top ? '10%' : slider ? 52 : 32);
  Object.assign(grid[0], { height: 'auto', bottom: index === 1 ? '43%' : equity ? '55%' : '52%' });
  if (index > 1) Object.assign(grid[1], { top: equity ? '51%' : '55%', height: equity ? '11%' : '12%', bottom: 'auto' });
  if (!equity) {
    xAxis[index - 1] = { ...dates, axisLabel: { show: false }, axisTick: { show: false } };
  }
  grid.push({ left: last.left, right: last.right, containLabel: last.containLabel,
    top: index === 1 ? '64%' : equity ? '68%' : '74%',
    ...(equity ? { height: '9%' } : { bottom }) });
  xAxis.push({ ...(equity ? xAxis[0] : dates), gridIndex: index });
  // An overlay can have its own y axis on the price grid.
  const axis = yAxis.find(a=>a.gridIndex===index-1) ?? yAxis.at(-1);
  const atrAxisIndex = yAxis.length;
  yAxis.push({ type: 'value', scale: true, gridIndex: index, position: axis.position,
    splitNumber: 2, splitLine: axis.splitLine, name, nameGap: 6,
    nameTextStyle: { fontSize: 11, color, align: axis.position === 'right' ? 'right' : 'left' },
    axisLabel: { color: axis.axisLabel?.color, fontSize: 10, hideOverlap: true } });
  const legend = option.legend?.data
    ? { ...option.legend, type: 'scroll', data: [...option.legend.data, name] } : option.legend;
  return {
    ...option, grid, xAxis, yAxis, legend,
    axisPointer: { ...option.axisPointer, link: [{ xAxisIndex: 'all' }] },
    dataZoom: option.dataZoom?.map(z => ({ ...z, xAxisIndex: xAxis.map((_, i) => i) })),
    series: [...option.series, {
      id: 'wilder-atr', type: 'line', name, xAxisIndex: index, yAxisIndex: atrAxisIndex,
      data: values.map(v => Number.isFinite(v) ? Number(v.toFixed(5)) : null),
      showSymbol: false, connectNulls: false, lineStyle: { color, width: 1.6 }, itemStyle: { color },
    }],
  };
}
