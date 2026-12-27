import { usesStageReentry } from './stageNames.js';

export function filterContractMonthOptions(options, enabled = true) {
    return enabled ? options.filter(option => /^\d{2}(01|05|09)$/.test(String(option.value))) : options;
}

export function contractWindow(month) {
    if (typeof month !== 'string' || !/^\d{2}(0[1-9]|1[0-2])$/.test(month)) {
        throw new Error('合约月份须为四位 YYMM，例如 2605、2701');
    }
    const year = 2000 + Number(month.slice(0, 2));
    const deliveryMonth = Number(month.slice(2));
    const iso = date => date.toISOString().slice(0, 10);
    return {
        contract_month: month,
        start_date: iso(new Date(Date.UTC(year, deliveryMonth - 6, 1))),
        end_date: iso(new Date(Date.UTC(year, deliveryMonth - 2, 23))),
    };
}

export function dual90Start(product, month) {
    const offset = /^AG0?$/i.test(product) ? 4 : 6;
    return new Date(Date.UTC(2000 + Number(month.slice(0, 2)), Number(month.slice(2)) - offset, 24)).toISOString().slice(0, 10);
}

export function applyContractBacktest(request, month) {
    if (!month) return { ...request };
    if (request.market_type !== 'futures') throw new Error('具体合约回测仅适用于期货');
    const match = /^([A-Za-z]+)(0|\d{4})$/.exec(request.symbol);
    if (!match || !['0', month].includes(match[2])) throw new Error('交易品种与合约月份不一致');
    const window = contractWindow(month);
    if (request.strategy_name === 'MA20MA55StageGuardStrategy' && match[1].toUpperCase() === 'JM' && /(?:01|05|09)$/.test(month)) {
        window.start_date = window.start_date.slice(0, 8) + '24';
    }
    if (usesStageReentry(request.strategy_name)) window.start_date = dual90Start(match[1], month);
    const endDate = request.contract_end_date;
    if (endDate != null) {
        const date = new Date(`${endDate}T00:00:00Z`);
        if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== endDate) {
            throw new Error('合约结束日期格式无效，请使用 YYYY-MM-DD');
        }
        if (endDate < window.start_date) throw new Error(`合约结束日期不能早于开始日期 ${window.start_date}`);
        window.end_date = endDate;
    }
    return {
        ...request, ...window, symbol: `${match[1].toUpperCase()}${month}`,
        data_provider: ['gm', 'tdx'].includes(request.data_provider) ? request.data_provider : 'tqsdk', data_source: 'main',
    };
}

export function normalizeContractMonths(value) {
    if (value == null || value === '') return [];
    const months = [...new Set(Array.isArray(value) ? value : [value])];
    months.forEach(contractWindow);
    return months;
}

export function buildBacktestTargets(symbols, selection) {
    const products = [...new Set(Array.isArray(symbols) ? symbols : [symbols])];
    if (!products.length || products.some(symbol => !symbol)) throw new Error('请至少选择一个品种');
    const months = normalizeContractMonths(selection);
    if (!months.length) return products.map(symbol => ({ symbol, base_symbol: symbol, contract_month: undefined }));
    if (products.length !== 1) throw new Error('多合约回测请先选择一个交易品种');
    return months.map(month => ({ ...applyContractBacktest({ symbol: products[0], market_type: 'futures' }, month), base_symbol: products[0] }));
}
