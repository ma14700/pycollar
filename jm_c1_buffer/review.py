from pathlib import Path
import json
import pandas as pd
from server.core.engine import BacktestEngine
from server.core.market_cache import MarketCache
from server.core.synthetic_hour import synthesize_hour
OUT = Path('jm_c1_buffer')
THRESHOLDS = [1.2,1.2]
NAMES = ['C1原版','C1缓冲0.3ATR']
ACTIVATION = [3.,3.]
INCLUDE_GAP = True

def run(modes=None):
    OUT.mkdir(exist_ok=True)
    for m in ['2405','2409','2501','2505','2509','2601','2605','2609','2701','2705']:
        sym = 'JM'+m
        raw = MarketCache().latest_minutes('tqsdk', sym, '2022-01-01')
        bars = synthesize_hour(raw, sym, now=pd.Timestamp('2026-12-25 23:00'))
        for mode in (range(len(NAMES)) if modes is None else modes):
            for v in ['C']:
                global method
                method = mode
                e = BacktestEngine()
                e._fetch_market = lambda **kw: bars.loc[kw['start_date']:]
                r = e.run('JM0','60',dict(include_gap=INCLUDE_GAP,big_candle_pct=THRESHOLDS[mode],
                          trail_activate_pct=ACTIVATION[mode] if ACTIVATION else 5.0,
                          print_log=False,fixed_size=1,
                          commission_rate=.0001,slippage_rate=0),initial_cash=100000,
                          strategy_name='MA20MA55StageGuard'+('C' if v=='C' else '')+'Strategy',
                          data_provider='tqsdk',contract_month=m,synthesize_60=True,
                          contract_end_date='2026-12-25' if m=='2705' else None)
                assert 'error' not in r,r.get('error')
                if ACTIVATION:
                    params = r['strategy_info']['params']
                    assert params['trail_activate_pct'] == ACTIVATION[mode]
                    assert params['big_candle_pct'] == THRESHOLDS[mode] and params['include_gap'] == INCLUDE_GAP
                if mode==0:
                    prior = Path('jm_unfilled_gap')/f'C0{m}.json'
                    assert r['trades']==json.loads(prior.read_text(encoding='utf8'))['trades'],m
                (OUT/f'{v}{mode}{m}.json').write_text(json.dumps({k:r[k] for k in ['trades','equity_curve']},
                     default=str,ensure_ascii=False), encoding='utf8')
        print(m,flush=True)

def report():
    import numpy as np
    rows, summary = [], []
    for v in 'C':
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

import server.core.strategy_stage_guard as stage
original_next = stage.MA20MA55StageGuardStrategy.next
original_guard = stage.guard_update


from math import ceil
from unittest.mock import patch

def next_with_atr(self):
    global strategy
    strategy=self
    return original_next(self)

def adjusted(side,entry,level,best,big,candle,*args,**kw):
    if method:
        o,h,l,c=candle
        tick=strategy.p.price_tick
        atr=strategy.atr_values[len(strategy.data)-1]
        pad=ceil(0.3*atr/tick)*tick
        # guard_update uses the adverse extreme only for a qualified structure.
        # The favorable extreme for MFE and the broker OHLC stay unchanged.
        candle=(o,h,l-pad,c) if side==1 else (o,h+pad,l,c)
    r=original_guard(side,entry,level,best,big,candle,*args,**kw)
    assert r[2]>=level
    if r[0]>=entry*.02:
        assert r[2]>=side*entry
    return r

if __name__=='__main__':
    with patch.object(stage.MA20MA55StageGuardStrategy,'next',next_with_atr), patch.object(stage,'guard_update',adjusted):
        run()
    report()
