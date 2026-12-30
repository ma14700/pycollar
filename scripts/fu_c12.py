"""python -m scripts.fu_c12"""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby
import numpy as np
import pandas as pd
from server.core.engine import BacktestEngine
from server.core import strategy_stage_guard as stage
from unittest.mock import patch
from server.core.market_cache import MarketCache
from server.core.synthetic_hour import synthesize_hour

out=Path('reports/fu_c12')
out.mkdir(parents=True,exist_ok=True)
def run(m):
    sym='FU'+m
    raw=MarketCache().latest_minutes('tqsdk',sym,'2022-01-01')
    bars=synthesize_hour(raw,sym,now=pd.Timestamp('2026-12-24'))
    trades=[];curves=[]
    for v in ['C1','C2']:
        e=BacktestEngine()
        e._fetch_market=lambda **kw:bars.loc[kw['start_date']:]
        calls=[]
        original=stage.guard_update
        def check(*args,**kw):
            result=original(*args,**kw)
            assert args[11]==params_expected
            calls.append((args[1],result[2],result[3],args[0]*(args[5][3]/kw['previous_close']-1)))
            return result
        params_expected=1.2 if v=='C1' else 1.4
        with patch.object(stage,'guard_update',check):
            r=e.run('FU0','60',dict(print_log=False,fixed_size=1,commission_rate=.0001,slippage_rate=0),initial_cash=100000,strategy_name='MA20MA55StageGuard'+v+'Strategy',data_provider='tqsdk',contract_month=m,synthesize_60=True)
        assert 'error' not in r,r.get('error')
        params=r['strategy_info']['params']
        assert params['big_candle_pct']==(1.2 if v=='C1' else 1.4)
        if v=='C1': prev=calls
        else:
            print(sym,len(calls),sum(.012<=x[3]<.014 for x in calls),sum(x[1]!=y[1] for x,y in zip(prev,calls)),len(prev))
        first=None;total=0
        for t in r['trades']:
            if first:
                pts=(t['price']-first['price'])*first['position']
                net=pts*10-sum(x['commission']/abs(x['size']) for x in (first,t))
                total+=net
                trades.append([sym,v,first['date'],first['price'],'多' if first['position']>0 else '空',t['date'],t['price'],pts,net])
            first=t if t['position'] else None
        eq=pd.DataFrame(r['equity_curve'])
        assert first is None and abs(total-eq.value.iloc[-1]+100000)<.02
        eq['版本']=v
        eq['变动']=eq.value.diff().fillna(eq.value.iloc[0]-100000)
        curves.append(eq[['date','变动','版本']])
    return trades,pd.concat(curves)
if __name__=='__main__':
    with ProcessPoolExecutor(4) as pool:
        rows,curves=zip(*pool.map(run,'2405 2409 2501 2505 2509 2601 2605 2609 2701'.split()))
    df=pd.DataFrame(sum(rows,[]),columns='合约 版本 开仓 开价 方向 平仓 平价 点数 净利'.split())
    df=df[df.开仓>='2024']
    eq=pd.concat(curves)
    stats=[]
    for v,g in df.groupby('版本'):
        x=g.净利
        curve=np.r_[0,eq.loc[(eq.版本==v)&(eq.date>=g.开仓.min()),'变动'].cumsum()]
        assert abs(curve[-1]-x.sum())<.02
        dd=max(np.maximum.accumulate(curve)-curve)
        stats.append([v,len(x),(x>0).sum(),(x>0).mean()*100,g.点数.sum(),x.sum(),dd,dd/10,-x[x>0].sum()/x[x<0].sum(),max(len(list(b)) for a,b in groupby(x<0) if a),*(x[g.开仓.str.startswith(str(y))].sum() for y in range(2024,2027))])
    s=pd.DataFrame(stats,columns='版本 笔数 盈利笔数 胜率 点数 净利 小时回撤 回撤折点 PF 最长连亏 2024 2025 2026'.split())
    pair=df[df.版本=='C1'].merge(df[df.版本=='C2'],on=['合约','开仓','方向','开价'],how='outer',suffixes=['C1','C2'])
    pair['变化']=pair.净利C2.fillna(0)-pair.净利C1.fillna(0)
    changes=pair[(pair.变化.abs()>.001)|(pair.平仓C1!=pair.平仓C2)]
    print(s.round(3).to_string(index=False))
    print(changes.drop(columns=['版本C1','版本C2']).round(2).to_string(index=False))
    for f,d in [('summary',s),('trades',df),('changes',changes)]:
        d.round(4).to_csv(out/(f+'.csv'),index=False,encoding='utf-8-sig')
