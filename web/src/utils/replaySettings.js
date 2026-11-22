export function replayRequestSelection(values) {
    const mode=values.data_source_mode || 'contract';
    if (!['contract','weighted','main'].includes(mode)) throw new Error('请选择有效的合约类型');
    if (mode==='weighted' && values.data_provider==='akshare') throw new Error('新浪来源暂不支持模拟加权指数，请选择天勤或掘金');
    const month=mode==='contract' ? values.contract_month : null;
    if (month && values.data_provider==='akshare') throw new Error('模拟具体合约请使用天勤或掘金行情');
    if (month && !/^\d{2}(0[1-9]|1[0-2])$/.test(month)) throw new Error('合约月份无效');
    if (!/^[A-Za-z]+0$/.test(values.symbol || '')) throw new Error('请选择有效的期货品种');
    return {symbol:month ? `${values.symbol.slice(0,-1)}${month}` : values.symbol,
        data_source:mode==='weighted' ? 'weighted' : 'main'};
}
