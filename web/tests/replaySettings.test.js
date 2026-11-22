import test from 'node:test';
import assert from 'node:assert/strict';
import {replayRequestSelection} from '../src/utils/replaySettings.js';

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
