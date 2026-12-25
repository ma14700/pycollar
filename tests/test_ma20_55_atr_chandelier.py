"""MA20/55 顺势突破 + 限追 + 激活式 ATR 吊灯移动止盈策略单元测试。"""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from core import engine
from core.strategy_atr_chandelier import MA20MA55ATRChandelierStrategy
import main as server_main


NAME = 'MA20MA55ATRChandelierStrategy'


def make_frame(rows):
    """根据 (open, high, low, close) 列表构造 60 分钟行情 DataFrame。"""
    index = pd.date_range('2025-01-01 09:00:00', periods=len(rows), freq='h')
    return pd.DataFrame(
        {
            'Open': [r[0] for r in rows],
            'High': [r[1] for r in rows],
            'Low': [r[2] for r in rows],
            'Close': [r[3] for r in rows],
            'Volume': [1000.0] * len(rows),
            'OpenInterest': [500.0] * len(rows),
        },
        index=index,
    )


def run_strategy(frame, **params):
    """通过真实 BacktestEngine 运行激活式 ATR 吊灯策略并返回结果。"""
    base = {
        'entry_mode': 'breakout',
        'fast_period': 3,
        'slow_period': 6,
        'breakout_bars': 3,
        'atr_period': 3,
        'max_dist_atr': 10.0,
        'sl_atr': 2.0,
        'activate_r': 1.0,
        'trail_atr': 2.5,
        'fixed_size': 2,
        'contract_multiplier': 10,
        'margin_rate': 0.1,
        'commission_rate': 0.0,
        'size_mode': 'fixed',
        'print_log': False,
    }
    base.update(params)
    with patch.object(engine, 'fetch_data', return_value=frame), contextlib.redirect_stdout(io.StringIO()):
        return engine.BacktestEngine().run(
            'JM0',
            '60',
            base,
            initial_cash=1_000_000.0,
            strategy_name=NAME,
            data_provider='tqsdk',
        )


