"""python -m scripts.jm_cooldowns_2326. Replay independent fixed-lot C1 trades chronologically."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from scripts.jm_c1_cap_2326 import C1,MarketCache,synthesize_hour,run

def load(m):
    raw=MarketCache().latest_minutes('tqsdk','JM'+m,'2022-01-01')
    bars=synthesize_hour(raw,'JM'+m,now=pd.Timestamp('2026-12-31 15:00'))
    fills=[]
    notify=C1.notify_order
    def record(self,order):
        if order.status==order.Completed:
            fills.append((order.info.get('guard_reason') or order.info.get('execution_kind'),bool(self.retried),order.executed.price,order.info.get('signal_time')))
        return notify(self,order)
    with patch.object(C1,'notify_order',record):
        rows,eq=run(m,raw,bars)
    paths=[]
    j=0
    for row in rows:
        typ,retry,px,signal=fills[j]
        assert typ in ['entry','reversal'] and px==row[2],(typ,row)
        j+=1
        reason,_,exit_px,_=fills[j]
        assert exit_px==row[5]
        if reason!='reversal':j+=1
        side=1 if row[3]=='多' else -1
        path=side*60*(bars.Close.loc[row[1]:row[4]].values-row[2])-row[2]*.006
        path[-1]=row[8]
        paths.append((row+[reason,retry,signal],path))
    assert j==len(fills)
    from server.core.contract_backtest import contract_scope
    scope=contract_scope('JM'+m,m,strategy_name=C1.__name__)
    return paths,bars.loc[scope['start_date']:scope['end_date']].index

def weights(df,clock,mode):
    streak=0
    half=False
    last=None
    omitted=False
    for r in df.itertuples():
        if r.重入 and omitted:
            yield 0,'无原单可重入',None
            continue
        age=None if last is None else clock.get_loc(pd.Timestamp(r.信号))-last
        assert age is None or age>=0
        skip=(mode in ['连损2','连损3'] and streak>=int(mode[-1])) or (
            mode=='10根' and age is not None and age<=10)
        omitted=skip
        if skip:
            yield 0,'跳过',age
            streak, last=0,None
            continue
        w=0.5 if mode=='半仓' and half else 1
        yield w,'半仓' if w==0.5 else '正常',age
        if r.离场=='初始止损':
            streak+=1
            last=clock.get_loc(pd.Timestamp(r.平仓))
            half=True
        else:
            streak,last=0,None
            if r.净利>0:half=False

if __name__=='__main__':
    out=Path('reports/jm_cooldowns_2326')
    out.mkdir(exist_ok=True,parents=True)
    with ProcessPoolExecutor(4) as pool:
        batches=list(pool.map(load,'2305 2309 2401 2405 2409 2501 2505 2509 2601 2605 2609 2701 2705'.split()))
    clock=pd.DatetimeIndex([t for _,idx in batches for t in idx])
    assert clock.is_unique and clock.is_monotonic_increasing
    pairs=[p for batch,_ in batches for p in batch if p[0][1]>='2023']
    df=pd.DataFrame([r for r,v in pairs],columns='合约 开仓 开价 方向 平仓 平价 点数 手续费 净利 离场 重入 信号'.split())
    assert df.开仓.is_monotonic_increasing
    stats=[]
    modes=['原C1','连损2','连损3','半仓','10根']
    for mode in modes:
        w,action,age=zip(*weights(df,clock,mode))
        df[mode]=action
        df[mode+'盈亏']=df.净利*np.array(w)
        if mode=='10根':df['止损至确认根数']=age
        for y in ['2023','2024','2025','2026','合计']:
            g=df if y=='合计' else df[df.开仓.str.startswith(y)]
            a=g[g[mode].isin(['正常','半仓'])]
            x=a[mode+'盈亏']
            v=np.r_[0,np.concatenate([pairs[i][1]*w[i]+prev for i,prev in x.cumsum().shift(fill_value=0).items()])]
            assert abs(v[-1]-x.sum())<.01
            dd=max(np.maximum.accumulate(v)-v)
            stats.append([mode,y,len(x),len(g)-len(a),sum(a[mode]=='半仓'),sum(x>0),100*(x>0).mean(),sum(a.点数*np.array(w)[a.index]),x.sum(),dd,dd/60,-x[x>0].sum()/x[x<0].sum(),x.sum()/dd])
    s=pd.DataFrame(stats,columns='方案 年份 笔数 未开 半仓 胜 胜率 毛点数 净利 回撤 回撤点 PF 收益回撤比'.split())
    print(s.round(3).to_string(index=False))
    print(df.nlargest(8,'净利')[['开仓','净利',*modes]].to_string(index=False))
    print(df[df['10根']!='正常'][['开仓','净利','止损至确认根数']].to_string(index=False))
    ref=pd.read_csv('reports/jm_skip_2326/summary.csv').iloc[:5]
    for c in ['笔数','净利','回撤']:
        assert np.allclose(s[c].iloc[:5],ref[c],atol=.01)
    for name,t in [('summary',s),('trades',df)]:
        t.round(4).to_csv(out/(name+'.csv'),index=False,encoding='utf-8-sig')
