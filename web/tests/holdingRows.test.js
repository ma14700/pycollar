import test from 'node:test';
import assert from 'node:assert/strict';
import {holdingPeriod,formatHoldingTime,contractLabel,holdingRows,holdingSummary,loadHoldings} from '../src/utils/holdingRows.js';

const entries=['JM2705','FU2703','A2701','MA2705'].map((symbol,id)=>({
  symbol,id,entry_time:'2026-07-01 21:00',strategy:'C1',price:100,side:id===0?-1:1,lots:2
}));
test('holding list keeps failed rows, calculates long and short results and filters',async()=>{
  const results=new Map();
  const load=async p=>{
    if(p.id===2)throw Error('unavailable');
    return {data:{stop:p.id===3?null:90,last:95,multiplier:10,exit:p.id===1?{price:110}:null,bars:[1]}};
  };
  await loadHoldings(entries,new AbortController().signal,load,(p,v)=>results.set(p,v));
  const rows=holdingRows(entries,results,'','全部');
  assert.deepEqual(rows.map(r=>r.status),['持有中','模拟离场','行情不足','待离场']);
  assert.deepEqual(rows.map(r=>r.pnl),[100,200,null,-100]);
  assert.equal(rows[0].outcome.bars,undefined);
  assert.equal(holdingRows(entries,results,' jm ','持有中').length,1);
  assert.equal(holdingRows(entries,results,'2026-07','模拟离场')[0].entry.id,1);
});
test('inconsistent fills request verification without a simulated exit or PnL',async()=>{
  const results=new Map();
  await loadHoldings(entries,new AbortController().signal,async()=>{
    throw {response:{status:409,data:{detail:'请核对时间'}}};
  },(entry,value)=>results.set(entry,value));
  const rows=holdingRows(entries,results,'','核对成交');
  assert.equal(rows.length,entries.length);
  assert.equal(rows[0].pnl,null);
  assert.equal(rows[0].error,'请核对时间');
});
test('closing the modal stops the replay queue and ignores late results',async()=>{
  const c=new AbortController();
  let started=0;
  await loadHoldings(entries,c.signal,async()=>{started++;await Promise.resolve();c.abort();return {data:{}}},()=>assert.fail());
  assert.equal(started,2);
});

test('contract names are searchable and totals follow filters, excluding missing quotes',()=>{
  const results=new Map([[entries[0],{outcome:{last:95,multiplier:10,stop:120}}],
    [entries[1],{outcome:{exit:{price:89},multiplier:10}}],[entries[2],{error:'行情不足'}]]);
  const select=q=>holdingRows(entries,results,q,'全部');
  assert.equal(contractLabel('jm2705'),'焦煤 jm2705');
  assert.equal(contractLabel('ZZ2705'),'ZZ2705');
  assert.deepEqual(holdingSummary(select('')),{count:2,floating:100,closed:-220,total:-120});
  assert.deepEqual(holdingSummary(select('燃油')),{count:1,floating:0,closed:-220,total:-220});
  assert.equal(holdingSummary(select('甲醇')).count,0);
});

test('reason search works even before quotes return',()=>{
  const list=[...entries,{...entries[0],entry_reason:'回踩 MA20'}];
  assert.equal(holdingRows(list,new Map(),'回踩 ma20','全部').length,1);
});

test('holding period counts real trading bars across breaks and stops at simulated exit',async()=>{
  const data={signal:'2026-07-01 15:00',confirmed:'2026-07-02 10:00',updated:'2026-07-02 10:10',
    bars:['2026-07-01 14:15','2026-07-01 21:00','2026-07-01 22:00','2026-07-02 09:00'].map(t=>[t])};
  assert.deepEqual(holdingPeriod(entries[0],data),{minutes:790,bars:4});
  assert.equal(formatHoldingTime(790),'13小时10分');
  assert.equal(formatHoldingTime(1440),'1天');
  assert.equal(formatHoldingTime(0),'0分');
  assert.equal(formatHoldingTime(undefined),'—');
  data.estimated_fill={start:'2026-07-01 21:15'};
  data.exit={time:'2026-07-01 22:05'};
  const results=new Map();
  await loadHoldings([entries[0]],new AbortController().signal,async()=>({data}),(k,v)=>results.set(k,v));
  assert.deepEqual(results.get(entries[0]).outcome.period,{minutes:50,bars:2});
  assert.equal(results.get(entries[0]).outcome.bars,undefined);
  data.exit.time='2026-07-01 21:15';
  assert.deepEqual(holdingPeriod(entries[0],data),{minutes:0,bars:1});
});
