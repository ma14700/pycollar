"""python -m scripts.jm_c1_2526"""
from pathlib import Path
from itertools import groupby
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import pandas as pd
from server.core.engine import BacktestEngine
from server.core.market_cache import MarketCache
from server.core.synthetic_hour import synthesize_hour

def run(m):
    sym='JM'+m
    raw=MarketCache().latest_minutes('tqsdk',sym,'2024-01-01')
    bars=synthesize_hour(raw,sym,now=pd.Timestamp('2026-12-31 15:00'))
    if m=='2705': assert bars.bar_end.iloc[-1]==pd.Timestamp('2026-12-31 15:00')
    e=BacktestEngine()
    e._fetch_market=lambda **kw:bars.loc[kw['start_date']:]
    r=e.run('JM0','60',dict(print_log=False,fixed_size=1,commission_rate=.0001,slippage_rate=0),initial_cash=100000,
            strategy_name='MA20MA55StageGuardC1Strategy',data_provider='tqsdk',contract_month=m,synthesize_60=True,
            contract_end_date='2026-12-31' if m=='2705' else None)
    assert 'error' not in r,r.get('error')
    p=r['strategy_info']['params']
    assert p['include_gap'] and p['reenter_after_stop'] and (p['sl_atr'],p['trail_activate_pct'],p['big_candle_pct'])==(1,3,1.2)
    first=None
    rows=[]
    for t in r['trades']:
        if first:
            fee=sum(x['commission']/abs(x['size']) for x in (first,t))
            pts=(t['price']-first['price'])*first['position']
            rows.append([sym,first['date'],first['price'],'多' if first['position']>0 else '空',t['date'],t['price'],pts,fee,pts*60-fee])
        first=t if t['position'] else None
    eq=pd.DataFrame(r['equity_curve'])[['date','value']]
    eq['delta']=eq.value.diff().fillna(eq.value.iloc[0]-100000)
    assert first is None and abs(sum(x[-1] for x in rows)-eq.delta.sum())<.02
    return rows,eq

if __name__=='__main__':
    out=Path('reports/jm_c1_2526')
    out.mkdir(exist_ok=True,parents=True)
    with ProcessPoolExecutor(4) as pool:
        rows,curves=zip(*pool.map(run,'2505 2509 2601 2605 2609 2701 2705'.split()))
    df=pd.DataFrame(sum(rows,[]),columns='合约 开仓 开价 方向 平仓 平价 点数 手续费 净利'.split())
    print('跨年',df[df.开仓.str[:4]!=df.平仓.str[:4]].to_string(index=False))
    df=df[df.开仓>='2025']
    eq=pd.concat(curves,ignore_index=True)
    assert eq.date.is_monotonic_increasing
    print('calendar year',eq.groupby(eq.date.str[:4]).delta.sum())
    print(df.groupby([df.开仓.str[:4],'方向']).净利.agg(['size','sum']))
    print(df[df.开仓.str.startswith('2026')].nlargest(3,'净利'))
    stats=[]
    for y in ['2025','2026','合计']:
        g=df if y=='合计' else df[df.开仓.str.startswith(y)]
        x=g.净利
        end=df[df.开仓>g.开仓.max()].开仓.min() if y=='2025' else '2027'
        z=eq[(eq.date>=g.开仓.min())&(eq.date<end)]
        v=np.r_[0,z.delta.cumsum()]
        assert abs(v[-1]-x.sum())<.02,(v[-1],x.sum())
        dd=np.maximum.accumulate(v)-v
        j=dd.argmax()
        i=v[:j+1].argmax()
        stats.append([y,len(g),(x>0).sum(),(x==0).sum(),(x<0).sum(),(x>0).mean()*100,g.点数.sum(),g.手续费.sum(),x.sum(),-x[x>0].sum()/x[x<0].sum(),dd[j],dd[j]/60,max(len(list(b)) for a,b in groupby(x<0) if a),x.min(),x.max(),z.date.iloc[max(0,i-1)],z.date.iloc[j-1],x.sum()-x.nlargest(3).sum()])
    s=pd.DataFrame(stats,columns='年份 笔数 胜 平 负 胜率 毛点数 手续费 净利 PF 小时回撤 回撤折点 最长连亏 最差 最佳 回撤起点 回撤谷底 去掉前三笔'.split())
    print(s.round(2).to_string(index=False))
    print(df.nlargest(3,'净利').to_string(index=False),df.tail(3).to_string(index=False))
    monthly=df.groupby(df.开仓.str[:7]).agg(笔数=('净利','size'),胜率=('净利',lambda x:100*(x>0).mean()),点数=('点数','sum'),净利=('净利','sum')).reindex(pd.period_range('2025-01','2026-12',freq='M').astype(str),fill_value=0).rename_axis('开仓月').reset_index()
    for name,d in [('summary',s),('trades',df),('monthly',monthly)]:
        d.round(4).to_csv(out/(name+'.csv'),index=False,encoding='utf-8-sig')
