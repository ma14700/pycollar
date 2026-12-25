import { DEFAULT_FIXED_LOTS } from './tradingDefaults.js';
import { ma144ExitStrategyOptions } from './ma144ExitStrategies.js';
import { analysisSymbols } from './contractAnalysis.js';
import { normalizeContractMonths } from './contractBacktest.js';

export const tomorrowStrategyOptions = [
    {
        value: 'FusionS1BEStrategy',
        label: 'S1-BE · 融合守盈（先保本后减半·推荐）',
        defaults: { fast_period: 20, slow_period: 55, macd_fast: 12, macd_slow: 26, macd_signal: 9, sl_mult: 1.25, be_r: 1.0, max_reentries: 1, fixed_size: DEFAULT_FIXED_LOTS },
    },
    {
        value: 'FusionS1Strategy',
        label: 'S1 · 融合守盈（破MA20直接减半）',
        defaults: { fast_period: 20, slow_period: 55, macd_fast: 12, macd_slow: 26, macd_signal: 9, sl_mult: 1.25, be_r: 1.0, max_reentries: 1, fixed_size: DEFAULT_FIXED_LOTS },
    },
    {
        value: 'FusionS1WinStrategy',
        label: 'S1-Win · 融合守盈（浮盈再减半）',
        defaults: { fast_period: 20, slow_period: 55, macd_fast: 12, macd_slow: 26, macd_signal: 9, sl_mult: 1.25, be_r: 1.0, max_reentries: 1, fixed_size: DEFAULT_FIXED_LOTS },
    },
    {
        value: 'FusionS2Strategy',
        label: 'S2 · 融合奔跑（不减半全拿反叉）',
        defaults: { fast_period: 20, slow_period: 55, macd_fast: 12, macd_slow: 26, macd_signal: 9, sl_mult: 1.25, be_r: 1.0, max_reentries: 1, fixed_size: DEFAULT_FIXED_LOTS },
    },
    ...ma144ExitStrategyOptions,
    { value: 'MA55BreakoutStrategy', label: 'MA55突破（多空反手）', defaults: { ma_period: 55 } },
    { value: 'MA55TouchExitStrategy', label: 'MA55突破+触碰平仓', defaults: { ma_period: 55 } },
    { value: 'MA20MA55CrossoverStrategy', label: '20/55双均线交叉(多空)', defaults: { fast_period: 20, slow_period: 55 } },
    { value: 'MA20MA55PointExitStrategy', label: '20/55双均线交叉(多空平仓点数)', defaults: { fast_period: 20, slow_period: 55, take_profit_points: 100, stop_loss_points: 50 } },
    { value: 'MA20MA55BigCandleTrailStrategy', label: '20/55双均线+大阳线移动止盈(%)', defaults: { fast_period: 20, slow_period: 55, trail_activate_pct: 5, big_candle_pct: 1.5, breakeven_floor: true } },
    { value: 'MA20MA55ATRChandelierStrategy', label: '20/55顺势突破+激活式ATR吊灯', defaults: { entry_mode: 'breakout', fast_period: 20, slow_period: 55, breakout_bars: 12, atr_period: 14, max_dist_atr: 2.5, sl_atr: 2.0, activate_r: 1.0, trail_mode: 'chandelier', trail_atr: 2.5, swing_bars: 4, swing_buffer_mode: 'atr', swing_buffer_value: 0.3, swing_trend_bar_only: false, swing_min_body_atr: 0 } },
    { value: 'MA20MA55BreakoutSwingBullStrategy', label: '20/55破12+启1R阳线Low-0.3ATR', defaults: { entry_mode: 'breakout', fast_period: 20, slow_period: 55, breakout_bars: 12, atr_period: 14, max_dist_atr: 2.5, sl_atr: 2.0, activate_r: 1.0, trail_mode: 'swing', trail_atr: 2.5, swing_bars: 1, swing_buffer_mode: 'atr', swing_buffer_value: 0.3, swing_trend_bar_only: true, swing_min_body_atr: 0 } },
    { value: 'MA20MA55LongOnlyStrategy', label: '20/55双均线交叉多（只做多）', defaults: { fast_period: 20, slow_period: 55 } },
    { value: 'MA20MA55ShortOnlyStrategy', label: '20/55双均线交叉空（只做空）', defaults: { fast_period: 20, slow_period: 55 } },
    { value: 'MA20MA60CrossoverStrategy', label: '20/60双均线交叉(多空)', defaults: { fast_period: 20, slow_period: 60 } },
    { value: 'MA20MA60DailyMACDStrategy', label: '20/60交叉＋日线MACD过滤（多空）', defaults: { fast_period: 20, slow_period: 60 } },
    { value: 'MA5MA20CrossoverStrategy', label: '5/20双均线交叉(多空)', defaults: { fast_period: 5, slow_period: 20 } },
    { value: 'MA5MA55CrossoverStrategy', label: '5/55均线交叉(多空)', defaults: { fast_period: 5, slow_period: 55, allow_reverse: true } },
    { value: 'MA20MA55RiskRewardStrategy', label: '20/55双均线+盈亏比', defaults: { fast_period: 20, slow_period: 55, risk_reward_ratio: 2, atr_period: 14, atr_multiplier: 2 } },
    { value: 'MA20MA55RR3Strategy', label: '20/55多空＋ATR止损（目标亏1赚3）', defaults: { fast_period: 20, slow_period: 55, risk_reward_ratio: 3, atr_period: 14, atr_multiplier: 2, exit_on_opposite_cross: false } },
    { value: 'StockMA20MA55LongOnlyStrategy', label: '20/55双均线多头(股票)', defaults: { fast_period: 20, slow_period: 55 } },
    { value: 'MA20MA55PartialTakeProfitStrategy', label: '20/55双均线+盈利平半仓', defaults: { fast_period: 20, slow_period: 55, take_profit_points: 50 } },
    { value: 'DualMAFixedTPSLStrategy', label: '20/55双均线+固定止盈止损', defaults: { fast_period: 20, slow_period: 55, ma_type: 'SMA', sl_mode: 'points', sl_value: 50, tp_mode: 'points', tp_value: 100 } },
    { value: 'DKXStrategy', label: 'DKX多空线策略', defaults: { dkx_period: 20, dkx_ma_period: 10 } },
    { value: 'DKXPartialTakeProfitStrategy', label: 'DKX多空线+盈利平半仓', defaults: { dkx_period: 20, dkx_ma_period: 10, take_profit_points: 50 } },
    { value: 'DKXFixedTPSLStrategy', label: 'DKX多空线+固定止盈止损', defaults: { dkx_period: 20, dkx_ma_period: 10, take_profit_points: 100, stop_loss_points: 50 } },
    { value: 'TrendFollowingStrategy', label: '双均线趋势跟踪', defaults: { fast_period: 10, slow_period: 30, use_expma: false } },
];

