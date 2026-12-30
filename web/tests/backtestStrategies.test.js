import test from 'node:test';

test('55/144 strategies retain their independent defaults and fixed sizing',()=>{
    for(const name of ['MA55MA144CrossoverStrategy','MA55MA144LongOnlyStrategy','MA55MA144ShortOnlyStrategy']) {
        const defaults=defaultStrategyParameters(name);
        assert.equal(defaults.fast_period,55); assert.equal(defaults.slow_period,144);
        const params=buildStrategyParameters(name,{...defaults,fixed_size:3,size_mode:'equity_percent'});
        assert.equal(params.fast_period,55); assert.equal(params.slow_period,144);
        assert.equal(params.size_mode,'fixed'); assert.equal(params.fixed_size,3);
        assert.throws(()=>buildStrategyParameters(name,{...defaults,fast_period:55.5}),/均线周期/);
        assert.throws(()=>buildStrategyParameters(name,{...defaults,fast_period:144}),/均线周期/);
    }
});

test('execution controls default to zero and preserve explicitly saved positive offsets',()=>{
    const name='MA20MA55CrossoverStrategy';
    const defaults=defaultStrategyParameters(name);
    const params=buildStrategyParameters(name,defaults);
    assert.equal(params.entry_delay_bars,0); assert.equal(params.exit_delay_bars,0);
    const saved=buildStrategyParameters(name,{...defaults,entry_delay_bars:2,exit_delay_bars:3});
    assert.equal(saved.entry_delay_bars,2); assert.equal(saved.exit_delay_bars,3);
});

test('20/55 point exits have independent positive profit/loss distances and fixed sizing',()=>{
    const name='MA20MA55PointExitStrategy';
    const defaults=defaultStrategyParameters(name);
    assert.equal(defaults.fast_period,20); assert.equal(defaults.slow_period,55);
    assert.equal(defaults.take_profit_points,100); assert.equal(defaults.stop_loss_points,50);
    const params=buildStrategyParameters(name,{...defaults,take_profit_points:12.5,stop_loss_points:6.25,
        fixed_size:3,size_mode:'equity_percent',entry_delay_bars:2,exit_delay_bars:4});
    assert.equal(params.take_profit_points,12.5); assert.equal(params.stop_loss_points,6.25);
    assert.equal(params.size_mode,'fixed'); assert.equal(params.fixed_size,3);
    assert.equal(params.entry_delay_bars,2); assert.equal(params.exit_delay_bars,4);
    for(const key of ['take_profit_points','stop_loss_points']) for(const value of [0,-1,'bad']) {
        assert.throws(()=>buildStrategyParameters(name,{...defaults,[key]:value}));
    }
});

test('20/55 percentage big-candle trailing strategy retains defaults, fixed sizing and validation',()=>{
    const name='MA20MA55BigCandleTrailStrategy';
    const defaults=defaultStrategyParameters(name);
    assert.equal(defaults.fast_period,20); assert.equal(defaults.slow_period,55);
    assert.equal(defaults.trail_activate_pct,5); assert.equal(defaults.big_candle_pct,1.5);
    assert.equal(defaults.breakeven_floor,true);
    const params=buildStrategyParameters(name,{...defaults,trail_activate_pct:6.5,big_candle_pct:2,
        breakeven_floor:false,fixed_size:4,size_mode:'equity_percent',entry_delay_bars:1,exit_delay_bars:2});
    assert.equal(params.trail_activate_pct,6.5); assert.equal(params.big_candle_pct,2);
    assert.equal(params.breakeven_floor,false); assert.equal(params.size_mode,'fixed');
    assert.equal(params.fixed_size,4); assert.equal(params.entry_delay_bars,1); assert.equal(params.exit_delay_bars,2);
    assert.deepEqual(pickStrategyParameters({trail_activate_pct:6.5,big_candle_pct:2,breakeven_floor:false}),
        {trail_activate_pct:6.5,big_candle_pct:2,breakeven_floor:false});
    for(const key of ['trail_activate_pct','big_candle_pct']) for(const value of [0,-1,100,'bad']) {
        assert.throws(()=>buildStrategyParameters(name,{...defaults,[key]:value}));
    }
    assert.throws(()=>buildStrategyParameters(name,{...defaults,fast_period:55,slow_period:55}));
});

