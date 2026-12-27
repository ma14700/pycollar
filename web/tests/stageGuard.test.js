import test from 'node:test';
import assert from 'node:assert/strict';
import { STAGE_GUARD, configuredStrategyValues, buildStrategyParameters, requiresFutures60, strategyOptions } from '../src/utils/backtestStrategies.js';
import { applyContractBacktest } from '../src/utils/contractBacktest.js';

test('C1 and C2 keep separate gap thresholds with MA144 reentry', () => {
    for (const [version, pct] of [['C1', 1.2], ['C2', 1.4]]) {
        const name = 'MA20MA55StageGuard' + version + 'Strategy';
        assert(strategyOptions.some(o => o.value === name));
        assert(requiresFutures60(name));
        const p = buildStrategyParameters(name, configuredStrategyValues(name, {}));
        assert.deepEqual([p.guard_pct, p.trail_activate_pct, p.big_candle_pct, p.reenter_after_stop], [2,3,pct,true]);
        assert.equal(applyContractBacktest({strategy_name:name,market_type:'futures',symbol:'JM0'},'2501').start_date,'2024-08-24');
    }
});

test('stage guard defaults and JM roll windows', () => {
    assert(strategyOptions.some(o => o.value === STAGE_GUARD));
    assert(requiresFutures60(STAGE_GUARD));
    const values = configuredStrategyValues(STAGE_GUARD, {});
    const p = buildStrategyParameters(STAGE_GUARD, values);
    assert.equal(p.reenter_after_stop, false);
    assert.equal(buildStrategyParameters(STAGE_GUARD, {...values,reenter_after_stop:true}).reenter_after_stop,true);
    assert.deepEqual([p.fast_period,p.slow_period,p.fixed_size,p.atr_period,p.sl_atr,p.guard_pct,p.trail_activate_pct,p.big_candle_pct,p.price_tick],
        [20,55,1,14,1,2,5,1.5,0.5]);
    assert.throws(() => buildStrategyParameters(STAGE_GUARD, {...values,guard_pct:5}));
    const req = {market_type:'futures',symbol:'JM0'};
    assert.equal(applyContractBacktest({...req,strategy_name:STAGE_GUARD},'2505').start_date,'2024-12-24');
    assert.equal(applyContractBacktest(req,'2505').start_date,'2024-12-01');
});

test('dual90 automatic tick and non-overlapping windows', () => {
    const name = 'MA20MA55Dual90Strategy';
    assert(requiresFutures60(name));
    const p = buildStrategyParameters(name, configuredStrategyValues(name, {}));
    assert.equal(p.reenter_after_stop, true);
    assert.equal(p.price_tick, undefined);
    const req = {strategy_name:name,market_type:'futures'};
    assert.equal(applyContractBacktest({...req,symbol:'A0'},'2605').start_date,'2025-12-24');
    assert.equal(applyContractBacktest({...req,symbol:'AG0'},'2602').start_date,'2025-11-24');
});

test('C uses fixed limited reentry without inheriting the original toggle', () => {
    const name = 'MA20MA55StageGuardCStrategy';
    assert(strategyOptions.some(o => o.value === name));
    assert(requiresFutures60(name));
    const p = buildStrategyParameters(name, {...configuredStrategyValues(name, {}), reenter_after_stop: false});
    assert.equal(p.reenter_after_stop, true);
    assert.deepEqual([p.fast_period,p.slow_period,p.fixed_size,p.atr_period,p.sl_atr,p.guard_pct,p.trail_activate_pct,p.big_candle_pct],
        [20,55,1,14,1,2,5,1.5]);
    assert.equal(applyContractBacktest({strategy_name:name,market_type:'futures',symbol:'JM0'},'2501').start_date,'2024-08-24');
});