class ATRChandelierStrategyTests(unittest.TestCase):
    def test_validate_params_rejects_invalid_values(self):
        base = {
            'entry_mode': 'breakout',
            'fast_period': 20,
            'slow_period': 55,
            'breakout_bars': 12,
            'atr_period': 14,
            'max_dist_atr': 2.5,
            'sl_atr': 2.0,
            'activate_r': 1.0,
            'trail_atr': 2.5,
            'fixed_size': 2,
            'size_mode': 'fixed',
        }
        MA20MA55ATRChandelierStrategy.validate_params(base)
        MA20MA55ATRChandelierStrategy.validate_params({**base, 'entry_mode': 'crossover', 'max_dist_atr': 0, 'activate_r': 0})
        for bad in (
            {'entry_mode': 'unknown'},
            {'trail_mode': 'bad'},
            {'swing_buffer_mode': 'bad'},
            {'swing_bars': 0},
            {'swing_buffer_value': -0.1},
            {'swing_trend_bar_only': 'yes'},
            {'swing_min_body_atr': -0.1},
            {'swing_min_body_atr': True},
            {'fast_period': 55, 'slow_period': 55},
            {'breakout_bars': 0},
            {'atr_period': 0},
            {'fixed_size': 0},
            {'max_dist_atr': -0.1},
            {'activate_r': -0.5},
            {'sl_atr': 0},
            {'trail_atr': -1},
            {'size_mode': 'equity_percent'},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    MA20MA55ATRChandelierStrategy.validate_params({**base, **bad})

    def test_breakout_long_activates_chandelier_after_1r_and_exits_monotonically(self):
        # 构造平稳上升趋势：MA3 > MA6，ATR 稳定为 2.0
        rows = [
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.5, 101.5, 99.5, 100.5),
            (101.0, 102.0, 100.0, 101.0),
            (101.0, 102.0, 100.0, 101.0),
            # 突破前3根高点 102.0 -> 信号根收盘 103.0，ATR=(2+2+3)/3 ≈ 2.3333
            (101.0, 103.0, 100.0, 103.0),
            # 次根开盘 103.0 买多；1R = 2.0 * 2.3333 = 4.6667，初始止损 = 98.3333
            # 当根最高 105.5（浮盈 2.5 < 1R），不得激活吊灯
            (103.0, 105.5, 102.0, 105.0),
            # 本根最高 109.0（浮盈 6.0 >= 1R），收盘后激活吊灯：109.0 - 2.5 * ATR_now
            (105.0, 109.0, 104.5, 108.0),
            # 本根继续创高 110.0，收盘后吊灯继续单向上移
            (108.0, 110.0, 107.0, 109.0),
            # 本根大幅下探至 98.0，应该精准在吊灯止盈位（高于成本 100）成交，而非初始止损 98.33
            (109.0, 109.5, 98.0, 102.0),
            (102.0, 103.0, 101.0, 102.0),
        ]
        res = run_strategy(make_frame(rows), sl_atr=2.0, activate_r=1.0, trail_atr=1.5)
        self.assertNotIn('error', res)
        trades = res['trades']
        self.assertEqual(len(trades), 2)
        self.assertEqual(trades[0]['action'], '买多')
        self.assertAlmostEqual(trades[0]['price'], 103.0, places=2)
        self.assertEqual(trades[1]['action'], '平多')
        # 吊灯位必然已大幅上移至高于开仓价 103.0
        self.assertGreater(trades[1]['price'], 103.0)
        self.assertTrue(any('激活移动止盈' in log for log in res['logs']))
        self.assertTrue(any('ATR吊灯止盈成交' in log for log in res['logs']))

    def test_entry_bar_protection_fires_immediately_on_adverse_spike(self):
        # 入场当根 K 线盘中暴跌，应立即触发初始 ATR 硬止损，绝不裸奔
        rows = [
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.5, 101.5, 99.5, 100.5),
            (101.0, 102.0, 100.0, 101.0),
            (101.0, 102.0, 100.0, 101.0),
            # 突破前3根高点 102.0 -> 信号根收盘 103.0
            (101.0, 103.0, 100.0, 103.0),
            # 入场当根开盘 103.0 成交后直接暴跌至 90.0，初始止损约 98.33 必须当根成交
            (103.0, 103.2, 90.0, 91.0),
            (91.0, 92.0, 90.0, 91.5),
        ]
        res = run_strategy(make_frame(rows), sl_atr=2.0, activate_r=1.0, trail_atr=2.5)
        self.assertNotIn('error', res)
        trades = res['trades']
        self.assertEqual(len(trades), 2)
        self.assertEqual(trades[0]['action'], '买多')
        self.assertEqual(trades[1]['action'], '平多')
        self.assertAlmostEqual(trades[1]['price'], 103.0 - 2.0 * (2.0 + 2.0 + 3.0) / 3.0, places=2)
        self.assertTrue(any('初始ATR止损成交' in log for log in res['logs']))

    def test_max_dist_atr_blocks_overextended_breakout(self):
        # 突破但收盘价远离 MA6（> 0.5 ATR），应被限追过滤拦下不开仓
        rows = [
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.5, 101.5, 99.5, 100.5),
            (101.0, 102.0, 100.0, 101.0),
            (101.0, 102.0, 100.0, 101.0),
            (101.0, 110.0, 100.0, 110.0),
            (110.0, 111.0, 109.0, 110.5),
            (110.5, 111.5, 109.5, 111.0),
        ]
        res = run_strategy(make_frame(rows), max_dist_atr=0.5)
        self.assertNotIn('error', res)
        self.assertEqual(len(res['trades']), 0)

    def test_short_breakout_and_crossover_mode(self):
        # 对称空头突破 + 激活吊灯
        rows = [
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (99.5, 100.5, 98.5, 99.5),
            (99.0, 100.0, 98.0, 99.0),
            (99.0, 100.0, 98.0, 99.0),
            # 向下突破前3根低点 98.0
            (99.0, 100.0, 97.0, 97.0),
            # 跌到 90.0 激活吊灯
            (97.0, 97.5, 90.0, 91.0),
            # 暴涨触发吊灯平空
            (91.0, 105.0, 90.5, 104.0),
            (104.0, 105.0, 103.0, 104.0),
        ]
        res = run_strategy(make_frame(rows), entry_mode='breakout', sl_atr=2.0, activate_r=1.0, trail_atr=1.5)
        self.assertNotIn('error', res)
        self.assertEqual(res['trades'][0]['action'], '卖空')
        self.assertEqual(res['trades'][1]['action'], '平空')
        self.assertLess(res['trades'][1]['price'], 97.0)

        # crossover 模式冒烟验证
        res_cross = run_strategy(make_frame(rows), entry_mode='crossover')
        self.assertNotIn('error', res_cross)
        self.assertEqual(res_cross['metrics'].get('open_trades', 0), 0)

    def test_swing_low_high_trailing_with_points_buffer_and_short(self):
        # 多头：突破后浮盈达 1R 激活 swing 模式（近 2 根低点 - 0.5 点），验证只上移不下移与精准成交
        rows = [
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.5, 101.5, 99.5, 100.5),
            (101.0, 102.0, 100.0, 101.0),
            (101.0, 102.0, 100.0, 101.0),
            # 信号根收盘 103.0 突破前3高 102.0
            (101.0, 103.0, 100.0, 103.0),
            # 开多 103.0；最高 108.5 激活 1R（1R≈4.67）；近2根低点 = min(100.0, 102.5) = 100.0 -> 止盈线 99.5
            (103.0, 108.5, 102.5, 107.0),
            # 本根低点 105.0，近2根低点 = min(102.5, 105.0) = 102.5 -> 止盈线上移至 102.0
            (107.0, 109.0, 105.0, 108.0),
            # 本根低点 106.0，近2根低点 = min(105.0, 106.0) = 105.0 -> 止盈线上移至 104.5
            (108.0, 110.0, 106.0, 109.0),
            # 下探击穿 104.5 -> 精准在 104.5 触发高低点外扩止盈平多
            (108.5, 109.0, 103.0, 104.0),
            (104.0, 105.0, 103.5, 104.5),
        ]
        res = run_strategy(
            make_frame(rows),
            trail_mode='swing',
            swing_bars=2,
            swing_buffer_mode='points',
            swing_buffer_value=0.5,
        )
        self.assertNotIn('error', res)
        self.assertEqual(len(res['trades']), 2)
        self.assertEqual(res['trades'][0]['action'], '买多')
        self.assertEqual(res['trades'][1]['action'], '平多')
        self.assertAlmostEqual(res['trades'][1]['price'], 104.5, places=2)
        self.assertTrue(any('高低点外扩止盈成交' in log for log in res['logs']))

    def test_swing_trend_bar_only_ignores_bear_candle_when_long(self):
        # 多头激活 1R 后，若下一根是阴线（Close < Open）但 Low 更高，不得用阴线抬升止盈线
        rows = [
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.5, 101.5, 99.5, 100.5),
            (101.0, 102.0, 100.0, 101.0),
            (101.0, 102.0, 100.0, 101.0),
            # 突破前3高 102.0
            (101.0, 103.0, 100.0, 103.0),
            # 阳线冲高 108.5 激活 1R（Low=102.5），新止盈线 = 102.5 - 0.5 = 102.0
            (103.0, 108.5, 102.5, 107.0),
            # 阴线（Open 107.0, Close 106.5），虽然 Low=106.0 更高，但仅顺向K线模式必须忽略它！
            (107.0, 107.2, 106.0, 106.5),
            # 回踩至 104.0：若误用了阴线则会在 105.5 提前平仓；正确行为是不触发
            (106.5, 107.0, 104.0, 106.0),
            # 再跌破 102.0 -> 精准在 102.0（而非 105.5）离场
            (106.0, 106.2, 101.0, 101.5),
            (101.5, 102.0, 101.0, 101.5),
        ]
        res = run_strategy(
            make_frame(rows),
            trail_mode='swing',
            swing_bars=1,
            swing_buffer_mode='points',
            swing_buffer_value=0.5,
            swing_trend_bar_only=True,
        )
        self.assertNotIn('error', res)
        self.assertEqual(len(res['trades']), 2)
        self.assertAlmostEqual(res['trades'][1]['price'], 102.0, places=2)

    def test_swing_min_body_atr_ignores_small_trend_candle(self):
        # 多头激活 1R 后，若下一根虽是阳线但实体小于 0.5*ATR，必须忽略抬升
        rows = [
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 101.0, 99.0, 100.0),
            (100.5, 101.5, 99.5, 100.5),
            (101.0, 102.0, 100.0, 101.0),
            (101.0, 102.0, 100.0, 101.0),
            # 突破前3高 102.0
            (101.0, 103.0, 100.0, 103.0),
            # 大阳线冲高 108.5 激活 1R（实体=4.0, ATR<=4.0, >=0.5*ATR），新止盈线 = 102.5 - 0.5 = 102.0
            (103.0, 108.5, 102.5, 107.0),
            # 小阳线（实体=0.3, 远小于 0.5*ATR），虽然 Low=106.5 更高，但必须忽略！
            (107.0, 107.8, 106.5, 107.3),
            # 回踩至 104.0：若误用了小阳线则会在 106.0 提前平仓；正确行为是不触发
            (107.2, 107.5, 104.0, 106.0),
            # 跌破 102.0 -> 精准在 102.0 离场
            (106.0, 106.2, 101.0, 101.5),
            (101.5, 102.0, 101.0, 101.5),
        ]
        res = run_strategy(
            make_frame(rows),
            trail_mode='swing',
            swing_bars=1,
            swing_buffer_mode='points',
            swing_buffer_value=0.5,
            swing_trend_bar_only=True,
            swing_min_body_atr=0.5,
        )
        self.assertNotIn('error', res)
        self.assertEqual(len(res['trades']), 2)
        self.assertAlmostEqual(res['trades'][1]['price'], 102.0, places=2)

    def test_swing_bull_preset_strategy_is_registered_and_runs(self):
        rows = [
            (100.0, 101.0, 99.0, 100.0),
        ] * 80
        with patch.object(engine, 'fetch_data', return_value=make_frame(rows)), contextlib.redirect_stdout(io.StringIO()):
            res = engine.BacktestEngine().run(
                'JM0',
                '60',
                {'fixed_size': 2, 'contract_multiplier': 10, 'margin_rate': 0.1, 'commission_rate': 0.0, 'size_mode': 'fixed', 'print_log': False},
                initial_cash=1_000_000.0,
                strategy_name='MA20MA55BreakoutSwingBullStrategy',
                data_provider='tqsdk',
            )
        self.assertNotIn('error', res)

    def test_strategy_code_endpoint_exposes_new_module(self):
        payload = server_main.get_strategy_code('strategy_atr_chandelier.py')
        self.assertEqual(payload['module'], 'strategy_atr_chandelier.py')
        self.assertIn('class MA20MA55ATRChandelierStrategy', payload['code'])
        self.assertTrue(any(m['key'] == 'strategy_atr_chandelier.py' for m in payload['modules']))


if __name__ == '__main__':
    unittest.main()
