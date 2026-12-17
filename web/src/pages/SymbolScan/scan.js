export function matches(row, group, days, side = 0) {
  const recent = event => event?.age != null && event.age < days && (!side || event.side === side);
  switch (group) {
    case 'all': return !side || row.macd.side === side || row.ma.side === side;
    case 'macd': return recent(row.macd);
    case 'ma': return recent(row.ma);
    case 'both': return recent(row.ma) && recent(row.macd) && row.ma.side === row.macd.side;
    case 'channel': return recent(row.channel);
    case 'hour': return row.hour && [row.ma, row.macd].some(e => recent(e) && row.hour.side === e.side);
    default: return recent(row.ma) || recent(row.macd);
  }
}

export function age(row, group) {
  if (group === 'channel') return row.channel?.age ?? Infinity;
  if (group === 'macd' || group === 'ma') return row[group].age ?? Infinity;
  return Math.min(row.ma.age ?? Infinity, row.macd.age ?? Infinity);
}

export function dailyChart(row, palette) {
  const bars = row.chart;
  const line = (name, key, color, index) => ({
    type: 'line', name, color, xAxisIndex: index, yAxisIndex: index,
    data: bars.map(b => b[key]), showSymbol: false, lineStyle: { width: 1.6 },
  });
  const marker = event => !bars.some(b => b.time === event.time) ? {} : {
    symbol: 'none', silent: true,
    data: [{ xAxis: event.time, label: { formatter: event.side > 0 ? '金叉' : '死叉', position: 'insideEndTop' },
      lineStyle: { color: event.side > 0 ? palette.up : palette.down } }],
  };
  return {
    animation: false, legend: { top: 0, selectedMode: false },
    grid: [{ left: 12, right: 62, top: 52, height: 208 }, { left: 12, right: 62, top: 291, height: 98 }],
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    tooltip: { trigger: 'axis', confine: true, axisPointer: { type: 'cross' } },
    xAxis: [0,1].map(i => ({ gridIndex: i, type: 'category', data: bars.map(b => b.time),
      axisLabel: { show: i === 1, formatter: t => t.slice(5) } })),
    yAxis: [0,1].map(i => ({ gridIndex: i, scale: true, position: 'right', type: 'value', splitNumber: i ? 3 : 5 })),
    dataZoom: [{ type: 'inside', xAxisIndex: [0,1] }, { type: 'slider', xAxisIndex: [0,1], height: 20, bottom: 5 }],
    series: [
      { name: '日线', type: 'candlestick', data: bars.map(b => [b.open,b.close,b.low,b.high]),
        itemStyle: { color: palette.up, borderColor: palette.up, color0: palette.down, borderColor0: palette.down },
        markLine: marker(row.ma) },
      line('MA20','fast','#db981f',0), line('MA55','slow',palette.brand,0),
      { name: 'MACD', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, markLine: marker(row.macd),
        data: bars.map(b => ({ value: +(2*(b.dif-b.dea)).toFixed(4),
          itemStyle: { color: b.dif >= b.dea ? palette.up : palette.down } })) },
      line('DIF','dif','#db981f',1), line('DEA','dea',palette.brand,1),
    ],
  };
}
