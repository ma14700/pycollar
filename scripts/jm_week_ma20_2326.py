"""Run python -m scripts.jm_week_ma20_2326. Only next session timestamps are used for scheduling."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from scripts.jm_c1_cap_2326 import C1,MarketCache,synthesize_hour,run

from server.core.execution_delay import SignalDelayBroker as Broker
from server.core import strategy_stage_guard as stage
from math import floor,ceil

def simulate(mode):
    market=Broker._try_exec_market
    stop=Broker._try_exec_stop
    update=stage.guard_update
    def fill(b,o,op,h,l):
        nonlocal wait,partial
        if not o.info.get('review'):
            return market(b,o,op,h,l)
        t=pd.Timestamp(o.data.datetime.datetime(0))
        rec=wait
        if rec['恢复开盘'] is None:
            rec['恢复开盘']=op
            rec['距离ATR']=abs(op-rec['交叉收盘'])/rec['ATR']
            rec['方式']='直接' if rec['距离ATR']<=1 else '等待'
        if rec['方式']=='等待':
            ma=o.info['last_ma']
            tick=o.owner.p.price_tick
            level=(floor(ma/tick) if o.isbuy() else ceil(ma/tick))*tick
            part=raw.loc[t:bars.at[t,'bar_end']-pd.Timedelta(minutes=1)]
            touched=part[(part.Low<=level)&(part.High>=level)]
            if touched.empty:
                o.cancel()
                b.notify(o)
                return
            q=touched.index[0]
            tail=part.loc[q:]
            # Within the touch candle, count the adverse extreme first, and only
            # the close for favorable movement unless filled at the open.
            fav=tail.High.copy() if o.isbuy() else tail.Low.copy()
            if tail.Open.iloc[0]!=level:
                fav.iloc[0]=tail.Close.iloc[0]
            partial=(t,level,tail.High.max(),tail.Low.min(),
                     max(level,fav.max()) if o.isbuy() else min(level,fav.min()))
            rec.update(方式='回踩',触价区间起点=str(q),均线=ma)
            op=level
        delayed[str(t)]=(rec['信号'],rec['解禁'])
        rec.update(成交K=str(t),成交价=op)
        wait=None
        market(b,o,op,h,l)
        assert o.status==o.Completed and o.executed.price==op
    def check(b,o,op,h,l,sl,cl):
        if partial and pd.Timestamp(o.data.datetime.datetime(0))==partial[0]:
            op,h,l=partial[1:4]
        return stop(b,o,op,h,l,sl,cl)
    def advance(*args,**kwargs):
        if partial and current==partial[0]:
            kwargs['favorable_price']=partial[4]
        return update(*args,**kwargs)
    def queue(self,i):
        self.order=self._enter_side(wait['方向'],i)
        self.order.addinfo(review=True,last_ma=float(self.fast[0]))

    notify=C1.notify_order
    next_c1=C1.next
    install=C1.install_rr_protection
    unlock=None
    result=[]
    curves=[]
    audit=[]
    current=None
    def note(self,order):
        nonlocal unlock
        if order.status==order.Completed:
            reason=order.info.get('guard_reason')
            if reason=='初始止损' and mode!='原C1':
                t=pd.Timestamp(self.data.datetime.datetime(0))
                minutes=raw.loc[t:bars.at[t,'bar_end']-pd.Timedelta(minutes=1)]
                touched=minutes.Low<=order.created.price if order.issell() else minutes.High>=order.created.price
                hit=minutes.index[touched][0]
                # First 5m candle whose range reaches the stop. Round uncertain intrabar fills up.
                if (minutes.at[hit,'Open']>order.created.price if order.issell() else minutes.at[hit,'Open']<order.created.price):
                    hit+=pd.Timedelta(minutes=5)
                unlock=(hit.normalize()+pd.Timedelta(days=7-hit.weekday()) )
                assert pending is None
        return notify(self,order)
    def step(self):
        nonlocal pending,unlock,wait,current
        t=pd.Timestamp(self.data.datetime.datetime(0))
        current=t
        if wait is not None:
            assert not self.position and not self.order
            if self.at_backtest_end() or self.cross[0] or wait['方向']*(self.fast[0]-self.slow[0])<=0:
                wait['方式']='到期' if self.at_backtest_end() else '方向失效'
                wait=None
                return next_c1(self)
            return queue(self,len(self.data)-1)
        if unlock is None or t<start or self.at_backtest_end():
            return next_c1(self)
        assert not self.position and not self.order
        i=len(self.data)-1
        when=bars.index[bars.index.get_loc(t)+1]
        side=int(self.cross[0])
        if when<unlock:
            if side:
                pending=(side,t)

            return
        limit=unlock
        unlock=None
        waiting=pending
        pending=None
        if side or not waiting:
            return next_c1(self)
        direction,signal=waiting
        if direction*(self.fast[0]-self.slow[0])>0:
            self.retried=False
            self.retry_side=0
            self.early_attempted=False
            if mode=='下周一':
                delayed[str(when)]=(str(signal),str(limit))
                self.order=self._enter_side(direction,i)
                return
            wait=dict(合约='JM'+m,方向=direction,信号=str(signal),交叉收盘=bars.at[signal,'Close'],
                      解禁=str(limit),恢复时刻=str(when),ATR=self.atr_values[i],恢复开盘=None)
            audit.append(wait)
            queue(self,i)
    def protect(self,order):
        children=install(self,order)
        meta.append([str(self.data.datetime.datetime(0)),abs(order.executed.price-abs(self.level))])
        return children
    from server.core.contract_backtest import contract_scope
    for m in '2305 2309 2401 2405 2409 2501 2505 2509 2601 2605 2609 2701 2705'.split():
        raw=MarketCache().latest_minutes('tqsdk','JM'+m,'2022-01-01')
        bars=synthesize_hour(raw,'JM'+m,now=pd.Timestamp('2026-12-31 15:00'))
        start=pd.Timestamp(contract_scope('JM'+m,m,strategy_name=C1.__name__)['start_date'])
        pending=None
        wait=partial=None
        delayed={}
        meta=[]
        with patch.object(Broker,'_try_exec_market',fill),patch.object(Broker,'_try_exec_stop',check),patch.object(stage,'guard_update',advance),patch.object(C1,'notify_order',note),patch.object(C1,'next',step),patch.object(C1,'install_rr_protection',protect):
            rows,eq=run(m,raw,bars)
        assert [r[1] for r in rows]==[a[0] for a in meta]
        for r,(_,risk) in zip(rows,meta):
            result.append(r+[mode,risk,*delayed.get(r[1],('',''))])
        curves.append(eq.assign(方案=mode))
    return result,pd.concat(curves),audit

if __name__=='__main__':
    out=Path('reports/jm_week_ma20_2326')
    out.mkdir(exist_ok=True,parents=True)
    with ProcessPoolExecutor(3) as pool:
        rows,curves,events=zip(*pool.map(simulate,['原C1','下周一','1ATR回踩']))
    df=pd.DataFrame(sum(rows,[]),columns='合约 开仓 开价 方向 平仓 平价 点数 手续费 净利 方案 初始风险点 补入信号K起始 解禁'.split())
    df=df[df.开仓>='2023']
    eq=pd.concat(curves)
    stats=[]
    for mode,g in df.groupby('方案',sort=False):
        for y in ['2023','2024','2025','2026','合计']:
            a=g if y=='合计' else g[g.开仓.str.startswith(y)]
            end=g[g.开仓>a.开仓.max()].开仓.min() if y not in ['2026','合计'] else '2027'
            z=eq[(eq.方案==mode)&(eq.date>=a.开仓.min())&(eq.date<end)]
            v=np.r_[0,z.delta.cumsum()]
            x=a.净利
            assert abs(v[-1]-x.sum())<.02
            dd=max(np.maximum.accumulate(v)-v)
            stats.append([mode,y,len(x),sum(a.解禁!=''),sum(x>0),100*(x>0).mean(),a.点数.sum(),x.sum(),dd,dd/60,-x[x>0].sum()/x[x<0].sum(),x.sum()/dd])
    s=pd.DataFrame(stats,columns='方案 年份 笔数 延后入场 胜 胜率 毛点数 净利 回撤 回撤点 PF 收益回撤比'.split())
    print(s.round(3).to_string(index=False))
    ref=pd.read_csv('reports/jm_week_2326/summary.csv').iloc[:10]
    for c in ['笔数','净利','回撤']:
        assert np.allclose(s[c].iloc[:10],ref[c],atol=.01)
    delayed=df[df.解禁!='']
    assert (delayed.开仓>=delayed.解禁).all()
    print(delayed[['方案','补入信号K起始','开仓','开价','方向','净利']].round(1).to_string(index=False))
    audit=pd.DataFrame(sum(events,[]))
    print(audit[['信号','距离ATR','方式','触价区间起点','成交价']].round(2).to_string(index=False))
    for name,t in [('summary',s),('trades',df),('signals',audit)]:
        t.round(4).to_csv(out/(name+'.csv'),index=False,encoding='utf-8-sig')
