import test from 'node:test';
import assert from 'node:assert/strict';
import {fields,fingerprint,syncAction} from '../src/utils/holdingSync.js';

const a=[{id:'1',symbol:'SA2705',price:1000}];
const b=[{...a[0],price:1001}];
const project={saved_at:'2026-12-28',holdings:b};

test('first use and unchanged browser follow the pulled project',()=>{
  assert.equal(syncAction([],project,null,true),'restore');
  assert.equal(syncAction(a,project,fingerprint(a),false),'restore');
  assert.equal(syncAction(b,project,null,false),'same');
  assert.equal(syncAction(a,{...project,holdings:[]},fingerprint(a),false),'restore');
});

test('local edits and intentional empty lists survive conflicts',()=>{
  assert.equal(syncAction(a,project,null,false),'conflict');
  assert.equal(syncAction([],project,fingerprint(a),false),'conflict');
  assert.equal(syncAction([],project,fingerprint(b),false),'local');
  assert.equal(syncAction(b,{saved_at:null,holdings:[]},null,false),'local');
  assert.deepEqual(fields([{...a[0],account:'secret'}]),fields(a));
});

test('entry reasons sync and empty reasons keep legacy fingerprints',()=>{
  const noted=[{...a[0],entry_reason:'均线金叉'}];
  assert.equal(fields(noted)[0].entry_reason,'均线金叉');
  assert.notEqual(fingerprint(noted),fingerprint(a));
  assert.equal(fingerprint([{...a[0],entry_reason:''}]),fingerprint(a));
});
