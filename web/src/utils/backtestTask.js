import { randomId } from './randomId.js';

// Owned by BacktestProvider, which stays mounted above the router.
// Route subscribers can come and go without owning or canceling this queue.
export function backtestErrorMessage(error) {
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) return detail.map(item =>
        [Array.isArray(item.loc) ? item.loc.filter(key => key !== 'body').join('.') : '', item.msg || '参数无效']
            .filter(Boolean).join('：')).join('；');
    return error.message || '回测请求失败';
}

function outcome(items) {
    const success = items.filter(item => item.success).length;
    const summary = { total: items.length, success, failed: items.length - success };
    return { results: items.length === 1 ? items[0].data ?? null : { isBatch: true, items, summary },
        runError: items.length === 1 && !items[0].success ? items[0].error : null };
}

export function createBacktestTask(request, now = Date.now, checkpoint = null, prepareBatch = null) {
    let state = { loading: false, activeRun: null, results: null, runError: null };
    let pending = null;
    const listeners = new Set();
    const update = patch => {
        state = { ...state, ...patch };
        listeners.forEach(listener => listener());
    };

    const start = ({ tasks, ...details }, savedItems = []) => {
        if (state.loading) return pending;
        if (!Array.isArray(tasks) || !tasks.length) throw new Error('请至少选择一个回测目标');
        // Freeze submitted parameters independently of later form edits or navigation.
        const queue = structuredClone(tasks);
        const batchId = prepareBatch && queue.length > 1 ? (details.batchId ?? randomId()) : null;
        const checkpointId = checkpoint ? (details.checkpointId ?? randomId()) : null;
        const run = { ...details, total: queue.length, completed: savedItems.length, failed: savedItems.filter(item => !item.success).length,
            startedAt: details.startedAt ?? now(), finishedAt: null, status: 'running', symbol: queue[0].payload.symbol };
        pending = Promise.resolve().then(async () => {
            const items = [...savedItems];
            let finishedAt = details.finishedAt ?? null;
            const saveProgress = async () => {
                if (items.length === queue.length) finishedAt ??= now();
                if (!checkpoint) return;
                try { await checkpoint.save({ ...details, tasks: queue, batchId, checkpointId, startedAt: run.startedAt, items, finishedAt }); }
                catch { /* Storage being unavailable should not stop the current run. */ }
            };
            try {
                if (items.length < queue.length) await saveProgress();
                let preparedBatch = null;
                if (batchId && items.length < queue.length) {
                    try {
                        await prepareBatch(batchId, queue.map(task => task.payload));
                        preparedBatch = batchId;
                    } catch { /* A failed preflight must not prevent individual runs. */ }
                }
                for (const { payload, symbolName } of queue.slice(items.length)) {
                    update({ activeRun: { ...state.activeRun, symbol: payload.symbol, symbolName,
                        provider: payload.data_provider, strategy: payload.strategy_name } });
                    try {
                        const data = await request(payload, preparedBatch);
                        items.push({ symbol: payload.symbol, strategy_name: payload.strategy_name, success: true,
                            data: { ...data, backtest_request: payload } });
                    } catch (error) {
                        items.push({ symbol: payload.symbol, strategy_name: payload.strategy_name, success: false,
                            error: backtestErrorMessage(error) });
                    }
                    await saveProgress();
                    update({ activeRun: { ...state.activeRun, completed: items.length,
                        failed: items.filter(item => !item.success).length } });
                }
                update(outcome(items));
            } catch (error) {
                update({ runError: error.message || '回测执行失败' });
            } finally {
                pending = null;
                update({ loading: false, activeRun: { ...state.activeRun, finishedAt: finishedAt ?? now(),
                    status: state.runError || state.activeRun.failed === queue.length ? 'failed' : 'completed' } });
            }
            return state;
        });
        update({ loading: true, results: null, runError: null, activeRun: run });
        return pending;
    };

    let restored = false;
    const resume = async () => {
        if (restored || !checkpoint) return;
        restored = true;
        try {
            const saved = await checkpoint.load();
            if (!state.activeRun && saved?.tasks?.length && Array.isArray(saved.items) && saved.items.length <= saved.tasks.length) {
                const { items, ...submission } = saved;
                if (items.length === submission.tasks.length) {
                    const { tasks, ...details } = submission;
                    const failed = items.filter(item => !item.success).length;
                    const payload = tasks.at(-1).payload;
                    update({ ...outcome(items), activeRun: { ...details, total: items.length, completed: items.length, failed,
                        symbol: payload.symbol, symbolName: tasks.at(-1).symbolName, provider: payload.data_provider,
                        strategy: payload.strategy_name, restored: true, status: failed === items.length ? 'failed' : 'completed' } });
                    return state;
                }
                return start(submission, items);
            }
        } catch { /* No usable local checkpoint. */ }
    };

    return { start, resume, getSnapshot: () => state, subscribe: listener => {
        listeners.add(listener);
        return () => listeners.delete(listener);
    } };
}
