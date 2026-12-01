import { useEffect, useRef, useState } from 'react';
import api from '../utils/api.js';

export function useContractCatalog(product, dataProvider) {
    const provider = dataProvider === 'gm' || dataProvider === 'tdx' ? dataProvider : 'tqsdk';
    const key = product ? `${provider}:${product}` : null;
    const [request, setRequest] = useState(null);
    const [attempt, setAttempt] = useState(0);
    const cache = useRef(new Map());

    useEffect(() => {
        if (!key || cache.current.has(key)) return;
        const controller = new AbortController();
        api.get('/api/futures/contracts', { params: { symbol: product, data_provider: provider }, signal: controller.signal })
            .then(({ data }) => {
                if (controller.signal.aborted) return;
                const options = data.contracts || [];
                cache.current.set(key, options);
                setRequest({ key, attempt, options, error: '' });
            })
            .catch(failure => {
                if (controller.signal.aborted) return;
                const detail = failure.response?.data?.detail;
                setRequest({ key, attempt, options: [], error: typeof detail === 'string' ? detail : '加载合约失败，请重试' });
            });
        return () => controller.abort();
    }, [key, product, provider, attempt]);

    const current = request?.key === key && request.attempt === attempt ? request : null;
    const cached = key ? cache.current.get(key) : undefined;
    return {
        options: cached ?? current?.options ?? [],
        loading: Boolean(key && !cached && !current),
        error: current?.error ?? '',
        retry: () => { cache.current.delete(key); setAttempt(value => value + 1); },
    };
}
