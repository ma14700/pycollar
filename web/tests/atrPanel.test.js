import test from 'node:test';
import assert from 'node:assert/strict';
import { wilderAtr, withAtrPanel } from '../src/utils/atrPanel.js';

test('Wilder includes gaps, seeds from N ranges and restarts after invalid data', () => {
  const bars = [[10,11,9,11], [14,15,14,15], [13,12,12,13], [12,12,12,12]];
  assert.deepEqual(wilderAtr([...bars, null, ...bars], 2),
    [null,3,3,1.5,null,null,3,3,1.5]);
  assert.deepEqual(wilderAtr(bars, 1), [2,4,3,0]);
});

test('ATR preserves saved warmup, axis indices, zoom and original option', () => {
  const option = { grid: [{}, {}, {}], xAxis: [0,1,2].map(gridIndex => ({ gridIndex, data: ['a','b'] })),
    yAxis: [{},{},{}], dataZoom: [{type:'inside',start:40},{type:'slider'}],
    series:[{type:'candlestick',data:[[1,2,1,2],[2,3,2,3]]}] };
  const result = withAtrPanel(option, { period: 21, values: [5,6] });
  assert.equal(result.series.at(-1).name, 'ATR(21)');
  assert.deepEqual(result.series.at(-1).data, [5,6]);
  assert.equal(result.xAxis[3].gridIndex, 3);
  assert.equal(result.dataZoom[0].start, 40);
  for (const z of result.dataZoom) assert.deepEqual(z.xAxisIndex, [0,1,2,3]);
  assert.equal(option.grid.length, 3);
  assert.equal(withAtrPanel(result), result);
  const other = { series: [{ type:'pie' }] };
  assert.equal(withAtrPanel(other), other);
});
