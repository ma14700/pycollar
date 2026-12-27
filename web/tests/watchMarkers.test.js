import test from 'node:test';
import assert from 'node:assert/strict';
import {watchMarkers} from '../src/utils/watchMarkers.js';

const times=['2026-07-09 21:00','2026-07-09 22:00','2026-07-20 21:00','2026-07-20 22:00','2026-07-21 11:15','2026-07-21 14:15'];
const result={trail_activate_pct:3,events:[
  {action:'达到3% · 启动结构跟踪',time:times[1],price:1484},
  {action:'结构止盈 · 下根生效',time:times[1],price:1512.5},
  {action:'结构止盈 · 下根生效',time:times[3],price:1471.5},
],exit:{time:'2026-07-21 14:00',price:1471.5,reason:'结构止盈'}};

test('legacy practice data merges activation with first stop and separates exit',()=>{
  const marks=watchMarkers(times,result);
  assert.deepEqual(marks.map(m=>[m.kind,m.index,m.price]),[['start',0,1512.5],['last',2,1471.5],['exit',4,1471.5]]);
  assert.match(marks[0].label,/首次移损/);
  assert.match(marks[0].label,/触发价 1484.*\n首次移损 1512.5/);
  assert.deepEqual(watchMarkers(times,null),[]);
});
test('JM2705 activation is separate from the actual stop and later adjustment',()=>{
  const events=[{kind:'activation',action:'',bar_time:times[0],price:1467},
    {kind:'trail',action:'',bar_time:times[2],source_time:times[2],price:1471.5}];
  const stops=[[times[0],1512.5],[times[2],1512.5],[times[3],1471.5]];
  const marks=watchMarkers(times,{...result,events,stops});
  assert.match(marks[0].label,/触发价 1467\n保护不变 1512.5/);
  assert.match(marks[1].label,/首次移损 1512.5 → 1471.5（下根生效）/);
  assert.equal(marks[2].label,'离场 1471.5');
});
test('a qualifying candle can precede activation, and no later price advance is required',()=>{
  const events=[{kind:'activation',action:'',bar_time:times[2],price:1484},
    {kind:'trail',action:'',bar_time:times[2],source_time:times[0],price:1512.5}];
  const marks=watchMarkers(times,{...result,events,exit:null});
  assert.deepEqual(marks.map(m=>m.index),[2,0]);
  assert.equal(watchMarkers(times,{events:events.slice(0,1),trail_activate_pct:3}).length,1);
});
