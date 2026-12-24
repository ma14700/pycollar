"""20/55 百分比大阳线/大阴线结构移动止盈策略单元测试。"""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from core import engine
from core.strategy_big_candle_trail import MA20MA55BigCandleTrailStrategy
import main as server_main


NAME = 'MA20MA55BigCandleTrailStrategy'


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
    """通过真实 BacktestEngine 运行新策略并返回完整结果。"""
    base = {
        'fast_period': 3,
        'slow_period': 6,
        'trail_activate_pct': 5.0,
        'big_candle_pct': 1.5,
        'breakeven_floor': True,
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


class BigCandleTrailStrategyTests(unittest.TestCase):
    def test_validate_params_rejects_invalid_values(self):
        base = {
            'fast_period': 20,
            'slow_period': 55,
            'fixed_size': 2,
            'trail_activate_pct': 5.0,
            'big_candle_pct': 1.5,
            'breakeven_floor': True,
            'size_mode': 'fixed',
        }
        MA20MA55BigCandleTrailStrategy.validate_params(base)
        for bad in (
            {'fast_period': 55, 'slow_period': 55},
            {'fast_period': 0},
            {'fixed_size': 0},
            {'trail_activate_pct': 0},
            {'trail_activate_pct': -1},
            {'trail_activate_pct': 100},
            {'big_candle_pct': 0},
            {'big_candle_pct': 100},
            {'breakeven_floor': 'yes'},
            {'size_mode': 'equity_percent'},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    MA20MA55BigCandleTrailStrategy.validate_params({**base, **bad})

    def test_long_big_candle_trailing_advances_monotonically_and_waits_for_next_cross(self):
        # 先低位震荡后向上金叉：MA3 上穿 MA6
        rows = [
            (102.0, 102.5, 101.5, 102.0),
            (101.5, 102.0, 101.0, 101.5),
            (101.0, 101.5, 100.5, 101.0),
            (100.5, 101.0, 100.0, 100.5),
            (100.0, 100.5, 99.5, 100.0),
            (99.5, 100.0, 99.0, 99.5),
            (99.5, 100.0, 99.0, 99.5),
            # 触发金叉（收盘 103，MA3 > MA6）
            (100.0, 103.5, 99.8, 103.0),
            # 次根开盘 103.0 买多成交；当根收小阳线（+0.5%，不是大阳线），浮盈未超 5%
            (103.0, 104.0, 102.5, 103.5),
            # 大阳线 #1：开 103.5 收 106.0（+2.42% >= 1.5%），低点 103.2；浮盈最高 106.5 (+3.4% < 5%) 暂未激活
            (103.5, 106.5, 103.2, 106.0),
            # 小阳线冲高到 109.0（+5.83% >= 5%），激活移动止盈！此时最近大阳线低点为 103.2（且 >= 成本 103.0）
            (106.0, 109.0, 105.8, 106.5),
            # 盘中回踩到 104.5（高于 103.2，不触发），随后再出大阳线 #2：开 105.0 收 110.0（+4.76%），低点 104.5 -> 止盈上移至 104.5
            (105.0, 110.5, 104.5, 110.0),
            # 盘中再出大阳线 #3 但低点 104.0 更低 -> 只进不退，止盈位必须保持在 104.5！
            (104.5, 112.0, 104.0, 111.5),
            # 随后一根小阳线（+0.4%，实体 < 1.5%，低点 111.0）-> 普通阳线不能抬高止盈位
            (111.5, 112.5, 111.0, 112.0),
            # 随后回踩跌破 104.5（最低 103.8，开盘 111.5）-> 精准在 104.5 触发大阳线移动止盈平仓！
            (111.5, 111.8, 103.8, 105.0),
            # 止盈后即使继续上涨，在无新交叉前必须保持空仓不重复开多
            (106.0, 115.0, 105.5, 114.0),
            (114.0, 118.0, 113.5, 117.0),
            (117.0, 119.0, 116.5, 118.0),
        ]
        res = run_strategy(make_frame(rows))
        self.assertNotIn('error', res)
        trades = res['trades']
        self.assertEqual(len(trades), 2)
        self.assertEqual(trades[0]['action'], '买多')
        self.assertAlmostEqual(trades[0]['price'], 103.0, places=2)
        self.assertEqual(trades[1]['action'], '平多')
        self.assertAlmostEqual(trades[1]['price'], 104.5, places=2)
        self.assertTrue(any('大阳线移动止盈成交' in log for log in res['logs']))

    def test_short_big_candle_trailing_exits_at_last_big_bear_high(self):
        # 先高位震荡后死叉做空
        rows = [
            (98.0, 98.5, 97.5, 98.0),
            (99.0, 99.5, 98.5, 99.0),
            (100.0, 100.5, 99.5, 100.0),
            (101.0, 101.5, 100.5, 101.0),
            (101.5, 102.0, 101.0, 101.5),
            (102.0, 102.5, 101.5, 102.0),
            (102.0, 102.5, 101.5, 102.0),
            # 死叉信号
            (101.5, 101.8, 97.5, 98.0),
            # 次根开盘 98.0 卖空成交，并顺势收大阴线 #1：开 98.0 收 94.0 (-4.08%)，高点 98.5
            (98.0, 98.5, 93.8, 94.0),
            # 再跌破 5% 浮盈（最低 92.0，浮盈 6.12% >= 5%）且收大阴线 #2：开 94.0 收 92.2 (-1.91%)，高点 94.8 -> 移动止盈下移至 94.8
            (94.0, 94.8, 92.0, 92.2),
            # 反弹冲破 94.8（开 92.5，最高 96.0）-> 在 94.8 触发空单移动止盈平仓
            (92.5, 96.0, 92.2, 95.5),
            # 后续保持低位无新交叉，确认空仓不追单
            (95.0, 95.5, 91.0, 91.5),
            (91.5, 92.0, 90.0, 90.5),
        ]
        res = run_strategy(make_frame(rows))
        self.assertNotIn('error', res)
        trades = res['trades']
        self.assertEqual(len(trades), 2)
        self.assertEqual(trades[0]['action'], '卖空')
        self.assertAlmostEqual(trades[0]['price'], 98.0, places=2)
        self.assertEqual(trades[1]['action'], '平空')
        self.assertAlmostEqual(trades[1]['price'], 94.8, places=2)

    def test_opposite_cross_reverses_when_trailing_not_activated(self):
        # 浮盈未超 5%，沿用原 20/55 反向交叉平仓反手
        rows = [
            (102.0, 102.5, 101.5, 102.0),
            (101.5, 102.0, 101.0, 101.5),
            (101.0, 101.5, 100.5, 101.0),
            (100.5, 101.0, 100.0, 100.5),
            (100.0, 100.5, 99.5, 100.0),
            (99.5, 100.0, 99.0, 99.5),
            (99.5, 100.0, 99.0, 99.5),
            # 金叉
            (100.0, 102.5, 99.8, 102.0),
            # 开多 102.0，之后温和下跌不触 5% 激活，触发死叉反手
            (102.0, 102.2, 100.8, 101.0),
            (101.0, 101.2, 99.5, 99.8),
            (99.8, 100.0, 98.0, 98.5),
            (98.5, 98.8, 97.5, 98.0),
            (98.0, 98.5, 97.5, 98.0),
        ]
        res = run_strategy(make_frame(rows))
        self.assertNotIn('error', res)
        actions = [t['action'] for t in res['trades']]
        self.assertIn('买多', actions)
        self.assertIn('反手做空', actions)
        self.assertFalse(any('大阳线移动止盈成交' in log for log in res['logs']))

    def test_breakeven_floor_and_end_of_backtest_cleanup(self):
        # 构造首根大阳线低点低于开仓价，随后涨超 5% 激活，检验保本底线生效与期末撤单无幽灵仓
        rows = [
            (102.0, 102.5, 101.5, 102.0),
            (101.5, 102.0, 101.0, 101.5),
            (101.0, 101.5, 100.5, 101.0),
            (100.5, 101.0, 100.0, 100.5),
            (100.0, 100.5, 99.5, 100.0),
            (99.5, 100.0, 99.0, 99.5),
            (99.5, 100.0, 99.0, 99.5),
            # 金叉
            (100.0, 103.5, 99.8, 103.0),
            # 开多 103.0，盘中先下探 101.0 后拉起收大阳 105.0（+1.94%），大阳线低点 101.0 < 成本 103.0
            (103.0, 105.2, 101.0, 105.0),
            # 小阳线冲高到 109.0（+5.83% >= 5%）激活移动止盈
            (105.0, 109.0, 104.8, 106.0),
            # 次根回踩到 102.5：若 breakeven_floor=True 则在 103.0 保本平多；若 False 则不触发（低点 > 101.0）
            (106.0, 106.5, 102.5, 105.5),
            # 最后一根 K 线大幅剧烈波动穿过 101.0，验证期末强平前已撤掉残余移动止盈单，不会反向开空
            (105.5, 106.0, 99.0, 100.0),
        ]
        res_floor = run_strategy(make_frame(rows), breakeven_floor=True)
        self.assertEqual(len(res_floor['trades']), 2)
        self.assertEqual(res_floor['trades'][1]['action'], '平多')
        self.assertAlmostEqual(res_floor['trades'][1]['price'], 103.0, places=2)

        res_no_floor = run_strategy(make_frame(rows), breakeven_floor=False)
        # 末根开盘 105.5 强平，不会在同根 101.0 再次触发移动止盈反向卖空
        self.assertEqual(len(res_no_floor['trades']), 2)
        self.assertEqual(res_no_floor['trades'][1]['action'], '平多')
        self.assertAlmostEqual(res_no_floor['trades'][1]['price'], 105.5, places=2)
        self.assertEqual(res_no_floor['trades'][-1]['position'], 0.0)
        self.assertEqual(res_no_floor['metrics'].get('open_trades', 0), 0)

    def test_strategy_code_endpoint_exposes_new_module(self):
        payload = server_main.get_strategy_code('strategy_big_candle_trail.py')
        self.assertEqual(payload['module'], 'strategy_big_candle_trail.py')
        self.assertIn('class MA20MA55BigCandleTrailStrategy', payload['code'])
        self.assertTrue(any(m['key'] == 'strategy_big_candle_trail.py' for m in payload['modules']))


if __name__ == '__main__':
    unittest.main()
