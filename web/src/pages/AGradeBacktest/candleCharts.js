import { buildKlineIndicatorPanels } from '../../utils/klineIndicators';

const MA20 = '#e5a637';
const MA55 = '#6c86df';
const MA144 = '#bf5f9c';
const DKX = '#9333ea';
const MADKX = '#0891b2';

function indicator(name, data, color, type = 'solid') {
  return {
    name, data, type: 'line', showSymbol: false, connectNulls: false,
    lineStyle: { width: 1.5, color, type }, itemStyle: { color },
  };
}

function candlesticks(name, data, palette) {
  return {
    name, data, type: 'candlestick',
    itemStyle: { color: palette.up, color0: palette.down, borderColor: palette.up, borderColor0: palette.down },
  };
}

function candleTooltip(params) {
  if (!params?.length) return '';
  const format = (value) => Number.isFinite(value) ? value.toFixed(2) : '—';
  return [`<strong>${params[0].axisValue}</strong>`, ...params.map(({ marker, seriesName, seriesType, value }) => {
    if (seriesType === 'candlestick' && Array.isArray(value)) {
      const [open, close, low, high] = value.slice(-4);
      return `开 ${format(open)}　高 ${format(high)}<br/>低 ${format(low)}　收 ${format(close)}`;
    }
    return `${marker ?? ''} ${seriesName} ${format(value)}`;
  })].join('<br/>');
}

function baseOption(series, xAxisIndex, startValue, endValue) {
  const range = { xAxisIndex, startValue, endValue };
  return {
    animation: false,
    legend: { type: 'scroll', top: 5, data: series.map(({ name }) => name) },
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, formatter: candleTooltip, confine: true },
    dataZoom: [{ ...range, type: 'inside' }, { ...range, type: 'slider', height: 18, bottom: 5 }],
    series,
  };
}

export function dailyCandleOption(daily, hourly, trade, palette) {
  if (!daily?.dates?.length) return null;
  const { dates, values, ma20, ma55, ma144, dkx, madkx } = daily;
  const tradingDay = (index, time) => hourly?.trading_dates?.[index] ?? time?.slice(0, 10);
  const entryDay = tradingDay(trade?.entry_bar_index, trade?.entry_time);
  const exitDay = tradingDay(trade?.exit_bar_index, trade?.exit_time);
  const last = dates.length - 1;
  const focusIndex = (day) => {
    const index = dates.findIndex((date) => date >= day);
    return index === -1 ? last : index;
  };
  const start = entryDay ? Math.max(0, focusIndex(entryDay) - 12) : 0;
  const end = entryDay ? Math.min(last, focusIndex(exitDay ?? entryDay) + 12) : last;
  const exitLabel = trade?.reason === 'OPEN' ? '估值' : '出场';
  const markers = entryDay === exitDay ? [[entryDay, `进场 / ${exitLabel}`, palette.brand]] : [
    [entryDay, '进场', palette.brand], [exitDay, exitLabel, '#be841e'],
  ];
  const markLine = markers.filter(([day]) => dates.includes(day)).map(([day, name, color]) => ({
    name, xAxis: day, lineStyle: { color }, label: { color },
  }));
  const series = [
    {
      ...candlesticks('日 K', values, palette),
      markLine: { data: markLine, silent: true, symbol: 'none', label: { formatter: '{b}', position: 'insideEndTop' } },
    },
    indicator('MA20', ma20, MA20),
    indicator('MA55', ma55, MA55),
    indicator('MA144', ma144, MA144),
    indicator('DKX', dkx, DKX),
    indicator('MADKX', madkx, MADKX, 'dashed'),
  ];
  return {
    ...baseOption(series, [0], start, end),
    grid: { left: 58, right: 24, top: 38, bottom: 52 },
    xAxis: { type: 'category', data: dates, axisLabel: { hideOverlap: true } },
    yAxis: { type: 'value', scale: true, splitNumber: 4 },
  };
}

