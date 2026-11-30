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
export const replayCheckpointKey = 'pycollar.replay.saved';

export function restoreReplayCheckpoint(market, saved) {
    const cursor = market.dates.indexOf(saved.current_time, market.start_index);
    if ((market.data_info?.period ?? '60') !== (saved.period ?? '60') ||
        cursor < 0 || market.dates[market.start_index] !== saved.start_date ||
        market.multiplier !== saved.multiplier || market.ohlc[cursor][1] !== saved.current_price) {
        throw new Error('当前行情与保存时的 K 线或乘数不一致，无法安全继续这条模拟记录。');
    }
    return {cursor, account: {balance: saved.balance, position: saved.position, orders: saved.orders}};
}
