import test from 'node:test';
import assert from 'node:assert/strict';
import {addTrade,sessionTrade,saveRequest} from '../src/utils/watchSession.js';

const entry={id:'a',symbol:'JM2705',price:1512.5,side:-1,lots:1,entry_time:'09:59'};
const outcome={multiplier:60,exit:{price:1471.5,time:'10:05'},last:1500,bars:[[1]],updated:'11:15'};
const snapshot={bars:[['09:00'],['10:00']],hour_ends:['08:00','10:00','11:15'],updated:'11:15',confirmed:'11:15'};
test('review reloads older entries, missing hours and unconfirmed exits',()=>{
  for(const change of [{bars:[['10:00']]},{bars:[]},{confirmed:'10:00'},{updated:'11:30'}]){
    assert.equal(sessionTrade(entry,outcome,{...snapshot,...change}).snapshot,null);
  }
});
test('ordinary and practice entries retain separate snapshots, newest first',()=>{
  const first=sessionTrade(entry,outcome,snapshot);
  const next=sessionTrade({...entry,id:'b',side:1,lots:2},{...outcome,exit:null},snapshot,{name:'练习'});
  const rows=addTrade(addTrade([],first),next);
  assert.deepEqual(rows.map(r=>r.pnl),[-1500,2460]);
  assert.deepEqual(rows.map(r=>r.books),[['练习'],[]]);
  assert.equal(rows[1].snapshot,snapshot);
  assert.equal(rows[1].outcome.bars,undefined);
  assert.ok(outcome.bars);
  assert.equal(addTrade(rows,first),rows);
});
test('retries reuse a request only for the same trade and destination',()=>{
  let n=0;
  const requests=new Map();
  const request=(key,id)=>saveRequest(requests,{entry,key},{id},()=>++n).request_id;
  assert.deepEqual([request('a',1),request('a',1),request('b',1),request('a',2)],[1,1,2,3]);
});
