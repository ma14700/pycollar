import test from 'node:test';
import assert from 'node:assert/strict';
import { matches } from '../src/pages/SymbolScan/scan.js';

const row = { ma:{side:1,age:4}, macd:{side:-1,age:0}, hour:{side:1} };
test('latest bar is included and window excludes day five', () => {
  assert.ok(matches(row,'macd',1,-1));
  assert.ok(!matches(row,'ma',4));
  assert.ok(matches(row,'ma',5,1));
  assert.ok(!matches(row,'channel',5));
  assert.ok(!matches({...row,ma:{side:1, age:null}},'ma',5));
});
test('same direction requires agreement', () => {
  assert.ok(!matches(row,'both',5));
  assert.ok(matches({...row,macd:{side:1,age:1}},'both',5));
  assert.ok(matches(row,'hour',5,1));
  assert.ok(!matches(row,'hour',5,-1));
  assert.ok(!matches(row,'hour',1));
});
