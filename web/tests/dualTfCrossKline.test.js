import test from 'node:test';
import assert from 'node:assert/strict';
import * as echarts from 'echarts';
import { buildCrossKlineOption } from '../src/pages/DualTfCrossBacktest/klineOptions.js';
import { getChartPalette } from '../src/utils/chartTheme.js';

const params = { fast_ma: 20, slow_ma: 55, trend_ma: 144 };
const palette = getChartPalette(false);
const candles = minutes => ({
  dates: Array.from({ length: 90 }, (_, i) =>
    new Date(Date.UTC(2026, 0, 1, 9) + i * minutes * 60000).toISOString().slice(0, 16).replace('T', ' ')),
  values: Array.from({ length: 90 }, () => [100, 101.5, 95, 105]),
});

test('both charts use the same fill price with their own candle and keep a gap fill on the next bar', () => {
  const h60 = candles(60);
  const m15 = candles(15);
  const trade = {
    id: 1, direction: 'LONG', entry_price: 101.5, exit_price: 96, stop_price: 97,
    entry_time: m15.dates[49], exit_time: m15.dates[49],
    entry_h60_idx: 13, exit_h60_idx: 13, entry_m15_idx: 49, exit_m15_idx: 50,
  };
  const selected = { trades: [trade], selectedTrade: trade, focus: 'entry', palette };
  const hour = buildCrossKlineOption(h60, params, { ...selected, minutes: 60 });
  const quarter = buildCrossKlineOption(m15, params, { ...selected, minutes: 15 });

  assert.deepEqual(hour.series[0].markPoint.data.map(point => point.coord), [[h60.dates[13], 101.5], [h60.dates[13], 96]]);
  assert.deepEqual(quarter.series[0].markPoint.data.map(point => point.coord), [[m15.dates[49], 101.5], [m15.dates[50], 96]]);
  assert.equal(quarter.series[0].markPoint.data[0].value, '开多 101.5');
  assert.equal(quarter.series[0].markPoint.data[1].value, '平多 96');
  assert.equal(quarter.dataZoom[0].startValue, 25);
  const exit = buildCrossKlineOption(m15, params, { ...selected, minutes: 15, focus: 'exit' });
  assert.equal(exit.dataZoom[0].startValue, 26);
  assert.equal(exit.series[0].markLine, undefined);
});

test('an open trade with no completed hour stays visible on 15m with no fictitious exit marker', () => {
  const trade = { id: 1, direction: 'SHORT', entry_price: 101.5, stop_price: 104,
    entry_time: '2026-01-02 07:15', entry_h60_idx: null, entry_m15_idx: 89 };
  const selected = { trades: [trade], selectedTrade: trade, focus: 'entry', palette };
  const hour = buildCrossKlineOption(candles(60), params, { ...selected, minutes: 60 });
  const quarter = buildCrossKlineOption(candles(15), params, { ...selected, minutes: 15 });
  assert.equal(hour.series[0].markPoint.data.length, 0);
  assert.equal(quarter.series[0].markPoint.data.length, 1);

  const chart = echarts.init(null, null, { renderer: 'svg', ssr: true, width: 650, height: 385 });
  try {
    chart.setOption(quarter);
    assert.match(chart.renderToSVGString(), /开空 101\.5/);
  } finally {
    chart.dispose();
  }
});