test('20/55 ATR chandelier strategy retains defaults, fixed sizing and validation',()=>{
    const name='MA20MA55ATRChandelierStrategy';
    const defaults=defaultStrategyParameters(name);
    assert.equal(defaults.entry_mode,'breakout');
    assert.equal(defaults.fast_period,20); assert.equal(defaults.slow_period,55);
    assert.equal(defaults.breakout_bars,12); assert.equal(defaults.atr_period,14);
    assert.equal(defaults.max_dist_atr,2.5); assert.equal(defaults.sl_atr,2.0);
    assert.equal(defaults.activate_r,1.0); assert.equal(defaults.trail_atr,2.5);
    assert.equal(defaults.trail_mode,'chandelier'); assert.equal(defaults.swing_bars,4);
    assert.equal(defaults.swing_buffer_mode,'atr'); assert.equal(defaults.swing_buffer_value,0.3);
    const params=buildStrategyParameters(name,{...defaults,entry_mode:'crossover',breakout_bars:8,
        max_dist_atr:0,activate_r:0,trail_mode:'swing',trail_atr:2.0,swing_bars:3,
        swing_buffer_mode:'pct',swing_buffer_value:0.3,fixed_size:3,size_mode:'equity_percent'});
    assert.equal(params.entry_mode,'crossover'); assert.equal(params.breakout_bars,8);
    assert.equal(params.max_dist_atr,0); assert.equal(params.activate_r,0);
    assert.equal(params.trail_mode,'swing'); assert.equal(params.swing_bars,3);
    assert.equal(params.swing_buffer_mode,'pct'); assert.equal(params.swing_buffer_value,0.3);
    assert.equal(params.trail_atr,2.0); assert.equal(params.fixed_size,3);
    assert.equal(params.size_mode,'fixed');
    assert.deepEqual(pickStrategyParameters({entry_mode:'breakout',breakout_bars:12,max_dist_atr:2.5,sl_atr:2,activate_r:1,trail_mode:'swing',trail_atr:2.5,swing_bars:4,swing_buffer_mode:'points',swing_buffer_value:4}),
        {entry_mode:'breakout',breakout_bars:12,max_dist_atr:2.5,sl_atr:2,activate_r:1,trail_mode:'swing',trail_atr:2.5,swing_bars:4,swing_buffer_mode:'points',swing_buffer_value:4});
    assert.throws(()=>buildStrategyParameters(name,{...defaults,entry_mode:'bad'}));
    assert.throws(()=>buildStrategyParameters(name,{...defaults,trail_mode:'bad'}));
    assert.throws(()=>buildStrategyParameters(name,{...defaults,swing_buffer_mode:'bad'}));
    assert.throws(()=>buildStrategyParameters(name,{...defaults,swing_bars:0}));
    assert.throws(()=>buildStrategyParameters(name,{...defaults,swing_buffer_value:-1}));
    assert.throws(()=>buildStrategyParameters(name,{...defaults,swing_trend_bar_only:'yes'}));
    assert.throws(()=>buildStrategyParameters(name,{...defaults,swing_min_body_atr:-0.1}));
    assert.throws(()=>buildStrategyParameters(name,{...defaults,sl_atr:0}));
    assert.throws(()=>buildStrategyParameters(name,{...defaults,trail_atr:0}));
    assert.throws(()=>buildStrategyParameters(name,{...defaults,breakout_bars:0}));

    const preset='MA20MA55BreakoutSwingBullStrategy';
    const pDefaults=defaultStrategyParameters(preset);
    assert.equal(pDefaults.trail_mode,'swing');
    assert.equal(pDefaults.swing_bars,1);
    assert.equal(pDefaults.swing_buffer_mode,'atr');
    assert.equal(pDefaults.swing_buffer_value,0.3);
    assert.equal(pDefaults.swing_trend_bar_only,true);
    assert.equal(pDefaults.swing_min_body_atr,0);
    const built=buildStrategyParameters(preset,{});
    assert.equal(built.trail_mode,'swing');
    assert.equal(built.swing_bars,1);
    assert.equal(built.swing_trend_bar_only,true);
    assert.equal(built.swing_min_body_atr,0);
    const builtFiltered=buildStrategyParameters(preset,{swing_min_body_atr:0.5});
    assert.equal(builtFiltered.swing_min_body_atr,0.5);
    assert.equal(built.size_mode,'fixed');
});
import assert from 'node:assert/strict';
import { defaultStrategyParameters, configuredStrategyValues, buildStrategyParameters, pickStrategyParameters, strategyOptions } from '../src/utils/backtestStrategies.js';
import { createBacktestTask } from '../src/utils/backtestTask.js';
import { buildBacktestSaveRequests } from '../src/utils/backtestSave.js';

