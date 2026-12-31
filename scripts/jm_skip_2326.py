"""python -m scripts.jm_skip_2326. Replay independent fixed-lot C1 trades chronologically."""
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
            fills.append((order.info.get('guard_reason') or order.info.get('execution_kind'),bool(self.retried),order.executed.price))
        return notify(self,order)
    with patch.object(C1,'notify_order',record):
        rows,eq=run(m,raw,bars)
    paths=[]
    j=0
    for row in rows:
        typ,retry,px=fills[j]
        assert typ in ['entry','reversal'] and px==row[2],(typ,row)
        j+=1
        reason,_,exit_px=fills[j]
        assert exit_px==row[5]
        if reason!='reversal':j+=1
        side=1 if row[3]=='多' else -1
        path=side*60*(bars.Close.loc[row[1]:row[4]].values-row[2])-row[2]*.006
        path[-1]=row[8]
        paths.append((row+[reason,retry],path))
    assert j==len(fills)
    return paths

if __name__=='__main__':
    out=Path('reports/jm_skip_2326')
    out.mkdir(exist_ok=True,parents=True)
    with ProcessPoolExecutor(4) as pool:
        pairs=[p for batch in pool.map(load,'2305 2309 2401 2405 2409 2501 2505 2509 2601 2605 2609 2701 2705'.split()) for p in batch if p[0][1]>='2023']
    df=pd.DataFrame([r for r,v in pairs],columns='合约 开仓 开价 方向 平仓 平价 点数 手续费 净利 离场 重入'.split())
    assert df.开仓.is_monotonic_increasing
    stats=[]
    for mode in ['原C1','初始止损','初始或MACD止损','净亏损']:
        pending=False
        omitted=False
        decisions=[]
        for r in df.itertuples():
            if r.重入 and omitted:
                decisions.append('无原单可重入')
                continue
            omitted=pending
            if pending:
                decisions.append('跳过')
                pending=False
                continue
            decisions.append('开仓')
            pending=(mode=='初始止损' and r.离场=='初始止损' or
                     mode=='初始或MACD止损' and (r.离场=='初始止损' or r.离场=='MACD保护' and r.点数<0) or
                     mode=='净亏损' and r.净利<0)
        df[mode]=decisions
        for y in ['2023','2024','2025','2026','合计']:
            g=df if y=='合计' else df[df.开仓.str.startswith(y)]
            a=g[g[mode]=='开仓']
            x=a.净利
            v=np.r_[0,np.concatenate([pairs[i][1]+prev for i,prev in x.cumsum().shift(fill_value=0).items()])]
            assert abs(v[-1]-x.sum())<.01
            dd=max(np.maximum.accumulate(v)-v)
            stats.append([mode,y,len(x),sum(g[mode]=='跳过'),sum(x>0),100*(x>0).mean(),a.点数.sum(),x.sum(),dd,dd/60,-x[x>0].sum()/x[x<0].sum()])
    s=pd.DataFrame(stats,columns='方案 年份 笔数 跳过 胜 胜率 毛点数 净利 回撤 回撤点 PF'.split())
    print(s.round(3).to_string(index=False))
    print(df.离场.value_counts())
    print(df[df.初始止损!='开仓'].nlargest(4,'净利').to_string(index=False))
    ref=pd.read_csv('reports/jm_c1_cap_2326/summary.csv').iloc[:5]
    for c in ['笔数','净利','回撤']:
        assert np.allclose(s[c].iloc[:5],ref[c],atol=.01),(c,ref[c])
    for name,t in [('summary',s),('trades',df)]:
        t.round(4).to_csv(out/(name+'.csv'),index=False,encoding='utf-8-sig')
