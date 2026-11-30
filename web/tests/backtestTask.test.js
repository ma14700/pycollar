import test from 'node:test';
import assert from 'node:assert/strict';
import { createBacktestTask } from '../src/utils/backtestTask.js';

test('validation error arrays become readable text and the queue continues', async () => {
  const queue = createBacktestTask(async payload => {
    if (payload.symbol === 'bad') throw {response: {data: {detail: [{loc: ['body','initial_cash'], msg: 'must be positive'}]}}};
    return {metrics: {net_profit: 1}};
  });
  await queue.start({tasks: [{payload: {symbol: 'bad'}}, {payload: {symbol: 'good'}}]});
  const state = queue.getSnapshot();
  assert.equal(state.results.items[0].error, 'initial_cash：must be positive');
  assert.equal(state.results.summary.success, 1);
  assert.equal(state.loading, false);
});
import { buildBacktestSaveRequests } from '../src/utils/backtestSave.js';

const deferred = () => {
    let resolve, reject;
    const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
    return { promise, resolve, reject };
};
const task = symbol => ({ payload: { symbol, period: 'daily', data_provider: 'tqsdk',
    strategy_name: 'MA20MA144CrossExitLongShortStrategy', strategy_params: { fixed_size: 2 },
    start_date: '2025-12-01', end_date: '2026-04-23' }, symbolName: 'Example' });
const tick = () => new Promise(resolve => setImmediate(resolve));

test('a resumed batch registers the whole plan and keeps its snapshot ID for pending requests', async () => {
    const batchId = '50dba6bd-9f2b-4c61-9bfc-eebf529c2bb5';
    const queue = [task('JM2605'), task('JM2701')];
    const previous = {tasks:queue,batchId,items:[{symbol:'JM2605',success:true,data:{}}]};
    const calls = [];
    const store = createBacktestTask(async (payload,id) => { calls.push(['run',payload.symbol,id]); return {}; },
        Date.now, {load:async()=>previous,save:async()=>{}}, async (id,tasks)=>calls.push(['plan',id,tasks.map(t=>t.symbol)]));
    await store.resume();
    assert.deepEqual(calls,[['plan',batchId,['JM2605','JM2701']],['run','JM2701',batchId]]);
});

test('refresh recovers saved items and only sends the remaining requests', async () => {
    let saved = {tasks: [task('JM2605'), task('JM2701')], startedAt: 100,
        items: [{symbol:'JM2605', success:true, data:{metrics:{net_profit:12}}}]};
    const checkpoint = {load: async () => saved, save: async value => { saved = structuredClone(value); }};
    const seen = [];
    const request = async payload => { seen.push(payload.symbol); return {metrics:{net_profit:30}}; };
    const reopened = createBacktestTask(request, () => 200, checkpoint);
    await reopened.resume();
    assert.deepEqual(seen, ['JM2701']);
    assert.equal(reopened.getSnapshot().activeRun.startedAt, 100);
    assert.equal(reopened.getSnapshot().results.items[0].data.metrics.net_profit, 12);
    const secondRefresh = createBacktestTask(request, () => 300, checkpoint);
    const transitions = [];
    secondRefresh.subscribe(() => transitions.push(secondRefresh.getSnapshot().loading));
    await secondRefresh.resume();
    assert.deepEqual(seen, ['JM2701']);
    assert.equal(secondRefresh.getSnapshot().results.items[1].data.metrics.net_profit, 30);
    assert.equal(secondRefresh.getSnapshot().activeRun.finishedAt, 200);
    assert.equal(secondRefresh.getSnapshot().activeRun.restored, true);
    assert.deepEqual(transitions, [false]);
});

test('single request survives route unsubscribe and is available when the route subscribes again', async () => {
    const response = deferred();
    let calls = 0, updates = 0;
    const store = createBacktestTask(() => { calls++; return response.promise; }, () => 1000);
    const leavePage = store.subscribe(() => updates++);
    const running = store.start({ tasks: [task('JM2605')], strategy: 'test', period: 'daily' });
    await tick();
    leavePage();
    const beforeLeaving = updates;
    response.resolve({ metrics: { net_profit: 12 }, trades: [{ action: 'reverse' }] });
    await running;
    assert.equal(updates, beforeLeaving);
    const returned = store.getSnapshot();
    const stop = store.subscribe(() => {});
    assert.equal(returned.loading, false);
    assert.equal(returned.activeRun.completed, 1);
    assert.equal(returned.activeRun.status, 'completed');
    assert.equal(returned.results.metrics.net_profit, 12);
    assert.deepEqual(returned.results.trades, [{ action: 'reverse' }]);
    assert.equal(returned.results.backtest_request.symbol, 'JM2605');
    assert.equal(calls, 1);
    stop();
});

