import test from 'node:test';
import assert from 'node:assert/strict';
import { loadArchivePage, loadHistoryRecords } from '../src/utils/historyRecords.js';

test('one archive request carries paging and product-name aliases without pulling subsequent pages', async () => {
    const controller = new AbortController();
    const calls = [];
    const result = await loadArchivePage(async (...args) => { calls.push(args); return {data:{items:[{id:7}],total:80}}; },
        {query:'焦煤',page:2,limit:10,charts:false},controller.signal);
    assert.equal(calls.length,1);
    assert.equal(calls[0][0],'/api/backtest/archive');
    assert.deepEqual(calls[0][1].params.getAll('alias_symbols'),['JM']);
    assert.equal(calls[0][1].params.get('page'),'2');
    assert.equal(calls[0][1].params.get('charts'),'false');
    assert.equal(calls[0][1].signal,controller.signal);
    assert.equal(result.total,80);
});

test('history collects every summary page for global filtering and rankings', async () => {
  const cursors = [];
  const rows = await loadHistoryRecords(async (path, {params}) => {
    assert.equal(path, '/api/backtest/history');
    cursors.push(params.cursor);
    return {data: params.cursor === undefined ? {items: [{id: 3},{id: 2}], has_more: true, next_cursor: 2}
      : {items: [{id: 1}], has_more: false, next_cursor: null}};
  });
  assert.deepEqual(rows.map(row => row.id), [3,2,1]);
  assert.deepEqual(cursors, [undefined,2]);
});

test('history rejects broken cursors and stops on cancellation', async () => {
  await assert.rejects(loadHistoryRecords(async () => ({data: {items: [], has_more: true, next_cursor: null}})));
  const controller = new AbortController(); let calls = 0;
  await assert.rejects(loadHistoryRecords(async () => {
    calls++; controller.abort();
    return {data: {items: [{id: 2}], has_more: true, next_cursor: 2}};
  }, controller.signal));
  assert.equal(calls, 1);
});