test('stage guard defaults to one lot, other strategies to two, with editable sizes', () => {
    for (const { value: name } of strategyOptions) {
        const lots = ['MA20MA55StageGuardCStrategy','MA20MA55StageGuardC1Strategy','MA20MA55StageGuardC1PlusStrategy','MA20MA55StageGuardC2Strategy','MA20MA55StageGuardCATR1Strategy','MA20MA55StageGuardCATR2Strategy','MA20MA55StageGuardCATRBalancedStrategy','MA20MA55StageGuardStrategy','MA20MA55Dual90Strategy'].includes(name) ? 1 : 2;
        assert.equal(configuredStrategyValues(name, {}).fixed_size, lots, name);
        assert.equal(buildStrategyParameters(name, {}).fixed_size, lots, name);
        assert.equal(buildStrategyParameters(name, configuredStrategyValues(name, {}, { fixed_size: 4 })).fixed_size, 4, name);
    }
});

test('C-ATR presets expose ATR-scaled defaults and validate thresholds', () => {
    for (const [name, sl, guard, big] of [
        ['MA20MA55StageGuardCATR1Strategy', 1, 3, 2],
        ['MA20MA55StageGuardCATR2Strategy', 1.25, 3, 2],
        ['MA20MA55StageGuardCATRBalancedStrategy', 1, 2, 1.5],
    ]) {
        const defaults = defaultStrategyParameters(name);
        assert.equal(defaults.sl_atr, sl);
        assert.equal(defaults.guard_atr, guard);
        assert.equal(defaults.trail_atr, 5);
        assert.equal(defaults.big_atr, big);
        assert.equal(defaults.reenter_after_stop, true);
        const built = buildStrategyParameters(name, defaults);
        assert.equal(built.sl_atr, sl);
        assert.equal(built.guard_atr, guard);
        assert.equal(built.trail_atr, 5);
        assert.equal(built.big_atr, big);
        assert.equal(built.fixed_size, 1);
        assert.throws(() => buildStrategyParameters(name, { ...defaults, guard_atr: 5, trail_atr: 5 }));
        assert.throws(() => buildStrategyParameters(name, { ...defaults, big_atr: 0 }));
    }
});

test('fixed risk crossover strategy matches backend default for reentry', () => {
    const name = 'MA20MA55FixedRiskStrategy';
    assert.equal(defaultStrategyParameters(name).reenter_after_stop, false);
    assert.equal(buildStrategyParameters(name, {}).reenter_after_stop, false);
    assert.equal(buildStrategyParameters(name, { reenter_after_stop: true }).reenter_after_stop, true);
});

test('ATR 3R strategy preserves independent defaults and exit switch', () => {
    const name = 'MA20MA55RR3Strategy';
    const defaults = defaultStrategyParameters(name);
    const params = buildStrategyParameters(name, { ...defaults, fixed_size: 2, entry_delay_bars: 3, exit_delay_bars: 4 });
    assert.equal(params.fast_period, 20); assert.equal(params.slow_period, 55);
    assert.equal(params.risk_reward_ratio, 3); assert.equal(params.atr_multiplier, 2);
    assert.equal(params.atr_period, 14); assert.equal(params.exit_on_opposite_cross, false);
    assert.equal(params.entry_delay_bars, 3); assert.equal(params.exit_delay_bars, 4);
    assert.equal(params.size_mode, 'fixed');
    assert.equal(buildStrategyParameters(name, { ...defaults, exit_on_opposite_cross: true }).exit_on_opposite_cross, true);
    assert.deepEqual(pickStrategyParameters({ exit_on_opposite_cross: false }), { exit_on_opposite_cross: false });
    for (const key of ['atr_period','atr_multiplier','risk_reward_ratio','fixed_size']) {
        for (const value of [0,-1,'bad']) assert.throws(() => buildStrategyParameters(name, { ...defaults, [key]: value }));
    }
    assert.equal(defaultStrategyParameters('MA20MA55RiskRewardStrategy').risk_reward_ratio, 2);
});

