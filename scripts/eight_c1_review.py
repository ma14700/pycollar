"""Run from repository root with python -m scripts.eight_c1_review."""
from pathlib import Path
import json
from itertools import groupby
import numpy as np
import pandas as pd
from server.core.engine import BacktestEngine
from server.core.market_cache import MarketCache
from server.core.synthetic_hour import synthesize_hour

OUT = Path('eight_c1_review')
MONTHS = ['2305','2309','2401','2405','2409','2501','2505','2509','2601','2605','2609','2701','2705']
CASES = {'C1':(1,1.2)}
def process(product):
    months = MONTHS if product!='AG' else [f'{y}{m:02}' for y in range(23,27) for m in range(2,13,2)]+['2702']
    if product=='SH': months=MONTHS[3:]
    mult = dict(SH=30,P=10,M=10,JM=60,AG=15,FU=10,MA=10,A=10)[product]
    OUT.mkdir(exist_ok=True)
    for m in months:
        sym = product+m
        prior=Path('five_c_review')/f'{product}_C1_{m}.json'
        if prior.exists():
            p=json.loads(prior.read_text('utf8'))['strategy_info']['params']
            assert [p[k] for k in ('guard_pct','trail_activate_pct','big_candle_pct','sl_atr','fixed_size','include_gap','reenter_after_stop','commission_rate','slippage_rate')]==[2,3,1.2,1,1,True,True,.0001,0]
            (OUT/prior.name).write_bytes(prior.read_bytes())
            continue
        if (OUT/f'{product}_C1_{m}.json').exists(): continue
        if product=='JM':
            raw = MarketCache().latest_minutes('tqsdk',sym,'2022-01-01')
        else:
            raw = pd.read_csv((Path('five_c_review') if product=='MA' else Path('multi90_data'))/(sym+'5.csv'),index_col=0,parse_dates=True)
        raw=raw.loc[:'2026-12-25 22:59']
        bars = synthesize_hour(raw,sym,now=pd.Timestamp('2026-12-25 23:00'))
        for v in CASES:
            e = BacktestEngine()
            e._fetch_market = lambda **kw: bars.loc[kw['start_date']:]
            params = dict(include_gap=True,print_log=False,fixed_size=1,commission_rate=.0001,slippage_rate=0)
            sl,big=CASES[v]
            params.update(sl_atr=sl,big_candle_pct=big)
            r = e.run(product+'0','60',params,initial_cash=100000,
                      strategy_name='MA20MA55StageGuardC1Strategy',
                      data_provider='tqsdk',contract_month=m,synthesize_60=True,
                      contract_end_date='2026-12-25' if m in ('2705','2702') else None)
            assert 'error' not in r,r.get('error')
            p = r['strategy_info']['params']
            assert p['include_gap'] and p['reenter_after_stop'] and p['sl_atr']==sl
            assert p['contract_multiplier']==mult and p['price_tick']==dict(JM=.5,P=2).get(product,1),p
            assert (p['guard_pct'],p['trail_activate_pct'],p['big_candle_pct'])==(2,3,big),p
            (OUT/f'{product}_{v}_{m}.json').write_text(json.dumps({k:r[k] for k in ['trades','equity_curve','strategy_info']},
                         default=str,ensure_ascii=False),encoding='utf8')
        print(product,m,flush=True)


    rows, summary = [], []
    for v in CASES:
        values = []
        for m in months:
            d = json.loads((OUT/f'{product}_{v}_{m}.json').read_text(encoding='utf8'))
            first = None
            net = 0
            for t in d['trades']:
                if first:
                    fee = sum(x['commission']/abs(x['size']) for x in (first,t))
                    pnl = (t['price']-first['price'])*first['position']*mult-fee
                    net += pnl
                    if first['date'] >= ('2024' if product=='SH' else '2023'):
                        rows.append([v,product+m,first['date'],first['price'],'多' if first['position']>0 else '空',
                                     t['date'],t['price'],round(pnl,3)])
                first = t if t['position'] else None
            curve = pd.DataFrame(d['equity_curve'])
            assert first is None and abs(net-(curve.value.iloc[-1]-100000))<.02
            curve['value'] += (values[-1].value.iloc[-1] if values else 0)-100000
            values.append(curve)
        eq = pd.concat(values,ignore_index=True)
        for start in ['2024' if product=='SH' else '2023']:
            subset = [x for x in rows if x[0]==v and x[2]>=start]
            pnl = np.array([x[-1] for x in subset])
            equity = eq.loc[eq.date < subset[0][2],'value'].iloc[-1]
            curve = np.r_[0,eq.loc[eq.date>=subset[0][2],'value']-equity]
            assert abs(curve[-1]-pnl.sum())<.02
            years = [sum(x[-1] for x in subset if x[2].startswith(str(y))) for y in range(2023,2027)]
            if product=="SH": years[0]=np.nan
            streak = max(len(list(g)) for loss,g in groupby(pnl<0) if loss)
            dd = max(np.maximum.accumulate(curve)-curve)
            summary.append([product,v,start,*years,pnl.sum(),len(pnl),100*(pnl>0).mean(),
                            -pnl[pnl>0].sum()/pnl[pnl<0].sum(),dd,100*max((np.maximum.accumulate(curve)-curve)/(100000+np.maximum.accumulate(curve))),pnl.min(),streak,int(sum(pnl < -1000)),pnl.sum()-sum(sorted(pnl)[-3:])])
    df = pd.DataFrame(rows,columns='版本 合约 开仓时间 开仓价 方向 平仓时间 平仓价 净盈亏'.split())
    s = pd.DataFrame(summary,columns='品种 版本 起始年 2023 2024 2025 2026 净利 笔数 胜率百分比 PF 小时权益最大回撤 回撤百分比 最差单笔 最长连亏 单笔亏超千元次数 剔除最大三笔盈利后'.split())
    return df,s

if __name__=='__main__':
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(5) as pool:
        results=list(pool.map(process,['JM','AG','MA','A','M','FU','SH','P']))
    df,s=[pd.concat(x,ignore_index=True) for x in zip(*results)]
    df.to_csv(OUT/'trades.csv',index=False,encoding='utf-8-sig')
    s.round(3).to_csv(OUT/'summary.csv',index=False,encoding='utf-8-sig')
    print(s.round(2).to_string(index=False))
