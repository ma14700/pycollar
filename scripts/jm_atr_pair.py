"""Run from repository root with python -m scripts.jm_atr_pair."""
from pathlib import Path
import json
from itertools import groupby
import numpy as np
import pandas as pd
from server.core.engine import BacktestEngine
from server.core.market_cache import MarketCache
from server.core.synthetic_hour import synthesize_hour

OUT = Path('jm_atr_pair')
MONTHS = ['2305','2309','2401','2405','2409','2501','2505','2509','2601','2605','2609','2701','2705']
CASES = {'C1':None, 'C2':None, 'ATR1.0':1., 'ATR1.1':1.1}

def run():
    OUT.mkdir(exist_ok=True)
    for m in MONTHS:
        sym = 'JM'+m
        raw = MarketCache().latest_minutes('tqsdk',sym,'2022-01-01')
        bars = synthesize_hour(raw,sym,now=pd.Timestamp('2026-12-25 23:00'))
        for v,big in CASES.items():
            e = BacktestEngine()
            e._fetch_market = lambda **kw: bars.loc[kw['start_date']:]
            params = dict(include_gap=True,print_log=False,fixed_size=1,commission_rate=.0001,slippage_rate=0)
            if big:
                params.update(sl_atr=1.,guard_atr=1.5,trail_atr=2.5,big_atr=big)
            r = e.run('JM0','60',params,initial_cash=100000,
                      strategy_name='MA20MA55StageGuard'+('CATR' if big else v)+'Strategy',
                      data_provider='tqsdk',contract_month=m,synthesize_60=True,
                      contract_end_date='2026-12-25' if m=='2705' else None)
            assert 'error' not in r,r.get('error')
            p = r['strategy_info']['params']
            assert p['include_gap'] and p['reenter_after_stop'] and p['sl_atr']==1
            if big:
                assert (p['guard_atr'],p['trail_atr'],p['big_atr'])==(1.5,2.5,big)
            (OUT/f'{v}_{m}.json').write_text(json.dumps({k:r[k] for k in ['trades','equity_curve','strategy_info']},
                         default=str,ensure_ascii=False),encoding='utf8')
        print(m,flush=True)

def report():
    rows, summary = [], []
    for v in CASES:
        values = []
        for m in MONTHS:
            d = json.loads((OUT/f'{v}_{m}.json').read_text(encoding='utf8'))
            first = None
            net = 0
            for t in d['trades']:
                if first:
                    fee = sum(x['commission']/abs(x['size']) for x in (first,t))
                    pnl = (t['price']-first['price'])*first['position']*60-fee
                    net += pnl
                    if first['date'] >= '2023':
                        rows.append([v,'JM'+m,first['date'],first['price'],'多' if first['position']>0 else '空',
                                     t['date'],t['price'],round(pnl,3)])
                first = t if t['position'] else None
            curve = pd.DataFrame(d['equity_curve'])
            assert first is None and abs(net-(curve.value.iloc[-1]-100000))<.02
            curve['value'] += (values[-1].value.iloc[-1] if values else 0)-100000
            values.append(curve)
        eq = pd.concat(values,ignore_index=True)
        for start in ['2023','2024']:
            subset = [x for x in rows if x[0]==v and x[2]>=start]
            pnl = np.array([x[-1] for x in subset])
            equity = eq.loc[eq.date < subset[0][2],'value'].iloc[-1]
            curve = np.r_[0,eq.loc[eq.date>=subset[0][2],'value']-equity]
            assert abs(curve[-1]-pnl.sum())<.02
            years = [sum(x[-1] for x in subset if x[2].startswith(str(y))) for y in range(2023,2027)]
            streak = max(len(list(g)) for loss,g in groupby(pnl<0) if loss)
            dd = max(np.maximum.accumulate(curve)-curve)
            summary.append([v,start,*years,pnl.sum(),len(pnl),100*(pnl>0).mean(),
                            -pnl[pnl>0].sum()/pnl[pnl<0].sum(),dd,pnl.min(),streak,pnl.sum()-sum(sorted(pnl)[-3:])])
    df = pd.DataFrame(rows,columns='版本 合约 开仓时间 开仓价 方向 平仓时间 平仓价 净盈亏'.split())
    df.to_csv(OUT/'trades.csv',index=False,encoding='utf-8-sig')
    j = df.pivot(index=['合约','开仓时间','开仓价','方向'],columns='版本',values='净盈亏')
    j[j['ATR1.0'].fillna(0)!=j['ATR1.1'].fillna(0)].to_csv(OUT/'changes.csv',encoding='utf-8-sig')
    s = pd.DataFrame(summary,columns='版本 起始年 2023 2024 2025 2026 净利 笔数 胜率百分比 PF 小时权益最大回撤 最差单笔 最长连亏 剔除最大三笔盈利后'.split())
    s.loc[s.起始年=='2024','2023']=np.nan
    s.round(3).to_csv(OUT/'summary.csv',index=False,encoding='utf-8-sig')
    print(s.round(2).to_string(index=False))

if __name__=='__main__':
    run()
    report()