export const strategyParameterKeys = [...new Set(tomorrowStrategyOptions.flatMap(option => Object.keys(option.defaults)))];

export function buildTomorrowAnalysisRequest(values) {
    const { symbols, market_type, period, strategy_name, data_provider, data_source, contract_month, synthesize_60, ...parameters } = values;
    const contracts = normalizeContractMonths(contract_month);
    return {
        symbols: analysisSymbols(symbols, contracts, market_type), market_type, period, strategy_name,
        data_provider: contracts.length ? (['gm', 'tdx'].includes(data_provider) ? data_provider : 'tqsdk') : data_provider || (market_type === 'stock' ? 'akshare' : 'tqsdk'),
        data_source: contracts.length ? 'main' : data_source || 'main', synthesize_60: synthesize_60 || false,
        strategy_params: Object.fromEntries(Object.entries(parameters).filter(([, value]) => value !== '' && value !== null && value !== undefined)),
    };
}

export function getTomorrowDetailRequest(record) {
    if (!record.analysis_request) throw new Error('请重新分析后查看详情');
    return structuredClone(record.analysis_request);
}

export function buildTomorrowDetailChart(data) {
    const dates = data.kline_data?.dates || [];
    const bars = data.kline_data?.values || [];
    if (!dates.length || !bars.length) return data;
    const size = data.position_state?.size || 0;
    const label = size > 0 ? `多 ${size}手` : size < 0 ? `空 ${Math.abs(size)}手` : '空仓';
    const entry = [...(data.trades || [])].reverse().find(trade => trade.opens_position);
    const status = {
        date: dates.at(-1), price: bars.at(-1)[1], action: '当前状态',
        custom_label: label, type: size < 0 ? 'sell' : 'buy',
        itemStyle: { color: size > 0 ? '#ef232a' : size < 0 ? '#14b143' : '#999' },
    };
    // Keep actual executions intact for the transaction table.
    return { ...data, signals: [...(entry ? [entry] : []), status] };
}

export function buildScanDetailChart(data, scanRecord = null, scanWindow = 20) {
    const dates = data?.kline_data?.dates || [];
    const bars = data?.kline_data?.values || [];
    if (!dates.length || !bars.length) return data;
    const windowSize = Math.max(1, Number(scanWindow) || 20);
    const startIdx = Math.max(0, dates.length - windowSize);
    const windowStartDate = dates[startIdx];
    const windowTrades = (data.trades || []).filter(trade => trade.date && trade.date >= windowStartDate);
    const pendingMarkers = (scanRecord?.raw_signals || [])
        .filter(sig => sig.status === 'pending' && sig.signal_time && dates.includes(sig.signal_time))
        .map(sig => ({
            date: sig.signal_time,
            price: sig.signal_price,
            action: sig.action,
            custom_label: `${sig.action}\n待成交`,
            type: sig.action?.includes('空') ? 'sell' : 'buy',
            itemStyle: { color: '#d98218' },
        }));
    const signals = [...windowTrades, ...pendingMarkers];
    if (!signals.length) {
        const entry = [...(data.trades || [])].reverse().find(trade => trade.opens_position);
        const size = data.position_state?.size || 0;
        if (entry) signals.push(entry);
        if (size !== 0) {
            signals.push({
                date: dates.at(-1), price: bars.at(-1)[1], action: '当前持仓',
                custom_label: size > 0 ? `多 ${size}手` : `空 ${Math.abs(size)}手`,
                type: size < 0 ? 'sell' : 'buy',
                itemStyle: { color: size > 0 ? '#ef232a' : '#14b143' },
            });
        }
    }
    return { ...data, signals };
}