function tradePoints(dates, trades, focused, palette) {
  const visible = new Set(dates);
  return trades.flatMap((trade) => {
    const long = trade.direction === 'LONG';
    const entryTime = dates[trade.entry_bar_index] ?? trade.entry_time;
    const exitTime = dates[trade.exit_bar_index] ?? trade.exit_time?.replace(' (持仓中)', '');
    return [
      {
        name: `#${trade.id}进场`, coord: [entryTime, trade.entry_price], value: `#${trade.id} ${long ? '多' : '空'}`,
        symbolSize: focused ? 40 : 17, itemStyle: { color: long ? palette.up : palette.down },
        label: { show: focused, fontSize: 10, color: '#fff', fontWeight: 600 },
      },
      {
        name: `#${trade.id}${trade.reason === 'OPEN' ? '估值' : '出场'}`, coord: [exitTime, trade.exit_price],
        value: `${trade.r_mult > 0 ? '+' : ''}${Number(trade.r_mult.toFixed(2))}R`, symbolSize: focused ? 36 : 15,
        itemStyle: { color: trade.r_mult > 0 ? '#be841e' : trade.r_mult < 0 ? '#64748b' : palette.brand },
        label: { show: focused, fontSize: 10, color: '#fff' },
      },
    ].filter(({ coord: [time, price] }) => visible.has(time) && Number.isFinite(price));
  });
}

function hourlyTradeLevels(trade, palette) {
  if (!trade) return undefined;
  const levels = [
    ['进场', trade.entry_price, palette.brand, 'solid', 'insideEndTop'],
    ['止损', trade.init_stop, palette.up, 'dashed', 'insideEndBottom'],
    ['止盈', trade.target_price, palette.down, 'dashed', 'insideEndTop'],
    ['保本', trade.be_price, '#be841e', 'dotted', 'insideStartTop'],
    ['减半', trade.partial_price, '#be841e', 'dashed', 'insideStartTop'],
  ];
  return {
    symbol: 'none', silent: true,
    data: levels.filter(([, value]) => Number.isFinite(value)).map(([name, value, color, type, position]) => ({
      name, yAxis: value, lineStyle: { color, type },
      label: { formatter: '{b} {c}', color, position, fontSize: 10 },
    })),
  };
}

export function hourlyCandleOption(kline, trades, trade, palette) {
  if (!kline?.dates?.length) return null;
  const { dates, values, ma20, ma55, dif, dea, hist } = kline;
  const last = dates.length - 1;
  const start = trade ? Math.max(0, (trade.entry_bar_index ?? 0) - 24) : 0;
  const end = trade ? Math.min(last, (trade.exit_bar_index ?? trade.entry_bar_index ?? 0) + 28) : last;
  const entryTime = dates[trade?.entry_bar_index] ?? trade?.entry_time;
  const exitTime = dates[trade?.exit_bar_index] ?? trade?.exit_time?.replace(' (持仓中)', '');
  const markArea = trade && dates.includes(entryTime) && dates.includes(exitTime) ? {
    silent: true,
    itemStyle: { color: trade.direction === 'LONG' ? 'rgba(239, 83, 80, 0.08)' : 'rgba(38, 166, 154, 0.08)' },
    data: [[{ xAxis: entryTime }, { xAxis: exitTime }]],
  } : undefined;
  const panels = buildKlineIndicatorPanels({ dates, values, macd: { dif, dea, hist } });
  const series = [
    {
      ...candlesticks('60 分钟 K', values, palette),
      markPoint: { data: tradePoints(dates, trade ? [trade] : trades, Boolean(trade), palette) },
      markLine: hourlyTradeLevels(trade, palette), markArea,
    },
    indicator('MA20', ma20, MA20), indicator('MA55', ma55, MA55), ...panels.series,
  ];
  return {
    ...baseOption(series, panels.axisIndices, start, end),
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [{ left: 58, right: 24, top: 38, height: '53%' }, { left: 58, right: 24, top: '71%', bottom: 54 }],
    xAxis: panels.xAxis.map((axis, index) => ({
      ...axis, boundaryGap: true, axisLabel: { show: index === 1, hideOverlap: true, formatter: value => value.slice(5, 16) },
    })),
    yAxis: panels.yAxis.map((axis, index) => ({ ...axis, name: index === 1 ? 'MACD' : '', splitArea: { show: false } })),
  };
}