test('returning during the request preserves start time and cannot start a duplicate run', async () => {
    const response = deferred();
    let calls = 0, clock = 1000;
    const store = createBacktestTask(() => { calls++; return response.promise; }, () => clock);
    const first = store.start({ tasks: [task('JM2605')] });
    await tick();
    clock = 4000;
    const backOnPage = store.subscribe(() => {});
    const duplicate = store.start({ tasks: [task('RB2605')] });
    assert.equal(first, duplicate);
    assert.equal(store.getSnapshot().loading, true);
    assert.equal(store.getSnapshot().activeRun.startedAt, 1000);
    assert.equal(store.getSnapshot().activeRun.symbol, 'JM2605');
    response.resolve({});
    await duplicate;
    assert.equal(calls, 1);
    assert.equal(store.getSnapshot().activeRun.finishedAt, 4000);
    backOnPage();
});

test('batch queue advances while away, continues failures and preserves every target request', async () => {
    const responses = [deferred(), deferred(), deferred()];
    const calls = [];
    const store = createBacktestTask(payload => {
        calls.push(payload.symbol);
        return responses[calls.length - 1].promise;
    });
    const leavePage = store.subscribe(() => {});
    const tasks = [task('JM2605'), task('JM2701'), task('JM2705')];
    const pending = store.start({ tasks, unit: '合约' });
    await tick();
    leavePage();
    responses[0].resolve({ metrics: { net_profit: 10 } });
    await tick();
    assert.deepEqual(calls, ['JM2605', 'JM2701']);
    assert.equal(store.getSnapshot().activeRun.completed, 1);
    assert.equal(store.getSnapshot().activeRun.symbol, 'JM2701');
    responses[1].reject({ response: { data: { detail: 'no history' } } });
    await tick();
    assert.deepEqual(calls, ['JM2605', 'JM2701', 'JM2705']);
    assert.equal(store.getSnapshot().activeRun.failed, 1);
    responses[2].resolve({ metrics: { net_profit: 20 } });
    await pending;
    const state = store.getSnapshot();
    assert.equal(state.loading, false);
    assert.equal(state.activeRun.completed, 3);
    assert.equal(state.activeRun.unit, '合约');
    assert.deepEqual(state.results.summary, { total: 3, success: 2, failed: 1 });
    assert.equal(state.results.items[1].error, 'no history');
    assert.deepEqual(state.results.items[2].data.backtest_request, tasks[2].payload);
    const saves = buildBacktestSaveRequests(state.results);
    assert.deepEqual(saves.map(item => item.symbol), ['JM2605', 'JM2705']);
    assert.equal(saves[0].strategy_params.fixed_size, 2);
});

test('later draft changes do not change queued requests or saved parameters', async () => {
    const responses = [deferred(), deferred()];
    const seen = [];
    const store = createBacktestTask(payload => { seen.push(payload); return responses[seen.length - 1].promise; });
    const tasks = [task('JM2605'), task('JM2701')];
    const pending = store.start({ tasks });
    tasks[0].payload.strategy_params.fixed_size = 99;
    tasks[1].payload.symbol = 'WRONG';
    tasks[1].payload.end_date = '2099-01-01';
    await tick();
    responses[0].resolve({});
    await tick();
    responses[1].resolve({});
    await pending;
    assert.equal(seen[0].strategy_params.fixed_size, 2);
    assert.equal(seen[1].symbol, 'JM2701');
    assert.equal(seen[1].end_date, '2026-04-23');
});

