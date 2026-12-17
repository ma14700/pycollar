import { buildKlineIndicatorPanels } from '../../utils/klineIndicators.js';

const BAR_KEYS = {
  60: { entry: 'entry_h60_idx', exit: 'exit_h60_idx' },
  15: { entry: 'entry_m15_idx', exit: 'exit_m15_idx' },
};

function fillMarkers(trade, dates, keys, selected, palette) {
  const long = trade.direction === 'LONG';
  const fills = [
    { key: 'entry', text: long ? '开多' : '开空', symbol: 'triangle', rotate: long ? 0 : 180,
      color: long ? palette.up : palette.down, position: 'top' },
    { key: 'exit', text: long ? '平多' : '平空', symbol: 'diamond', rotate: 0,
      color: palette.brand, position: 'bottom' },
  ];
  return fills.flatMap(({ key, text, symbol, rotate, color, position }) => {
    const date = dates[trade[keys[key]]];
    if (!date) return [];
    const price = trade[`${key}_price`];
    return [{
      name: `#${trade.id} ${trade[`${key}_time`]}`,
      coord: [date, price],
      value: `${text} ${price}`,
      symbol,
      symbolRotate: rotate,
      symbolSize: selected ? 16 : 10,
      itemStyle: { color, borderColor: palette.surface, borderWidth: 1 },
      label: { show: selected, position, distance: 6, padding: [4, 6], borderRadius: 4,
        color: palette.textStrong, backgroundColor: palette.surface, borderColor: color, borderWidth: 1, fontWeight: 600 },
    }];
  });
}

export function buildCrossKlineOption(kline, params, { minutes, crossEvents = [], trades, selectedTrade, focus, palette }) {
  if (!kline?.dates?.length) return null;
  const { dates, values, ma_fast, ma_slow, ma_trend, dif, dea, hist } = kline;
  const keys = BAR_KEYS[minutes];
  const last = dates.length - 1;
  const center = selectedTrade?.[keys[focus]] ?? last;
  const start = selectedTrade ? Math.max(0, center - 24) : 0;
  const end = selectedTrade ? Math.min(last, center + 25) : last;

  const crossPoints = crossEvents.map(event => ({
    name: event.type === 'GOLDEN' ? '60m 金叉' : '60m 死叉',
    coord: [dates[event.bar_index], event.price],
    value: event.price,
    symbol: 'triangle',
    symbolRotate: event.type === 'GOLDEN' ? 0 : 180,
    symbolSize: 9,
    itemStyle: { color: event.type === 'GOLDEN' ? '#f59e0b' : '#38bdf8' },
    label: { show: false },
  }));
  const shownTrades = selectedTrade ? [selectedTrade] : trades;
  const points = [...crossPoints, ...shownTrades.flatMap(trade => fillMarkers(trade, dates, keys, Boolean(selectedTrade), palette))];

  const markLine = selectedTrade && focus === 'entry' ? {
    symbol: 'none',
    silent: true,
    data: [
      { name: '进场', yAxis: selectedTrade.entry_price, lineStyle: { color: palette.brand },
        label: { position: 'insideEndTop', formatter: '进场 {c}', fontSize: 10 } },
      { name: '初始止损', yAxis: selectedTrade.stop_price, lineStyle: { color: palette.down, type: 'dashed' },
        label: { position: 'insideEndBottom', formatter: '初始止损 {c}', fontSize: 10 } },
    ],
  } : undefined;

  const panels = buildKlineIndicatorPanels({ dates, values, macd: { dif, dea, hist } });
  const maLine = (name, data, color, type = 'solid') => ({
    name, data, type: 'line', showSymbol: false, connectNulls: false,
    lineStyle: { width: 1.5, color, type }, itemStyle: { color },
  });
  const series = [
    {
      name: `${minutes}m K 线`, data: values, type: 'candlestick',
      itemStyle: { color: palette.up, color0: palette.down, borderColor: palette.up, borderColor0: palette.down },
      markPoint: { data: points, tooltip: { trigger: 'item', formatter: '{b}<br/>{c}' } },
      markLine,
    },
    maLine(`MA${params.fast_ma}`, ma_fast, '#e5a637'),
    maLine(`MA${params.slow_ma}`, ma_slow, '#6c86df'),
    maLine(`MA${params.trend_ma}`, ma_trend, '#bf5f9c', 'dashed'),
    ...panels.series,
  ];

  return {
    animation: false,
    legend: { type: 'scroll', top: 4, data: series.map(s => s.name) },
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, confine: true },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    dataZoom: [
      { xAxisIndex: panels.axisIndices, startValue: start, endValue: end, type: 'inside' },
      { xAxisIndex: panels.axisIndices, startValue: start, endValue: end, type: 'slider', height: 18, bottom: 5 },
    ],
    grid: [
      { left: 55, right: 20, top: 37, height: '53%' },
      { left: 55, right: 20, top: '71%', bottom: 49 },
    ],
    xAxis: panels.xAxis.map((axis, idx) => ({
      ...axis, boundaryGap: true,
      axisLabel: { show: idx === 1, hideOverlap: true, formatter: value => value.slice(5) },
    })),
    yAxis: panels.yAxis.map((axis, idx) => ({ ...axis, name: idx === 1 ? 'MACD' : '', splitArea: { show: false } })),
    series,
  };
}