test('strategy defaults keep distinct MA periods, direction parameters and exits', () => {
    const common = { fixed_size: 3, margin_rate: .12, entry_delay_bars: 2, exit_delay_bars: 3 };
    for (const [name,fast,slow,exit] of [
        ['MA5MA55CrossoverStrategy',5,55], ['MA20MA60CrossoverStrategy',20,60],
        ['MA20MA144LongOnlyStrategy',20,144,55], ['MA20MA144CrossExitLongShortStrategy',20,144,144],
    ]) {
        const params = buildStrategyParameters(name,{...common,...defaultStrategyParameters(name)});
        assert.equal(params.fast_period,fast);assert.equal(params.slow_period,slow);
        if (exit) assert.equal(params.exit_period,exit);
        assert.equal(params.fixed_size,3);assert.equal(params.margin_rate,.12);
        assert.equal(params.entry_delay_bars,2);assert.equal(params.exit_delay_bars,3);
    }
    for (const option of strategyOptions) assert(Object.keys(buildStrategyParameters(option.value, {...common,...defaultStrategyParameters(option.value)})).length > 3, option.value);
});

test('per-strategy drafts preserve explicit booleans and ignore common dates and lot size', () => {
    assert.deepEqual(pickStrategyParameters({ fast_period:5,allow_reverse:false,fixed_size:3,margin_rate:.12,symbol:['JM0'],period:'daily' }), {fast_period:5,allow_reverse:false,fixed_size:3});
    const draft={...defaultStrategyParameters('MA5MA55CrossoverStrategy'),fast_period:7,slow_period:80,allow_reverse:false};
    const params=buildStrategyParameters('MA5MA55CrossoverStrategy',{...draft,fixed_size:2,entry_delay_bars:1,exit_delay_bars:1});
    assert.equal(params.fast_period,7);assert.equal(params.slow_period,80);assert.equal(params.allow_reverse,false);
    assert.equal(defaultStrategyParameters('MA20MA144LongOnlyStrategy').fast_period,20);
});

test('fusion submission retains each strategy lot count and rejects odd partial exits', () => {
    const name = 'FusionS1BEStrategy';
    const config = pickStrategyParameters({ fixed_size: 8 });
    assert.equal(buildStrategyParameters(name, configuredStrategyValues(name, { fixed_size: 2 }, config)).fixed_size, 8);
    assert.equal(buildStrategyParameters(name, configuredStrategyValues(name, { fixed_size: 8 })).fixed_size, 2);
    assert.throws(() => buildStrategyParameters(name, { fixed_size: 3 }), /偶数/);
    assert.equal(buildStrategyParameters('FusionS2Strategy', { fixed_size: 3 }).fixed_size, 3);
});

test('daily MACD strategy keeps the requested 20/60 periods and common execution delays',()=>{
    const params=buildStrategyParameters('MA20MA60DailyMACDStrategy',{fast_period:5,slow_period:55,fixed_size:3,margin_rate:.12,entry_delay_bars:2,exit_delay_bars:3});
    assert.equal(params.fast_period,20);assert.equal(params.slow_period,60);assert.equal(params.size_mode,'fixed');
    assert.equal(params.fixed_size,3);assert.equal(params.entry_delay_bars,2);assert.equal(params.exit_delay_bars,3);
});

test('same-symbol different-strategy queue preserves identities, failures and save payloads', async () => {
    const names=['MA20MA144LongOnlyStrategy','MA20MA144ShortOnlyStrategy'];
    const tasks=['JM2701','JM2605'].flatMap(symbol=>names.map(strategy_name=>({payload:{symbol,strategy_name,
        strategy_params:{fixed_size:2,entry_delay_bars:1},period:'daily'}})));
    const calls=[];
    const queue=createBacktestTask(async payload=>{
        calls.push(payload);
        if (payload.symbol==='JM2701' && payload.strategy_name===names[1]) throw Error('failed');
        return {metrics:{net_profit:10,initial_cash:1000,final_value:1010}};
    });
    await queue.start({tasks});
    const {results}=queue.getSnapshot();
    assert.equal(calls.length,4);assert.equal(results.summary.success,3);
    assert.equal(results.items[1].strategy_name,names[1]);
    const saves=buildBacktestSaveRequests(results);
    assert.deepEqual(saves.map(p=>[p.symbol,p.strategy_name]),[['JM2701',names[0]],['JM2605',names[0]],['JM2605',names[1]]]);
});

test('C1+ keeps C1 thresholds and allows an explicit early entry experiment', () => {
    const name = 'MA20MA55StageGuardC1PlusStrategy';
    const params = buildStrategyParameters(name, configuredStrategyValues(name, {}));
    assert.equal(params.early_macd, false);
    assert.equal(params.big_candle_pct, 1.2);
    assert.equal(params.trail_activate_pct, 3);
    assert.equal(buildStrategyParameters(name, {early_macd:true}).early_macd, true);
});
