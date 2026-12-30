"""python -m scripts.jm_div2_review. Only reads cached TQ 5m bars."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from unittest.mock import patch
from itertools import groupby
import numpy as np
import pandas as pd
from server.core import strategy
from server.core.strategy_stage_guard import MA20MA55StageGuardC1Strategy as C1
from server.core.synthetic_hour import synthesize_hour
from server.core.market_cache import MarketCache
from server.core.engine import BacktestEngine

OUT=Path('reports/jm_div2')
OUT.mkdir(exist_ok=True,parents=True)
MONTHS=[str(y)+m for y in (24,25,26,27) for m in ('01','05','09')][1:-2]

class Divergence(C1):
    def __init__(self):
        super().__init__()
        c=self.data.p.dataname.Close
        self.dif=(c.ewm(span=12,adjust=False).mean()-c.ewm(span=26,adjust=False).mean()).values
        self.regime=0
        self.records=[]
        self.closed_by={}
        self.signals=[]
        self.primary=[]
        self.pending_kind=''

    def notify_order(self,o):
        if o.status==o.Completed:
            if o.info.get('guard_reason'):
                self.closed_by[str(self.data.datetime.datetime(0))]=o.info['guard_reason']
            elif o.info.get('rr_entry'):
                self.primary.append(self.pending_kind)
        super().notify_order(o)

    def signal(self,i):
        s=self.regime
        if not s or self.count>=2 or i-2<=self.began:return False
        line=self.data.high if s>0 else self.data.low
        val=s*line[-2]
        if not (val>max(s*line[-4],s*line[-3]) and val>=max(s*line[-1],s*line[0])): return False
        pivot=(str(self.data.datetime.datetime(-2)),val,s*self.dif[i-2])
        if self.last is not None:
            divergent=val>self.last[1] and pivot[2]<self.last[2]
            if divergent:
                self.count+=1
                self.records.append((self.last,pivot))
            elif self.strict:
                self.count=0
                self.records=[]
            elif val<=self.last[1]:
                return False
        self.last=pivot
        return self.count==2

    def next(self):
        if not self.pre_next() or self.order:return
        i=len(self.data)-1
        ts=str(self.data.datetime.datetime(0))
        main=int(self.cross[0])
        if main:
            self.began=i
            self.cross_time=ts
            self.regime=main
            self.count=0
            self.last=None
            self.records=[]
            self.retry_side=0
            if self.position.size*main<0:
                self._cancel_guard()
                self.order=self.close(guard_reason='均线反叉')
                return
        fired=self.signal(i)
        if fired:
            detail=[self.cross_time,ts,'顶背离' if self.regime>0 else '底背离']
            for pair in self.records:
                for stamp,price,dif in pair:
                    detail.extend([stamp,self.regime*price,round(self.regime*dif,5)])
            self.signals.append(detail+['持仓跳过' if self.position else '入场'])
        if not self.position:
            if fired or self._retry_signal(i):
                self.retried=not fired
                self.pending_kind='二次背离' if fired else 'MA144重入'
                side=-self.regime if fired else self.retry_side
                self.retry_side=0
                self.order=self._enter_side(side,i)
            return
        # Same-direction confirmation must not replace the actual entry's protection.
        saved=self.cross
        self.cross=(0,)
        try: super().next()
        finally:self.cross=saved

def run(month):
    sym='JM'+month
    raw=MarketCache().latest_minutes('tqsdk',sym,'2022-01-01')
    bars=synthesize_hour(raw,sym,now=pd.Timestamp('2026-12-24'))
    trades=[]; signals=[]; curves=[]
    for mode in ('C1','累计','连续'):
        class Review(Divergence):
            strict=mode=='连续'
            def stop(self):
                store.append(self)
                super().stop()
        store=[]
        e=BacktestEngine()
        e._fetch_market=lambda **kw:bars.loc[kw['start_date']:]
        with patch.object(strategy,C1.__name__,C1 if mode=='C1' else Review):
            r=e.run('JM0','60',dict(print_log=False,fixed_size=1,commission_rate=.0001,slippage_rate=0),initial_cash=100000,strategy_name=C1.__name__,data_provider='tqsdk',contract_month=month,synthesize_60=True)
        assert 'error' not in r,r.get('error')
        if store:
            obj=store[0]
            signals.extend([[sym,mode]+x for x in obj.signals])
        first=None; total=0
        for t in r['trades']:
            if first:
                pts=(t['price']-first['price'])*first['position']
                net=pts*60-sum(x['commission']/abs(x['size']) for x in (first,t))
                total+=net
                trades.append([sym,mode,kind,first['date'],first['price'],'多' if first['position']>0 else '空',t['date'],t['price'],pts,net,obj.closed_by.get(t['date'],'合约窗口结束') if store else ''])
            first=t if t['position'] else None
            if first:kind=obj.primary.pop(0) if store else '原C1'
        eq=pd.DataFrame(r['equity_curve'])
        assert first is None and abs(total-eq.value.iloc[-1]+100000)<.02
        eq['版本']=mode
        eq['净变动']=eq.value.diff().fillna(eq.value.iloc[0]-100000)
        curves.append(eq[['date','净变动','版本']])
    print(sym,len(signals),flush=True)
    return trades,signals,pd.concat(curves)

if __name__=='__main__':
    with ProcessPoolExecutor(4) as pool:
        packs=list(pool.map(run,MONTHS))
    rows,sigs,eq=zip(*packs)
    df=pd.DataFrame(sum(rows,[]),columns='合约 版本 类型 开仓 开价 方向 平仓 平价 点数 净利 离场'.split())
    df=df[df.开仓>='2024']
    curves=pd.concat(eq)
    signals=pd.DataFrame(sum(sigs,[]),columns=['合约','版本','均线交叉K线起点','确认K线起点','类型']+[n+k for n in ['一前','一后','二前','二后'] for k in ['时间','价格','DIF']]+['动作'])
    stats=[]
    for v,g in df.groupby('版本',sort=False):
        x=g.净利
        curve=np.r_[0,curves.loc[(curves.版本==v)&(curves.date>=g.开仓.min()),'净变动'].cumsum()]
        assert abs(curve[-1]-x.sum())<.02
        dd=max(np.maximum.accumulate(curve)-curve)
        stats.append([v,len(x),(x>0).sum(),(x>0).mean()*100,g.点数.sum(),x.sum(),dd,dd/60,-x[x>0].sum()/x[x<0].sum(),max([len(list(b)) for a,b in groupby(x<0) if a] or [0]),*(x[g.开仓.str.startswith(str(y))].sum() for y in range(2024,2027))])
    s=pd.DataFrame(stats,columns='版本 笔数 盈利笔数 胜率 点数 净利 小时回撤 回撤折点 PF 最长连亏 2024 2025 2026'.split())
    print(s.round(2).to_string(index=False))
    print(df[df.版本!='C1'].round(2).to_string(index=False))
    for label,data in [('summary',s),('trades',df),('signals',signals)]:
        data.round(5).to_csv(OUT/(label+'.csv'),index=False,encoding='utf-8-sig')
