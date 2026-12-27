"""Standalone JM comparison. Run from project root with python -m scripts.jm_qk_review."""
from pathlib import Path
from unittest.mock import patch
from contextlib import nullcontext
import json
import pandas as pd
from server.core.engine import BacktestEngine
from server.core.market_cache import MarketCache
from server.core.synthetic_hour import synthesize_hour
from server.core import strategy_stage_guard as stage

OUT = Path('jm_qk_review')
NAMES = ['1.5%实体', '1.5%含跳空', 'QK-A实体', 'QK-D含跳空同向', 'QK-D用实体样本',
         'QK-A上限1.5%', 'QK-D上限1.5%', '1%实体', '1%含跳空']
original = stage.MA20MA55StageGuardStrategy.next

def compare(mode, bars):
    if mode in (0,1,7,8):
        return nullcontext()
    body = bars.Close - bars.Open
    change = bars.Close.diff()
    sample = change if mode in (3,6) else body
    limit = sample.abs().shift(1).rolling(50).apply(lambda a: sum(sorted(a)[-10:])/10, raw=True)
    measure = body if mode in (2,5) else change
    large = measure.abs() > limit
    if mode in (5,6):
        reference = bars.Open if mode == 5 else bars.Close.shift()
        # Preserve strict QK comparison and the inclusive fixed-percent trigger.
        large |= limit.notna() & (measure.abs()*1000 >= reference*15)
    eligible = large & (measure * body > 0)
    def step(self):
        t = self.data.p.dataname.index[len(self.data)-1]
        # Only override the big-bar test. The original guard still checks direction
        # against the candle body. Zero bodies are excluded by eligible.
        self.p.big_candle_pct = 0 if eligible.at[t] else float('inf')
        return original(self)
    return patch.object(stage.MA20MA55StageGuardStrategy,'next',step)

def run(modes=None):
    OUT.mkdir(exist_ok=True)
    for m in ['2405','2409','2501','2505','2509','2601','2605','2609','2701','2705']:
        sym = 'JM'+m
        raw = MarketCache().latest_minutes('tqsdk', sym, '2022-01-01')
        bars = synthesize_hour(raw, sym, now=pd.Timestamp('2026-12-25 23:00'))
        for mode in (range(len(NAMES)) if modes is None else modes):
            with compare(mode,bars):
                for v in ['A','C']:
                    e = BacktestEngine()
                    e._fetch_market = lambda **kw: bars.loc[kw['start_date']:]
                    r = e.run('JM0','60',dict(include_gap=mode in (1,8),big_candle_pct=1.0 if mode in (7,8) else 1.5,
                              print_log=False,fixed_size=1,
                              commission_rate=.0001,slippage_rate=0),initial_cash=100000,
                              strategy_name='MA20MA55StageGuard'+('C' if v=='C' else '')+'Strategy',
                              data_provider='tqsdk',contract_month=m,synthesize_60=True,
                              contract_end_date='2026-12-25' if m=='2705' else None)
                    assert 'error' not in r,r.get('error')
                    (OUT/f'{v}{mode}{m}.json').write_text(json.dumps({k:r[k] for k in ['trades','equity_curve']},
                         default=str,ensure_ascii=False), encoding='utf8')
        print(m,flush=True)

def report():
    import numpy as np
    rows, summary = [], []
    for v in 'AC':
        for mode, label in enumerate(NAMES):
            equity = [0.]
            profits = []
            paths = sorted(OUT.glob(f'{v}{mode}????.json'))
            assert len(paths) == 10
            for path in paths:
                d = json.loads(path.read_text(encoding='utf8'))
                curve = pd.DataFrame(d['equity_curve'])
                first = None
                for t in d['trades']:
                    if first and first['date'] >= '2024':
                        fee = sum(x['commission']/abs(x['size']) for x in (first,t))
                        pnl = (t['price']-first['price'])*first['position']*60-fee
                        profits.append((first['date'][:4],pnl))
                        rows.append([v,label,'JM'+path.stem[2:],first['date'],first['price'],
                            '多' if first['position']>0 else '空',t['date'],t['price'],round(pnl,3)])
                    first = t if t['position'] else None
                assert first is None
                if path.stem.endswith('2405'):
                    # Start flat after the single Dec 2023 carry-in trade closes Jan 2.
                    curve = curve[curve.date >= '2024-01-03']
                equity.extend((curve.value - curve.value.iloc[0]+equity[-1]).tolist())
            pnl = np.array([x for y,x in profits])
            assert abs(pnl.sum()-equity[-1]) < .02
            years = [sum(x for y,x in profits if y==year) for year in ['2024','2025','2026']]
            dd = max(np.maximum.accumulate(equity)-equity)
            summary.append([v,label,*years,pnl.sum(),len(pnl),sum(pnl>0),dd])
            print(v,mode,*[round(float(x),2) for x in summary[-1][2:]])
    df = pd.DataFrame(rows,columns='策略 方案 合约 开仓时间 开仓价 方向 平仓时间 平仓价 净盈亏'.split())
    df.to_csv(OUT/'trades.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(summary,columns='策略 方案 2024 2025 2026 合计 笔数 盈利笔数 小时收盘权益最大回撤'.split()).round(3).to_csv(OUT/'summary.csv',index=False,encoding='utf-8-sig')
    j = df.pivot(index=['策略','合约','开仓时间','方向','开仓价'],columns='方案',values='净盈亏')[NAMES]
    j[j.fillna(0).nunique(axis=1)>1].to_csv(OUT/'changes.csv',encoding='utf-8-sig')
    changed = pd.Series(False,index=j.index)
    for mode in [2,3]:
        delta = j[NAMES[mode+3]].fillna(0)-j[NAMES[mode]].fillna(0)
        j['加上限变化'+('A' if mode==2 else 'D')] = delta.round(3)
        changed |= delta.abs() > .001
    j[changed].to_csv(OUT/'cap_changes.csv',encoding='utf-8-sig')
    fixed = j[[NAMES[i] for i in (0,7,1,8)]].copy()
    for i,kind in enumerate(('实体','含跳空')):
        fixed[kind+'净利变化'] = (fixed[NAMES[i+7]].fillna(0)-fixed[NAMES[i]].fillna(0)).round(3)
    fixed[fixed.iloc[:,-2:].ne(0).any(axis=1)].to_csv(OUT/'fixed_changes.csv',encoding='utf-8-sig')

if __name__ == '__main__':
    run()
    report()
