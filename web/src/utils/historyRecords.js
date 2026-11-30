import { futuresMap, strategyNameMap, symbolMap } from '../constants/index.js';

export async function loadArchivePage(request, options, signal) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(options)) {
        if (value !== null && value !== undefined && value !== '') params.set(key, value);
    }
    const query = options.query?.trim().toLowerCase();
    if (query) {
        for (const [code, name] of Object.entries({...futuresMap, ...symbolMap})) {
            if (name.toLowerCase().includes(query)) params.append('alias_symbols', code);
        }
        for (const [code, name] of Object.entries(strategyNameMap)) {
            if (name.toLowerCase().includes(query)) params.append('alias_strategies', code);
        }
    }
    const {data} = await request('/api/backtest/archive', {params, signal});
    if (!Array.isArray(data.items) || !Number.isInteger(data.total)) throw new Error('历史记录响应格式无效');
    return data;
}

// Read bounded pages before calculating statistics over all saved records.
export async function loadHistoryRecords(request, signal) {
    const items = [];
    let cursor;
    do {
        signal?.throwIfAborted();
        const { data } = await request('/api/backtest/history', { params: { cursor, limit: 200 }, signal });
        if (!Array.isArray(data.items)) throw new Error('历史记录响应格式无效');
        items.push(...data.items);
        if (!data.has_more) return items;
        const next = data.next_cursor;
        if (!Number.isInteger(next) || next <= 0 || (cursor !== undefined && next >= cursor)) {
            throw new Error('历史记录分页游标无效');
        }
        cursor = next;
    } while (true);
}
