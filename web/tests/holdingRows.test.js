import test from 'node:test';
import assert from 'node:assert/strict';
import {holdingRows,loadHoldings} from '../src/utils/holdingRows.js';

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
test('closing the modal stops the replay queue and ignores late results',async()=>{
  const c=new AbortController();
  let started=0;
  await loadHoldings(entries,c.signal,async()=>{started++;await Promise.resolve();c.abort();return {data:{}}},()=>assert.fail());
  assert.equal(started,2);
});
