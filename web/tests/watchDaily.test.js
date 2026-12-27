import test from 'node:test';
import assert from 'node:assert/strict';
import {watchDaily} from '../src/utils/watchDaily.js';

const info={
  warmup:[[99,100,98,101]],
  trading_dates:['2026-09-11','2026-09-14','2026-09-14','2026-09-14','2026-09-15'],
  hour_ends:['2026-09-11 15:00','2026-09-11 22:00','2026-09-11 23:00','2026-09-14 10:00','2026-09-15 10:00'],
  bars:[['2026-09-11 21:00',102,103,100,105],['2026-09-11 22:00',103,105,101,106],
    ['2026-09-14 09:00',99,120,85,125],['2026-09-15 09:00',125,200,1,220]]
};
test('daily at selected open includes previous night but no later high low or close',()=>{
  const d=watchDaily(info,'2026-09-14 09:00',true);
  assert.deepEqual(d.candles,[[99,100,98,101],[102,99,99,106]]);
  assert.deepEqual(d.dates,['2026-09-11','2026-09-14']);
  assert.deepEqual(d.ma(2),[null,99.5]);
  const changed=structuredClone(info);
  changed.bars[2].splice(2,3,999,1,1000);
  assert.deepEqual(d.hist,watchDaily(changed,'2026-09-14 09:00',true).hist);
});
test('scrolling includes only observed closes and can go backwards',()=>{
  const d=watchDaily(info,'2026-09-14 09:00');
  assert.deepEqual(d.candles.at(-1),[102,120,85,125]);
  assert.equal(d.asOf,'2026-09-14 10:00');
  assert.deepEqual(watchDaily(info,'2026-09-11 21:00').candles.at(-1),[102,103,100,105]);
});
