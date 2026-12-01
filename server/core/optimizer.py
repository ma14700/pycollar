import random
import json
import math
from . import strategy
from .constants import DEFAULT_INITIAL_CASH
from .engine import BacktestEngine
from .parameters import filter_strategy_params


OPTIMIZABLE_STRATEGIES = frozenset({
    'TrendFollowingStrategy', 'MA55BreakoutStrategy', 'DKXStrategy',
    'DKXPartialTakeProfitStrategy', 'DKXFixedTPSLStrategy',
})

class StrategyOptimizer:
    def __init__(self, engine=None):
        self.engine = engine if engine is not None else BacktestEngine()
        
    def optimize(self, symbol, period, initial_params, target_return=20.0, max_trials=10, start_date=None, end_date=None, strategy_name='TrendFollowingStrategy', data_source='main', data_provider='akshare', market_type='futures', initial_cash=DEFAULT_INITIAL_CASH, contract_month=None, baseline_result=None, synthesize_60=False, seed=None, expected_dates=None):
        """
        简单的随机搜索优化器
        :param symbol: 交易品种
        :param period: K线周期
        :param initial_params: 初始参数字典
        :param target_return: 目标收益率 (%)
        :param max_trials: 最大尝试次数
        :param start_date: 开始时间
        :param end_date: 结束时间
        :param strategy_name: 策略名称
        :return: (best_params, best_result)
        """
        if strategy_name not in OPTIMIZABLE_STRATEGIES or max_trials <= 0:
            return initial_params.copy(), None
        strategy_class = getattr(strategy, strategy_name)
        typed_params = filter_strategy_params(strategy_class, initial_params)
        initial_params = {**initial_params, **typed_params}
        rng = random if seed is None else random.Random(seed)
        best_result = None
        best_return = -float('inf')
        best_params = initial_params.copy()
        
        # 定义参数搜索空间
        param_ranges = {}
        
        if strategy_name == 'TrendFollowingStrategy':
            param_ranges = {
                'fast_period': list(range(5, 30, 2)),
                'slow_period': list(range(20, 100, 5)),
                'atr_period': [10, 14, 20, 30],
                'atr_multiplier': [1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0],
                'risk_per_trade': [0.01, 0.02, 0.03, 0.05]
            }
        elif strategy_name == 'MA55BreakoutStrategy':
             param_ranges = {
                'ma_period': [20, 34, 55, 89, 144],
                'macd_fast': [10, 12, 15],
                'macd_slow': [20, 26, 30],
                'macd_signal': [7, 9, 12],
                'atr_period': [14, 20],
                'atr_multiplier': [1.5, 2.0, 2.5, 3.0],
            }
             # 根据开仓模式调整优化参数
             if initial_params.get('size_mode') == 'fixed':
                 param_ranges['fixed_size'] = [1, 2, 3, 5]
             else:
                 param_ranges['risk_per_trade'] = [0.01, 0.02, 0.03, 0.05]
        elif strategy_name in ['DKXStrategy', 'DKXPartialTakeProfitStrategy', 'DKXFixedTPSLStrategy']:
             param_ranges = {
                'dkx_period': [10, 20, 30, 40],
                'dkx_ma_period': [5, 10, 15, 20],
                'atr_period': [10, 14, 20],
                'atr_multiplier': [2.0, 3.0, 4.0],
            }
             if strategy_name == 'DKXPartialTakeProfitStrategy':
                 param_ranges['take_profit_points'] = [30, 50, 80, 100, 150]
             elif strategy_name == 'DKXFixedTPSLStrategy':
                 param_ranges['take_profit_points'] = [50, 80, 100, 150, 200]
                 param_ranges['stop_loss_points'] = [30, 50, 80, 100]

        if baseline_result is None:
            baseline_result = self.engine.run(symbol, period, initial_params, initial_cash=initial_cash,
                start_date=start_date, end_date=end_date, strategy_name=strategy_name,
                data_source=data_source, data_provider=data_provider, market_type=market_type,
                contract_month=contract_month, synthesize_60=synthesize_60)
        def aligned(result):
            return expected_dates is None or [point['date'] for point in result.get('equity_curve', [])] == expected_dates

        if 'error' in baseline_result or not aligned(baseline_result):
            return initial_params.copy(), None
        metrics = baseline_result['metrics']
        best_return = (metrics['final_value'] / metrics['initial_cash'] - 1) * 100
        if not math.isfinite(best_return):
            return initial_params.copy(), None
        defaults = dict(strategy_class.params._getitems())
        tuned_defaults = {key: defaults[key] for key in param_ranges}
        seen = {json.dumps({**tuned_defaults, **typed_params}, sort_keys=True)}
        
        print(f"开始自动优化... 策略: {strategy_name}, 最大尝试: {max_trials}次")
        
        for i in range(max_trials):
            # 生成新参数
            trial_params = initial_params.copy()
            
            # 随机变异 1-3 个参数
            num_mutations = rng.randint(1, min(3, len(param_ranges)))
            for key in rng.sample(list(param_ranges), num_mutations):
                trial_params[key] = rng.choice(param_ranges[key])
            
            # 特定策略的约束检查
            if strategy_name == 'TrendFollowingStrategy':
                # 确保 fast < slow
                if 'fast_period' in trial_params and 'slow_period' in trial_params:
                    if trial_params['fast_period'] >= trial_params['slow_period']:
                        trial_params['slow_period'] = trial_params['fast_period'] + 5
            elif strategy_name == 'MA55BreakoutStrategy':
                # 确保 macd_fast < macd_slow
                if 'macd_fast' in trial_params and 'macd_slow' in trial_params:
                     if trial_params['macd_fast'] >= trial_params['macd_slow']:
                         trial_params['macd_slow'] = trial_params['macd_fast'] + 5

            signature = json.dumps({**tuned_defaults, **filter_strategy_params(strategy_class, trial_params)}, sort_keys=True)
            if signature in seen:
                continue
            seen.add(signature)
            print(f"优化尝试 #{i+1}: {trial_params}")
            
            # 运行回测
            result = self.engine.run(symbol, period, trial_params, initial_cash=initial_cash, start_date=start_date, end_date=end_date, strategy_name=strategy_name, data_source=data_source, data_provider=data_provider, market_type=market_type, contract_month=contract_month, synthesize_60=synthesize_60)
            
            if "error" in result or not aligned(result):
                continue
                
            # 计算收益率
            final_value = result['metrics']['final_value']
            trial_cash = result['metrics']['initial_cash']
            net_profit = final_value - trial_cash
            return_rate = (net_profit / trial_cash) * 100
            
            print(f"  -> 收益率: {return_rate:.2f}%")
            
            # 更新最佳结果
            if math.isfinite(return_rate) and return_rate > best_return + 1e-9:
                best_return = return_rate
                best_result = result
                best_params = trial_params
            
            # 检查是否达到目标
            if best_result is not None and target_return is not None and best_return > target_return:
                print(f"  -> 达到目标收益率! 停止优化。")
                break
                
        return best_params, best_result


    def validate_candidate(self, result, *, symbol, period, initial_params, **context):
        """Select once on the earlier window; evaluate both sets on untouched later bars."""
        dates = [point['date'] for point in result.get('equity_curve', [])]
        days = sorted({date[:10] for date in dates})
        if len(days) < 12:
            return {'triggered': False, 'message': '实际行情不足 12 个 K 线日期，无法切分训练和样本外验证区间。'}
        split = int(len(days) * 0.7)
        train = dict(start_date=days[0], end_date=days[split - 1])
        validation = dict(start_date=days[split], end_date=days[-1])
        settings = dict(symbol=symbol, period=period, **context)
        train_dates = [date for date in dates if date[:10] <= train['end_date']]
        validation_dates = [date for date in dates if date[:10] >= validation['start_date']]
        params, winner = self.optimize(initial_params=initial_params, **settings, **train, seed=42,
                                       expected_dates=train_dates, target_return=None)
        if winner is None:
            return {'triggered': False, 'message': '没有找到使用相同训练行情且优于原参数的候选，保留原报告。'}
        baseline = self.engine.run(strategy_params=initial_params, **settings, **validation)
        candidate = self.engine.run(strategy_params=params, **settings, **validation)
        runs = (baseline, candidate)
        if any('error' in run for run in runs):
            return {'triggered': False, 'message': '样本外回测无法运行，未生成对比。'}
        calendars = [[point['date'] for point in run.get('equity_curve', [])] for run in runs]
        if any(calendar != validation_dates for calendar in calendars):
            return {'triggered': False, 'message': '两项验证使用的实际 K 线日期无法对齐，未生成对比。'}
        strategy_class = getattr(strategy, context.get('strategy_name', 'TrendFollowingStrategy'))
        original = {**dict(strategy_class.params._getitems()), **initial_params,
                    **filter_strategy_params(strategy_class, initial_params)}
        return {'triggered': True, 'method': 'out_of_sample', 'train': train, 'validation': validation,
                'candidate_params': {key: value for key, value in params.items() if value != original.get(key)},
                'training_return': winner['metrics']['return_rate'],
                'original_return': baseline['metrics']['return_rate'],
                'optimized_return': candidate['metrics']['return_rate'],
                'original_trades': baseline['metrics']['total_trades'],
                'optimized_trades': candidate['metrics']['total_trades']}
