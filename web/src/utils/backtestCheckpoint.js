import { randomId } from './randomId.js';

const MAX_AGE = 7 * 86400_000;
const MAX_TABS = 12;
const stores = ['runs', 'plans', 'items'];
const tabStorageKey = 'pycollar.backtest.tab';
const itemKeys = tab => IDBKeyRange.bound([tab, 0], [tab, Number.MAX_SAFE_INTEGER]);
const requestResult = request => new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
});

function validCheckpoint(plan, items, meta) {
    return Array.isArray(plan?.tasks) && plan.tasks.length > 0 &&
        plan.tasks.every(task => typeof task?.payload?.symbol === 'string' && task.payload.symbol.length > 0) &&
        Number.isFinite(plan.startedAt) && plan.checkpointId === meta.id &&
        items.length === meta.count && items.length <= plan.tasks.length &&
        items.every((item, index) => {
            const payload = plan.tasks[index].payload;
            return item?.symbol === payload.symbol && item.strategy_name === payload.strategy_name &&
                (item.success === true ? item.data && typeof item.data === 'object' : item.success === false && typeof item.error === 'string');
        }) &&
        (meta.finishedAt == null || (Number.isFinite(meta.finishedAt) && items.length === plan.tasks.length));
}

// A plan is stored once. Each progress update adds only the newly finished result rows.
export function createBacktestCheckpoint() {
    let tab, database;
    function open() {
        if (!tab) {
            try {
                tab = sessionStorage.getItem(tabStorageKey) || randomId();
                sessionStorage.setItem(tabStorageKey, tab);
            } catch { tab ||= randomId(); }
        }
        if (!database) {
            const pending = new Promise((resolve, reject) => {
                const request = indexedDB.open('pycollar-backtests', 2);
                let blocked = false;
                request.onupgradeneeded = () => {
                    const db = request.result;
                    const runs = db.createObjectStore('runs', { keyPath: 'tab' });
                    const plans = db.createObjectStore('plans');
                    const results = db.createObjectStore('items');
                    if (!db.objectStoreNames.contains('checkpoints')) return;
                    const old = request.transaction.objectStore('checkpoints').openCursor();
                    old.onsuccess = () => {
                        const cursor = old.result;
                        if (!cursor) { db.deleteObjectStore('checkpoints'); return; }
                        const { items, finishedAt, ...plan } = cursor.value || {};
                        plan.checkpointId ||= `legacy:${plan.startedAt}`;
                        const updatedAt = finishedAt ?? plan.startedAt;
                        const meta = { tab: cursor.key, id: plan.checkpointId, count: items?.length, updatedAt, finishedAt };
                        if (Date.now() - updatedAt <= MAX_AGE && Array.isArray(items) && validCheckpoint(plan, items, meta)) {
                            runs.put(meta);
                            plans.put(plan, cursor.key);
                            items.forEach((item, index) => results.put(item, [cursor.key, index]));
                        }
                        cursor.continue();
                    };
                };
                request.onsuccess = () => {
                    const db = request.result;
                    if (blocked) { db.close(); return; }
                    const close = () => { db.close(); if (database === pending) database = null; };
                    db.onversionchange = close;
                    db.onclose = close;
                    resolve(db);
                };
                request.onerror = () => reject(request.error);
                request.onblocked = () => { blocked = true; reject(new Error('回测本地缓存暂不可用')); };
            });
            database = pending;
            pending.catch(() => { if (database === pending) database = null; });
        }
        return database;
    }

    async function transact(action) {
        const db = await open();
        const transaction = db.transaction(stores, 'readwrite');
        const completed = new Promise((resolve, reject) => {
            transaction.oncomplete = resolve;
            transaction.onabort = () => reject(transaction.error ?? new Error('回测缓存写入已取消'));
        });
        const access = Object.fromEntries(stores.map(name => [name, transaction.objectStore(name)]));
        const operation = action(access).catch(error => {
            try { transaction.abort(); } catch { /* The transaction already ended. */ }
            throw error;
        });
        const [result] = await Promise.all([operation, completed]);
        return result;
    }

    function remove(access, key) {
        access.runs.delete(key);
        access.plans.delete(key);
        access.items.delete(itemKeys(key));
    }

    async function prune(access, now) {
        const rows = await requestResult(access.runs.getAll());
        const others = rows.filter(row => row.tab !== tab).sort((a, b) => b.updatedAt - a.updatedAt);
        others.forEach((row, index) => {
            if (index >= MAX_TABS - 1 || !Number.isFinite(row.updatedAt) || now - row.updatedAt > MAX_AGE) remove(access, row.tab);
        });
    }

    return {
        load: () => transact(async access => {
            const now = Date.now();
            await prune(access, now);
            const meta = await requestResult(access.runs.get(tab));
            if (!meta) return null;
            if (!Number.isFinite(meta.updatedAt) || now - meta.updatedAt > MAX_AGE) { remove(access, tab); return null; }
            const [plan, items] = await Promise.all([requestResult(access.plans.get(tab)), requestResult(access.items.getAll(itemKeys(tab)))]);
            if (!validCheckpoint(plan, items, meta)) { remove(access, tab); return null; }
            return { ...plan, items, finishedAt: meta.finishedAt };
        }),
        save: ({ items, finishedAt, ...plan }) => transact(async access => {
            const previous = await requestResult(access.runs.get(tab));
            const updatedAt = Date.now();
            const sameRun = previous?.id === plan.checkpointId && previous.count <= items.length;
            if (!sameRun) {
                remove(access, tab);
                access.plans.put(plan, tab);
            }
            const from = sameRun ? previous.count : 0;
            items.slice(from).forEach((item, index) => access.items.put(item, [tab, from + index]));
            access.runs.put({ tab, id: plan.checkpointId, count: items.length, updatedAt, finishedAt });
            if (!sameRun) await prune(access, updatedAt);
        }),
    };
}
