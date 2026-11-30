import api from './api.js';

export async function* streamBacktests(tasks, batchId) {
    const response = await fetch(api.getUri({ url: '/api/backtest/batch' }), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/x-ndjson' },
        body: JSON.stringify({ tasks, batch_id: batchId }),
    });
    if (!response.ok || !response.headers.get('content-type')?.startsWith('application/x-ndjson') || !response.body) {
        throw new Error('批量回测响应不可用');
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    try {
        while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop();
            for (const line of lines) {
                if (line.trim()) yield JSON.parse(line);
            }
        }
        if (buffer.trim()) throw new Error('批量回测响应未完成');
    } finally {
        await reader.cancel().catch(() => {});
        reader.releaseLock();
    }
}
