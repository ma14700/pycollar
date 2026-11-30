import test from 'node:test';
import assert from 'node:assert/strict';
import {replayRequestSelection, restoreReplayCheckpoint} from '../src/utils/replaySettings.js';

test('restore keeps the saved position and stop, but refuses a different replay price or multiplier', () => {
    const market = {dates:['before','first','saved','later'], start_index:1, multiplier:10,
        ohlc:[[90,91],[100,101],[105,106],[110,111]]};
    const saved = {start_date:'first', current_time:'saved', current_price:106, multiplier:10,
        balance:1000, position:{size:2, stopPrice:102}, orders:[{price:101}]};
    const restored = restoreReplayCheckpoint(market, saved);
    assert.equal(restored.cursor, 2);
    assert.equal(restored.account.position.stopPrice, 102);
    assert.deepEqual(restored.account.orders, saved.orders);
    assert.throws(() => restoreReplayCheckpoint(market, {...saved, multiplier:500}));
    assert.throws(() => restoreReplayCheckpoint(market, {...saved, current_price:105}));
    assert.throws(() => restoreReplayCheckpoint(market, {...saved, period:'5'}));
    assert.equal(restoreReplayCheckpoint({...market, data_info:{period:'5'}}, {...saved, period:'5'}).cursor, 2);
});

test('specific contracts, main and weighted are distinct and do not reuse stale contract choices',()=>{
    const values={symbol:'JM0',contract_month:'2701',data_provider:'gm'};
    assert.deepEqual(replayRequestSelection(values),{symbol:'JM2701',data_source:'main'});
    assert.deepEqual(replayRequestSelection({...values,data_source_mode:'main'}),{symbol:'JM0',data_source:'main'});
    assert.deepEqual(replayRequestSelection({...values,data_source_mode:'weighted'}),{symbol:'JM0',data_source:'weighted'});
    assert.deepEqual(replayRequestSelection({symbol:'JM0'}),{symbol:'JM0',data_source:'main'});
    assert.throws(()=>replayRequestSelection({...values,data_provider:'akshare',data_source_mode:'weighted'}),/新浪/);
    assert.throws(()=>replayRequestSelection({...values,data_provider:'akshare'}),/具体合约/);
    assert.deepEqual(replayRequestSelection({...values,data_provider:'akshare',data_source_mode:'main'}),{symbol:'JM0',data_source:'main'});
});
