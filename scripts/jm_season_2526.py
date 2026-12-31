"""python -m scripts.jm_season_2526"""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import numpy as np
from scripts.jm_c1_2526 import run
from server.core.market_cache import MarketCache
from server.core.strategy_stage_guard import MA20MA55StageGuardC1Strategy as C1
from server.core.execution_delay import SignalDelayBroker as Broker

def compare(m):
    raw=MarketCache().latest_minutes('tqsdk','JM'+m,'2024-01-01')
    install=C1.install_rr_protection
    thresholds=C1._guard_thresholds
    execute=Broker._try_exec_stop
    results=[]
    def start(self,order):
        children=install(self,order)
        time=self.data.datetime.datetime(0)
        self.q1=time.month<=3 and mode!='全年C1'
        side=np.sign(self.position.size)
        price=order.executed.price
        risk=abs(price-side*self.level)
        self.tp=price+side*3*risk
        meta.append([str(time),risk,self.tp if self.q1 else None,False])
        return children
    def limits(self,i,price):
        if not self.q1:return thresholds(self,i,price)
        if mode=='固定3R':return None
        return self.p.guard_pct,float('inf'),self.p.big_candle_pct
    def stop(b,o,op,h,l,sl,cl):
        s=1 if o.issell() else -1
        tp=o.owner.tp
        if o.owner.q1 and s*((h if s>0 else l)-tp)>=0:
            t=pd.Timestamp(o.data.datetime.datetime(0))
            part=raw.loc[t:t+pd.Timedelta(minutes=59)]
            # JM trading breaks inside the 10:00 and 11:15 bars.
            if t.hour==10:part=raw.loc[t:t.replace(hour=11,minute=14)]
            if t.hour==11:part=raw.loc[t:t.replace(hour=14,minute=14)]
            assert part.High.max()==h and part.Low.min()==l
            for q in part.itertuples():
                if s*(q.Open-tp)>=0:fill=q.Open
                elif s*((q.Low if s>0 else q.High)-sl)<=0:break
                elif s*((q.High if s>0 else q.Low)-tp)>=0:fill=tp
                else:continue
                o.addinfo(guard_reason='3R')
                meta[-1][-1]=True
                b._execute(o,ago=0,price=float(fill))
                return
        return execute(b,o,op,h,l,sl,cl)
    for mode in ['全年C1','固定3R','保护3R']:
        meta=[]
        with patch.object(C1,'install_rr_protection',start),patch.object(C1,'_guard_thresholds',limits),patch.object(Broker,'_try_exec_stop',stop):
            rows,eq=run(m)
        assert [x[1] for x in rows]==[x[0] for x in meta]
        results.append(([r+[mode]+v[1:] for r,v in zip(rows,meta)],eq.assign(方案=mode)))
    return results

if __name__=='__main__':
    out=Path('reports/jm_season_2526')
    out.mkdir(exist_ok=True,parents=True)
    with ProcessPoolExecutor(4) as pool:
        rr=[x for batch in pool.map(compare,'2505 2509 2601 2605 2609 2701 2705'.split()) for x in batch]
    df=pd.DataFrame([t for rows,_ in rr for t in rows],columns='合约 开仓 开价 方向 平仓 平价 点数 手续费 净利 方案 风险点 目标 已止盈'.split())
    df=df[df.开仓>='2025']
    eq=pd.concat([e for _,e in rr])
    stats=[]
    for mode,g in df.groupby('方案',sort=False):
        for y in ['2025','2026','合计']:
            a=g if y=='合计' else g[g.开仓.str.startswith(y)]
            z=eq[(eq.方案==mode)&(eq.date>=a.开仓.min())&(eq.date<(g[g.开仓> a.开仓.max()].开仓.min() if y=='2025' else '2027'))]
            v=np.r_[0,z.delta.cumsum()]
            x=a.净利
            assert abs(v[-1]-x.sum())<.02
            dd=max(np.maximum.accumulate(v)-v)
            q=a[a.开仓.str[5:7]<='03']
            stats.append([mode,y,len(x),sum(x>0),100*(x>0).mean(),a.点数.sum(),x.sum(),dd,dd/60,-x[x>0].sum()/x[x<0].sum(),len(q),q.净利.sum(),q.已止盈.sum()])
    st=pd.DataFrame(stats,columns='方案 年份 笔数 胜 胜率 毛点数 净利 回撤 回撤点 PF 一季度笔数 一季度净利 达标'.split())
    print(st.round(3).to_string(index=False))
    assert abs(st.净利.iloc[2]-58111.104)<.01
    d=df.pivot(index=['开仓','方向'],columns='方案',values='净利').fillna(0)
    print(d[d.max(axis=1)-d.min(axis=1)>.01].round(2))
    for name,table in [('summary',st),('trades',df),('comparison',d.reset_index())]:
        table.round(4).to_csv(out/(name+'.csv'),index=False,encoding='utf-8-sig')
