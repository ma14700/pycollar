import { DEFAULT_FIXED_LOTS } from './tradingDefaults.js';
import { getMA144ExitStrategy } from './ma144ExitStrategies.js';
import { tomorrowStrategyOptions } from './tomorrowStrategy.js';
import { strategyNameMap } from '../constants/index.js';

export const OPTIMIZABLE_STRATEGIES = new Set([
    'TrendFollowingStrategy', 'MA55BreakoutStrategy', 'DKXStrategy',
    'DKXPartialTakeProfitStrategy', 'DKXFixedTPSLStrategy',
]);
export const FUSION_STRATEGIES = new Set([
    'FusionS1BEStrategy',
    'FusionS1Strategy',
    'FusionS1WinStrategy',
    'FusionS2Strategy',
]);
export const isFusionStrategy = name => FUSION_STRATEGIES.has(name);
export const FIXED_CROSS_STRATEGY = 'MA20MA55FixedRiskStrategy';
import { STAGE_PLUS, STAGE_C1, STAGE_C2, STAGE_CATR2, STAGE_CATR_BALANCED, isStageCATR, usesStageReentry } from './stageNames.js';
export * from './stageNames.js';
const STAGE_ATR_DEFAULTS = {
    fast_period: 20, slow_period: 55, fixed_size: 1, atr_period: 14,
    sl_atr: 1, price_tick: 0.5, guard_atr: 3, trail_atr: 5, big_atr: 2,
};
const stageDefaults = name => {
    if (name === STAGE_PLUS) return { ...stageDefaults(STAGE_C1), early_macd: false };
    if (name === STAGE_CATR_BALANCED) return { ...STAGE_ATR_DEFAULTS, guard_atr: 2, big_atr: 1.5 };
    if (isStageCATR(name)) return { ...STAGE_ATR_DEFAULTS, sl_atr: name === STAGE_CATR2 ? 1.25 : 1 };
    return [STAGE_C1, STAGE_C2].includes(name)
        ? { ...STAGE_DEFAULTS, trail_activate_pct: 3, big_candle_pct: name === STAGE_C1 ? 1.2 : 1.4 }
        : STAGE_DEFAULTS;
};
export const STAGE_GUARD = 'MA20MA55StageGuardStrategy';
const STAGE_DEFAULTS = {
    fast_period: 20, slow_period: 55, fixed_size: 1, atr_period: 14,
    sl_atr: 1, price_tick: 0.5, guard_pct: 2, trail_activate_pct: 5, big_candle_pct: 1.5,
};
export const requiresFutures60 = name => usesStageReentry(name) || name === STAGE_GUARD || name === FIXED_CROSS_STRATEGY || name === 'FusionS1BEStrategy';
const FIXED_CROSS_DEFAULTS = {
    fast_period: 20, slow_period: 55, fixed_size: DEFAULT_FIXED_LOTS,
    stop_loss_points: 20, reentry_stop_loss_points: 10, max_cross_stop_distance: 20, be_r: 1, risk_reward_ratio: 3,
};
export const requiresEvenLots = name => isFusionStrategy(name) && name !== 'FusionS2Strategy';
export function fixedLotError(name, value) {
    const lots = Number(value);
    if (!Number.isInteger(lots) || lots < 1) return '固定手数须为正整数';
    if (requiresEvenLots(name) && lots % 2 !== 0) return '减半策略请输入大于等于 2 的偶数手数';
    return null;
}
export const strategyOptions = Object.entries({ ...Object.fromEntries(tomorrowStrategyOptions.map(item => [item.value,item.label])), ...strategyNameMap }).map(([value,label]) => ({value,label}));
export const strategyParameterKeys = ['early_macd','guard_pct','guard_atr','big_atr','price_tick','fast_period','slow_period','exit_period','ma_period','macd_fast','macd_slow','macd_signal','dkx_period','dkx_ma_period','atr_period','atr_multiplier','sl_mult','be_r','max_reentries','size_mode','fixed_size','risk_per_trade','equity_percent','take_profit_points','stop_loss_points','reentry_stop_loss_points','sl_mode','sl_value','tp_mode','tp_value','ma_type','risk_reward_ratio','allow_reverse','use_expma','exit_on_opposite_cross','max_cross_stop_distance','reenter_after_stop','trail_activate_pct','big_candle_pct','breakeven_floor','entry_mode','breakout_bars','max_dist_atr','sl_atr','activate_r','trail_mode','trail_atr','swing_bars','swing_buffer_mode','swing_buffer_value','swing_trend_bar_only','swing_min_body_atr'];
export const pickStrategyParameters = values => Object.fromEntries(
    strategyParameterKeys.filter(key => values[key] !== undefined).map(key => [key, values[key]])
);
export const isFixedMA144Strategy = name => Boolean(getMA144ExitStrategy(name)) || ['MA20MA144LongOnlyStrategy','MA20MA144ShortOnlyStrategy','MA20MA144LongShortStrategy'].includes(name);
export const isMA55144Strategy = name => ['MA55MA144CrossoverStrategy','MA55MA144LongOnlyStrategy','MA55MA144ShortOnlyStrategy'].includes(name);
export function defaultStrategyParameters(name) {
    if (usesStageReentry(name)) return { ...stageDefaults(name), size_mode: 'fixed', reenter_after_stop: true };
    if (name === STAGE_GUARD) return { ...STAGE_DEFAULTS, size_mode: 'fixed', reenter_after_stop: false };
    if (name === FIXED_CROSS_STRATEGY) return { ...FIXED_CROSS_DEFAULTS, size_mode: 'fixed', reenter_after_stop: false };
    const option = tomorrowStrategyOptions.find(item => item.value === name);
    return { atr_period:14,atr_multiplier:3,risk_per_trade:.02,equity_percent:.1,size_mode:'fixed',
        ...(option?.defaults || (isMA55144Strategy(name) ? {fast_period:55,slow_period:144} : {fast_period:20,slow_period:144,exit_period:55})) };
}
export function configuredStrategyValues(name, commonValues, strategyValues) {
    const defaults = defaultStrategyParameters(name);
    return { ...commonValues, fixed_size: DEFAULT_FIXED_LOTS, ...defaults, ...strategyValues };
}
export function buildStrategyParameters(strategyType, values) {
    const isMA144SignalStrategy = isFixedMA144Strategy(strategyType);
    const ma144ExitPeriod = getMA144ExitStrategy(strategyType) ? 144 : 55;
    const isDirectionalMA55Strategy = ['MA20MA55LongOnlyStrategy','MA20MA55ShortOnlyStrategy','MA55MA144LongOnlyStrategy','MA55MA144ShortOnlyStrategy'].includes(strategyType);
      let params = {};
      const riskPerTrade = values.risk_per_trade !== undefined ? parseFloat(values.risk_per_trade) : 0.02;
      const equityPercent = values.equity_percent !== undefined ? parseFloat(values.equity_percent) : 0.1;
      const contractMultiplier = values.contract_multiplier ? parseInt(values.contract_multiplier) : 1;
      const marginRate = values.margin_rate !== undefined ? parseFloat(values.margin_rate) : 0.1;

      // Strategy params construction logic
      if (usesStageReentry(strategyType) || strategyType === STAGE_GUARD) {
        params = {size_mode: 'fixed', contract_multiplier: contractMultiplier};
        params.reenter_after_stop = usesStageReentry(strategyType) || (values.reenter_after_stop ?? false);
        if (typeof params.reenter_after_stop !== 'boolean') throw new Error('MA144重入开关须为布尔值');
        for (const [key, fallback] of Object.entries(stageDefaults(strategyType))) {
            if (key === 'early_macd') { params.early_macd = values.early_macd === true; continue; }
            if (key === 'price_tick' && usesStageReentry(strategyType)) continue;
            const value = Number(values[key] ?? fallback);
            if (!Number.isFinite(value) || value <= 0 ||
                (['fast_period','slow_period','fixed_size','atr_period'].includes(key) && !Number.isInteger(value))) {
                throw new Error('分阶段参数须为正数，周期和手数须为整数');
            }
            params[key] = value;
        }
        if (params.fast_period >= params.slow_period) throw new Error('快线周期须小于慢线周期');
        if (isStageCATR(strategyType)) {
            if (params.guard_atr >= params.trail_atr) throw new Error('保本ATR倍数须低于结构启动ATR倍数');
        } else if (params.guard_pct >= params.trail_activate_pct || Math.max(params.trail_activate_pct, params.big_candle_pct) >= 100)
            throw new Error('保本门槛须低于结构启动门槛，百分比须小于100');
      } else if (isFusionStrategy(strategyType)) {
        const lotError = fixedLotError(strategyType, values.fixed_size ?? DEFAULT_FIXED_LOTS);
        if (lotError) throw new Error(lotError);
        params = {
            fast_period: Number(values.fast_period ?? 20),
            slow_period: Number(values.slow_period ?? 55),
            macd_fast: Number(values.macd_fast ?? 12),
            macd_slow: Number(values.macd_slow ?? 26),
            macd_signal: Number(values.macd_signal ?? 9),
            sl_mult: Number(values.sl_mult ?? 1.25),
            be_r: Number(values.be_r ?? 1),
            max_reentries: Number(values.max_reentries ?? 1),
            size_mode: 'fixed',
            fixed_size: Number(values.fixed_size ?? DEFAULT_FIXED_LOTS),
            margin_rate: marginRate,
            contract_multiplier: contractMultiplier,
        };
        const periods = ['fast_period', 'slow_period', 'macd_fast', 'macd_slow', 'macd_signal'];
        if (periods.some(key => !Number.isInteger(params[key]) || params[key] <= 0)
            || params.fast_period >= params.slow_period || params.macd_fast >= params.macd_slow) {
            throw new Error('均线和 MACD 周期须为正整数，且快线周期小于慢线周期');
        }
        if (!Number.isInteger(params.max_reentries) || params.max_reentries < 0
            || ['sl_mult', 'be_r'].some(key => !Number.isFinite(params[key]) || params[key] <= 0)) {
            throw new Error('止损和保本倍数须大于 0，补票次数须为非负整数');
        }
      } else if (strategyType === FIXED_CROSS_STRATEGY) {
        params = Object.fromEntries(Object.entries(FIXED_CROSS_DEFAULTS).map(
            ([key, fallback]) => [key, Number(values[key] ?? fallback)]
        ));
        if (Object.values(params).some(value => !Number.isFinite(value) || value <= 0)
            || ['fast_period', 'slow_period', 'fixed_size'].some(key => !Number.isInteger(params[key]))) {
            throw new Error('均线周期和手数须为正整数，点数和倍数须大于 0');
        }
        if (params.fast_period >= params.slow_period || params.be_r >= params.risk_reward_ratio) {
            throw new Error('快线周期须小于慢线周期，推保本倍数须小于止盈倍数');
        }
        params.reenter_after_stop = values.reenter_after_stop ?? false;
        if (typeof params.reenter_after_stop !== 'boolean') throw new Error('止损后回补必须为布尔值');
        params.size_mode = 'fixed';
        params.contract_multiplier = contractMultiplier;
      } else if (strategyType === 'MA20MA60DailyMACDStrategy') {
        params = {fast_period:20, slow_period:60, size_mode:'fixed', fixed_size:Number(values.fixed_size || DEFAULT_FIXED_LOTS),
            contract_multiplier:contractMultiplier, margin_rate:marginRate};
      } else if (strategyType === 'TrendFollowingStrategy') {
        params = {
          fast_period: parseInt(values.fast_period),
          slow_period: parseInt(values.slow_period),
          atr_period: 14,
          atr_multiplier: values.atr_multiplier ? parseFloat(values.atr_multiplier) : 2.0,
          risk_per_trade: riskPerTrade,
          equity_percent: equityPercent,
          margin_rate: marginRate,
          contract_multiplier: contractMultiplier,
          use_expma: false,
          size_mode: values.size_mode || 'fixed',
          fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS
        };
      } else if (isMA144SignalStrategy) {
        params = {
          fast_period: 20,
          slow_period: 144,
          exit_period: ma144ExitPeriod,
          size_mode: 'fixed',
          fixed_size: Number(values.fixed_size || DEFAULT_FIXED_LOTS),
          margin_rate: marginRate,
          contract_multiplier: contractMultiplier,
        };
      } else if (strategyType === 'MA55BreakoutStrategy') {
        params = {
          ma_period: 55,
          macd_fast: 12,
          macd_slow: 26,
          macd_signal: values.macd_signal ? parseInt(values.macd_signal) : 9,
          atr_period: 14,
          atr_multiplier: values.atr_multiplier ? parseFloat(values.atr_multiplier) : 3.0,
          risk_per_trade: riskPerTrade,
          equity_percent: equityPercent,
          margin_rate: marginRate,
          size_mode: values.size_mode || 'fixed',
          fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
          contract_multiplier: contractMultiplier,
          use_trailing_stop: false
        };
      } else if (strategyType === 'MA55TouchExitStrategy') {
        params = {
            ma_period: 55,
            atr_period: 14,
            atr_multiplier: values.atr_multiplier ? parseFloat(values.atr_multiplier) : 3.0,
            risk_per_trade: riskPerTrade,
            equity_percent: equityPercent,
            margin_rate: marginRate,
            size_mode: values.size_mode || 'fixed',
            fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
            contract_multiplier: contractMultiplier,
            weak_threshold: 7.0
        };
      } else if (strategyType === 'MA20MA55BigCandleTrailStrategy') {
        params = {
            fast_period: Number(values.fast_period ?? 20),
            slow_period: Number(values.slow_period ?? 55),
            trail_activate_pct: Number(values.trail_activate_pct ?? 5),
            big_candle_pct: Number(values.big_candle_pct ?? 1.5),
            breakeven_floor: values.breakeven_floor ?? true,
            size_mode: 'fixed',
            fixed_size: Number(values.fixed_size ?? DEFAULT_FIXED_LOTS),
            margin_rate: marginRate,
            contract_multiplier: contractMultiplier,
        };
        if (!Number.isInteger(params.fast_period) || !Number.isInteger(params.slow_period)
            || !Number.isInteger(params.fixed_size) || params.fast_period < 1 || params.slow_period < 1
            || params.fixed_size < 1 || params.fast_period >= params.slow_period) {
            throw new Error('均线周期和手数须为正整数，且快线周期小于慢线周期');
        }
        if (!Number.isFinite(params.trail_activate_pct) || params.trail_activate_pct <= 0 || params.trail_activate_pct >= 100
            || !Number.isFinite(params.big_candle_pct) || params.big_candle_pct <= 0 || params.big_candle_pct >= 100) {
            throw new Error('启动移动止盈百分比和大阳/大阴线实体百分比必须大于 0 且小于 100');
        }
        if (typeof params.breakeven_floor !== 'boolean') {
            throw new Error('保本底线开关必须为布尔值');
        }
      } else if (strategyType === 'MA20MA55ATRChandelierStrategy' || strategyType === 'MA20MA55BreakoutSwingBullStrategy') {
        const isSwingBullPreset = strategyType === 'MA20MA55BreakoutSwingBullStrategy';
        params = {
            entry_mode: values.entry_mode ?? 'breakout',
            fast_period: Number(values.fast_period ?? 20),
            slow_period: Number(values.slow_period ?? 55),
            breakout_bars: Number(values.breakout_bars ?? 12),
            atr_period: Number(values.atr_period ?? 14),
            max_dist_atr: Number(values.max_dist_atr ?? 2.5),
            sl_atr: Number(values.sl_atr ?? 2.0),
            activate_r: Number(values.activate_r ?? 1.0),
            trail_mode: values.trail_mode ?? (isSwingBullPreset ? 'swing' : 'chandelier'),
            trail_atr: Number(values.trail_atr ?? 2.5),
            swing_bars: Number(values.swing_bars ?? (isSwingBullPreset ? 1 : 4)),
            swing_buffer_mode: values.swing_buffer_mode ?? 'atr',
            swing_buffer_value: Number(values.swing_buffer_value ?? 0.3),
            swing_trend_bar_only: values.swing_trend_bar_only ?? isSwingBullPreset,
            swing_min_body_atr: Number(values.swing_min_body_atr ?? 0.0),
            size_mode: 'fixed',
            fixed_size: Number(values.fixed_size ?? DEFAULT_FIXED_LOTS),
            margin_rate: marginRate,
            contract_multiplier: contractMultiplier,
        };
        if (typeof params.swing_trend_bar_only !== 'boolean') {
            throw new Error('仅顺向K线抬升开关必须为布尔值');
        }
        if (params.entry_mode !== 'breakout' && params.entry_mode !== 'crossover') {
            throw new Error('入场模式必须为 breakout 或 crossover');
        }
        if (params.trail_mode !== 'chandelier' && params.trail_mode !== 'swing') {
            throw new Error('移动止盈模式必须为 chandelier 或 swing');
        }
        if (!['atr', 'pct', 'points'].includes(params.swing_buffer_mode)) {
            throw new Error('高低点外扩单位必须为 atr、pct 或 points');
        }
        if (!Number.isInteger(params.fast_period) || !Number.isInteger(params.slow_period)
            || !Number.isInteger(params.breakout_bars) || !Number.isInteger(params.atr_period)
            || !Number.isInteger(params.swing_bars) || !Number.isInteger(params.fixed_size)
            || params.fast_period < 1 || params.slow_period < 1
            || params.breakout_bars < 1 || params.atr_period < 1
            || params.swing_bars < 1 || params.fixed_size < 1
            || params.fast_period >= params.slow_period) {
            throw new Error('周期、突破/高低点根数和手数须为正整数，且快线周期小于慢线周期');
        }
        if (!Number.isFinite(params.max_dist_atr) || params.max_dist_atr < 0
            || !Number.isFinite(params.activate_r) || params.activate_r < 0
            || !Number.isFinite(params.swing_buffer_value) || params.swing_buffer_value < 0
            || !Number.isFinite(params.swing_min_body_atr) || params.swing_min_body_atr < 0
            || !Number.isFinite(params.sl_atr) || params.sl_atr <= 0
            || !Number.isFinite(params.trail_atr) || params.trail_atr <= 0) {
            throw new Error('限追、激活、外扩和最小实体倍数须大于等于 0，止损与吊灯倍数须大于 0');
        }
      } else if (strategyType === 'MA20MA55CrossoverStrategy' || strategyType === 'MA20MA55PointExitStrategy' || isDirectionalMA55Strategy || isMA55144Strategy(strategyType) || strategyType === 'StockMA20MA55LongOnlyStrategy' || strategyType === 'MA20MA60CrossoverStrategy') {
        params = {
            fast_period: values.fast_period ? parseInt(values.fast_period) : isMA55144Strategy(strategyType) ? 55 : 20,
            slow_period: values.slow_period ? parseInt(values.slow_period) : isMA55144Strategy(strategyType) ? 144 : strategyType === 'MA20MA60CrossoverStrategy' ? 60 : 55,
            atr_period: 14,
            atr_multiplier: values.atr_multiplier ? parseFloat(values.atr_multiplier) : 3.0,
            risk_per_trade: riskPerTrade,
            equity_percent: equityPercent,
            margin_rate: marginRate,
            size_mode: values.size_mode || 'fixed',
            fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
            contract_multiplier: contractMultiplier
        };
      } else if (strategyType === 'MA20MA55PartialTakeProfitStrategy') {
        params = {
            fast_period: values.fast_period ? parseInt(values.fast_period) : 20,
            slow_period: values.slow_period ? parseInt(values.slow_period) : 55,
            atr_period: 14,
            atr_multiplier: values.atr_multiplier ? parseFloat(values.atr_multiplier) : 3.0,
            risk_per_trade: riskPerTrade,
            equity_percent: equityPercent,
            margin_rate: marginRate,
            size_mode: values.size_mode || 'fixed',
            fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
            contract_multiplier: contractMultiplier,
            take_profit_points: values.take_profit_points ? parseFloat(values.take_profit_points) : 0
        };
      } else if (strategyType === 'DKXStrategy') {
        params = {
            dkx_period: values.dkx_period ? parseInt(values.dkx_period) : 20,
            dkx_ma_period: values.dkx_ma_period ? parseInt(values.dkx_ma_period) : 10,
            atr_period: 14,
            atr_multiplier: values.atr_multiplier ? parseFloat(values.atr_multiplier) : 3.0,
            risk_per_trade: riskPerTrade,
            equity_percent: equityPercent,
            margin_rate: marginRate,
            size_mode: values.size_mode || 'fixed',
            fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
            contract_multiplier: contractMultiplier
        };
      } else if (strategyType === 'DKXPartialTakeProfitStrategy') {
        params = {
            dkx_period: values.dkx_period ? parseInt(values.dkx_period) : 20,
            dkx_ma_period: values.dkx_ma_period ? parseInt(values.dkx_ma_period) : 10,
            atr_period: 14,
            atr_multiplier: values.atr_multiplier ? parseFloat(values.atr_multiplier) : 3.0,
            risk_per_trade: riskPerTrade,
            equity_percent: equityPercent,
            margin_rate: marginRate,
            size_mode: values.size_mode || 'fixed',
            fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
            contract_multiplier: contractMultiplier,
            take_profit_points: values.take_profit_points ? parseFloat(values.take_profit_points) : 0
        };
      } else if (strategyType === 'DKXFixedTPSLStrategy') {
        params = {
            dkx_period: values.dkx_period ? parseInt(values.dkx_period) : 20,
            dkx_ma_period: values.dkx_ma_period ? parseInt(values.dkx_ma_period) : 10,
            take_profit_points: values.take_profit_points ? parseFloat(values.take_profit_points) : 100,
            stop_loss_points: values.stop_loss_points ? parseFloat(values.stop_loss_points) : 50,
            atr_period: 14,
            atr_multiplier: values.atr_multiplier ? parseFloat(values.atr_multiplier) : 3.0,
            risk_per_trade: riskPerTrade,
            equity_percent: equityPercent,
            margin_rate: marginRate,
            size_mode: values.size_mode || 'fixed',
            fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
            contract_multiplier: contractMultiplier
        };
      } else if (strategyType === 'DualMAFixedTPSLStrategy') {
        params = {
            fast_period: values.fast_period ? parseInt(values.fast_period) : 20,
            slow_period: values.slow_period ? parseInt(values.slow_period) : 55,
            ma_type: values.ma_type || 'SMA',
            sl_mode: values.sl_mode || 'points',
            sl_value: values.sl_value ? parseFloat(values.sl_value) : 50.0,
            tp_mode: values.tp_mode || 'points',
            tp_value: values.tp_value ? parseFloat(values.tp_value) : 100.0,
            size_mode: values.size_mode || 'fixed',
            fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
            contract_multiplier: contractMultiplier
        };
      } else if (strategyType === 'MA20MA55RiskRewardStrategy' || strategyType === 'MA20MA55RR3Strategy') {
        params = {
            fast_period: values.fast_period ? parseInt(values.fast_period) : 20,
            slow_period: values.slow_period ? parseInt(values.slow_period) : 55,
            risk_reward_ratio: Number(values.risk_reward_ratio ?? (strategyType === 'MA20MA55RR3Strategy' ? 3 : 2)),
            atr_period: values.atr_period ? parseInt(values.atr_period) : 14,
            atr_multiplier: values.atr_multiplier ? parseFloat(values.atr_multiplier) : 2.0,
            risk_per_trade: riskPerTrade,
            equity_percent: equityPercent,
            margin_rate: marginRate,
            size_mode: values.size_mode || 'fixed',
            fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
            contract_multiplier: contractMultiplier
        };
      } else if (strategyType === 'MA5MA20CrossoverStrategy') {
        params = {
            fast_period: values.fast_period ? parseInt(values.fast_period) : 5,
            slow_period: values.slow_period ? parseInt(values.slow_period) : 20,
            risk_per_trade: riskPerTrade,
            equity_percent: equityPercent,
            margin_rate: marginRate,
            size_mode: values.size_mode || 'fixed',
            fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
            contract_multiplier: contractMultiplier
        };
      } else if (strategyType === 'MA5MA55CrossoverStrategy') {
        params = {
            fast_period: values.fast_period ? parseInt(values.fast_period) : 5,
            slow_period: values.slow_period ? parseInt(values.slow_period) : 55,
            allow_reverse: values.allow_reverse !== undefined ? values.allow_reverse : true,
            risk_per_trade: riskPerTrade,
            equity_percent: equityPercent,
            margin_rate: marginRate,
            size_mode: values.size_mode || 'fixed',
            fixed_size: values.fixed_size ? parseInt(values.fixed_size) : DEFAULT_FIXED_LOTS,
            contract_multiplier: contractMultiplier
        };
      }

      if (isDirectionalMA55Strategy || isMA55144Strategy(strategyType)) params.size_mode = 'fixed';
      if (isMA55144Strategy(strategyType)) {
          params.fast_period = Number(values.fast_period ?? 55);
          params.slow_period = Number(values.slow_period ?? 144);
          if (!Number.isInteger(params.fast_period) || !Number.isInteger(params.slow_period) || params.fast_period <= 0 || params.fast_period >= params.slow_period) {
              throw new Error('均线周期必须为正整数，且快线周期须小于慢线周期');
          }
      }
      if (strategyType === 'MA20MA55RR3Strategy') {
          params.size_mode = 'fixed';
          params.exit_on_opposite_cross = values.exit_on_opposite_cross ?? false;
          for (const [key, fallback] of [['fast_period',20],['slow_period',55],['atr_period',14],['fixed_size',DEFAULT_FIXED_LOTS],['atr_multiplier',2],['risk_reward_ratio',3]]) {
              params[key] = Number(values[key] ?? fallback);
              if (!Number.isFinite(params[key]) || params[key] <= 0 ||
                  (['fast_period','slow_period','atr_period','fixed_size'].includes(key) && !Number.isInteger(params[key]))) {
                  throw new Error('均线、ATR周期和手数必须为正整数，ATR倍数和止盈倍数必须大于0');
              }
          }
          if (params.fast_period >= params.slow_period) throw new Error('快均线周期必须小于慢均线周期');
      }
      if (strategyType === 'MA20MA55PointExitStrategy') {
          params.size_mode = 'fixed';
          for (const [key, fallback, label] of [['take_profit_points',100,'盈利'],['stop_loss_points',50,'亏损']]) {
              params[key] = Number(values[key] ?? fallback);
              if (!Number.isFinite(params[key]) || params[key] <= 0) throw new Error(`${label}平仓点数必须大于0`);
          }
      }
      params.entry_delay_bars = Number(values.entry_delay_bars ?? 0);
      params.exit_delay_bars = Number(values.exit_delay_bars ?? 0);

      params.commission_rate = Number(values.commission_percent ?? 0.01) / 100;
      params.commission_per_lot = Number(values.commission_per_lot ?? 0);
      params.slippage_rate = Number(values.slippage_percent ?? 0) / 100;
      params.margin_rate = marginRate;
      return params;
}
