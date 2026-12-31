"""Run with python -m scripts.entry_frequency_2026 using cached TQ minutes."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import pandas as pd
import numpy as np
from server.core.engine import BacktestEngine
from server.core.market_cache import MarketCache
from server.core.synthetic_hour import synthesize_hour
from server.core.contract_backtest import contract_scope

end='2026-12-30'
products=['FU','JM','A','SH']

def cross(c,n):
    gap=c.rolling(20).mean()-c.rolling(n).mean()
    prior=gap.where(gap!=0).ffill().shift()
    return ((gap>0)&(prior<0)).astype(int)-((gap<0)&(prior>0)).astype(int)

def run(sym):
    m=sym[-4:]
    raw=MarketCache().latest_minutes('tqsdk',sym,'2025-01-01')
    bars=synthesize_hour(raw,sym,now=pd.Timestamp(end+' 15:00'))
    cut=end if m=='2705' else None
    scope=contract_scope(sym,m,strategy_name='MA20MA55StageGuardC1Strategy',end_date=cut)
    s=cross(bars.Close,55).loc[scope['start_date']:scope['end_date']]
    re=cross(bars.Close,144)
    print(sym,bars.index[0],s.index[0],s.index[-1],len(s),'pending',s.iloc[-1],flush=True)
    assert bars.index.get_loc(s.index[0])>=144
    keys={(s.index[i+1],int(s.iloc[i])) for i in np.flatnonzero(s.values[:-1])}
    sets=[keys]
    for v in ['C1','C2']:
        e=BacktestEngine()
        e._fetch_market=lambda **kw:bars.loc[kw['start_date']:]
        r=e.run(sym[:-4]+'0','60',dict(print_log=False,fixed_size=1,commission_rate=.0001,slippage_rate=0),initial_cash=100000,strategy_name='MA20MA55StageGuard'+v+'Strategy',data_provider='tqsdk',contract_month=m,synthesize_60=True,contract_end_date=cut)
        assert 'error' not in r,r.get('error')
        fills=[(pd.Timestamp(t['date']),int(t['position'])) for t in r['trades'] if t['position']]
        assert len(set(fills))==len(fills)
        sets.append(set(fills))
    rows=[]
    for t,d in sorted(set.union(*sets)):
        prev=bars.index[bars.index.get_loc(t)-1]
        flags=[int((t,d) in k) for k in sets]
        if (not flags[0] and re.loc[prev]!=d) or (flags[0] and not all(flags)):
            print('CHECK',sym,t,d,flags,prev,re.loc[prev])
        rows.append([sym[:-4],sym,prev,t,'多' if d>0 else '空',*flags])
    return rows,set(s.index[s.index.hour<20].normalize())

if __name__=='__main__':
    out=Path('reports/entry_frequency_2026')
    out.mkdir(exist_ok=True,parents=True)
    with ProcessPoolExecutor(4) as pool:
        results=list(pool.map(run,[p+m for p in products for m in ['2605','2609','2701','2705']]))
    days=pd.DatetimeIndex(sorted(set.union(*(d for _,d in results))))
    for i,p in enumerate(products):
        print(p,'missing',days.difference(sorted(set.union(*(d for _,d in results[4*i:4*i+4])))))
    cols=['交叉','C1','C2']
    df=pd.DataFrame(sum([r for r,d in results],[]),columns=['品种','合约','信号K起始','开仓','方向',*cols]).sort_values('开仓')
    df['交易日']=[days[days.searchsorted(t.normalize(),side='right' if t.hour>=20 else 'left')] for t in df.开仓]
    df=df[df.交易日.dt.year==2026]
    daily=df.groupby('交易日')[cols].sum().reindex(days[days.year==2026],fill_value=0)
    daily.index.name='交易日'
    monthly=daily.groupby(daily.index.strftime('%Y-%m')).sum()
    monthly.index.name='月份'
    print(df.groupby(['品种','方向'])[cols].sum(),daily.describe(),monthly)
    for c in cols:
        g=df[df[c]==1]
        print(c,len(g),g.开仓.nunique(),daily[c].value_counts().to_dict(),daily[c].idxmax(),g.开仓.dt.hour.ge(20).sum())
    for name,frame in [('entries',df),('daily',daily.reset_index()),('monthly',monthly.reset_index())]:
        frame.to_csv(out/(name+'.csv'),index=False,encoding='utf-8-sig')