test('single failure remains visible on return and a later successful run clears it', async () => {
    let calls = 0;
    const store = createBacktestTask(async () => { if (++calls === 1) throw new Error('offline'); return { metrics: { net_profit: 3 } }; });
    await store.start({ tasks: [task('JM2605')] });
    const failed = store.getSnapshot();
    assert.equal(failed.loading, false);
    assert.equal(failed.activeRun.status, 'failed');
    assert.equal(failed.activeRun.failed, 1);
    assert.equal(failed.runError, 'offline');
    assert.equal(failed.results, null);
    await store.start({ tasks: [task('JM2701')] });
    const success = store.getSnapshot();
    assert.equal(success.runError, null);
    assert.equal(success.results.backtest_request.symbol, 'JM2701');
    assert.equal(success.activeRun.status, 'completed');
    assert.equal(failed.activeRun.status, 'failed'); // Prior snapshots remain stable.
});

test('all failed batch finishes with the failure details instead of getting stuck loading', async () => {
    const store = createBacktestTask(async () => { throw new Error('no data'); });
    await store.start({ tasks: [task('JM2605'), task('JM2701')] });
    const state = store.getSnapshot();
    assert.equal(state.loading, false);
    assert.equal(state.activeRun.status, 'failed');
    assert.deepEqual(state.results.summary, { total: 2, success: 0, failed: 2 });
    assert.ok(state.results.items.every(item => item.error === 'no data'));
    assert.equal(state.runError, null);
});

test('empty queue is rejected without erasing the previous result or becoming busy', async () => {
    const store = createBacktestTask(async () => ({ metrics: { net_profit: 5 } }));
    await store.start({ tasks: [task('JM2605')] });
    const before = store.getSnapshot();
    assert.throws(() => store.start({ tasks: [] }));
    assert.equal(store.getSnapshot(), before);
    assert.equal(store.getSnapshot().loading, false);
});

test('streamed backtests checkpoint each result and keep failures in their original position', async () => {
    const gate = deferred();
    const checked = [];
    const tasks = ['JM2605', 'JM2701', 'JM2705', 'RB2605', 'RB2701'].map(task);
    const calls = [];
    const stream = async function* (payloads) {
        calls.push(payloads.map(payload => payload.symbol));
        yield {index:0, success:true, data:{metrics:{net_profit:5}}};
        await gate.promise;
        yield {index:1, success:false, detail:'没有行情'};
        yield {index:2, success:true, data:{}};
        yield {index:3, success:true, data:{}};
    };
    const store = createBacktestTask(async payload => { calls.push(payload.symbol); return {}; }, Date.now,
        {save: async state => checked.push(state.items.length)}, null, stream);
    const finish = store.start({tasks});
    await tick();
    assert.equal(store.getSnapshot().activeRun.completed, 1);
    assert.deepEqual(checked, [0, 1]);
    gate.resolve();
    await finish;
    assert.deepEqual(calls, [['JM2605', 'JM2701', 'JM2705', 'RB2605'], 'RB2701']);
    assert.deepEqual(checked, [0, 1, 2, 3, 4, 5]);
    assert.deepEqual(store.getSnapshot().results.items.map(item => item.success), [true, false, true, true, true]);
    assert.equal(store.getSnapshot().results.items[1].error, '没有行情');
});

test('an interrupted batch stream retries only missing items through the single endpoint', async () => {
    const requested = [];
    const queue = [task('JM2605'), task('JM2701'), task('JM2705')];
    const store = createBacktestTask(async payload => { requested.push(payload.symbol); return {}; }, Date.now,
        null, null, async function*() {
            yield {index:0, success:true, data:{}};
            throw new Error('connection closed');
        });
    await store.start({tasks: queue});
    assert.deepEqual(requested, ['JM2701', 'JM2705']);
    assert.equal(store.getSnapshot().results.summary.success, 3);
});

test('reloading a page lets the replacement queue retry instead of racing it', async () => {
    const gate = deferred();
    const requested = [];
    const queue = [task('JM2605'), task('JM2701')];
    const request = async payload => { requested.push(payload.symbol); return {}; };
    let checkpoint;
    const local = {load: async () => checkpoint, save: async value => { checkpoint = structuredClone(value); }};
    const store = createBacktestTask(request, Date.now, local, null, async function*() {
        yield {index:0, success:true, data:{}};
        await gate.promise;
        throw new Error('page unloaded');
    });
    const running = store.start({tasks: queue});
    await tick();
    store.closePage();
    gate.resolve();
    await running;
    await createBacktestTask(request, Date.now, local).resume();
    assert.deepEqual(requested, ['JM2701']);
});
