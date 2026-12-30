from pathlib import Path
import pandas as pd
from server.core.execution_delay import SignalDelayBroker
from server.core.engine import BacktestEngine
from server.core.market_cache import MarketCache
from server.core.synthetic_hour import synthesize_hour
from server.core.strategy_stage_guard import MA20MA55StageGuardC1Strategy as C1
from unittest.mock import patch
from math import ceil
from concurrent.futures import ProcessPoolExecutor
out=Path('reports/c1_targets')
out.mkdir(exist_ok=True)
original=SignalDelayBroker._try_exec_stop
install=C1.install_rr_protection

def run(sym):
 p=sym[:2]
 mult={'JM':60,'SH':30,'FU':10}[p]
 raw=MarketCache().latest_minutes('tqsdk',sym,'2022-01-01')
 bars=synthesize_hour(raw,sym,now=pd.Timestamp('2026-12-24'))
 rows=[]; curves=[]
 def start(self,order):
    children=install(self,order)
    side=1 if self.position.size>0 else -1
    entry=order.executed.price
    self.risk=round(abs(entry-side*self.level),8)
    distance=3*self.risk if mode=='3R' else ceil(entry*.03/self.p.price_tick)*self.p.price_tick
    self.target=entry+side*distance
    risks.append(self.risk)
    return children
 def execute(b,o,op,h,l,sl,cl):
    if mode=='C1':return original(b,o,op,h,l,sl,cl)
    side=1 if o.issell() else -1
    tp=o.owner.target
    if (h>=tp if side>0 else l<=tp):
        def hit(opening,high,low):
            if side*(opening-tp)>=0:return opening
            if low<=sl if side>0 else high>=sl:return None
            if high>=tp if side>0 else low<=tp:return tp
            return False
        price=hit(op,h,l)
        if price is None:
            t=pd.Timestamp(o.data.datetime.datetime(0))
            for q in raw.loc[t:bars.at[t,'bar_end']-pd.Timedelta(minutes=1)].itertuples():
                price=hit(q.Open,q.High,q.Low)
                if price is not False:break
        if price is not None and price is not False:
            o.addinfo(guard_reason=mode)
            targets.add(str(o.data.datetime.datetime(0)))
            b._execute(o,ago=0,price=price)
            return
    return original(b,o,op,h,l,sl,cl)
 for mode in ['C1','3R','3%']:
    targets=set();risks=[]
    e=BacktestEngine()
    e._fetch_market=lambda **kw:bars.loc[kw['start_date']:]
    params=dict(print_log=False,fixed_size=1,commission_rate=.0001,slippage_rate=0)
    if mode!='C1':params['trail_activate_pct']=99.
    with patch.object(SignalDelayBroker,'_try_exec_stop',execute),patch.object(C1,'install_rr_protection',start):
        r=e.run(p+'0','60',params,initial_cash=100000,strategy_name=C1.__name__,data_provider='tqsdk',contract_month=sym[2:],synthesize_60=True)
    assert 'error' not in r,r.get('error')
    first=None;total=0
    for t in r['trades']:
        if first:
            pts=(t['price']-first['price'])*first['position']
            net=pts*mult-sum(x['commission']/abs(x['size']) for x in (first,t))
            total+=net
            rows.append([p,sym,mode,first['date'],first['price'],'多' if first['position']>0 else '空',risks.pop(0),t['date'],t['price'],pts,net,t['date'] in targets])
        first=t if t['position'] else None
    eq=pd.DataFrame(r['equity_curve'])
    assert not risks and first is None and abs(total-eq.value.iloc[-1]+100000)<.02
    eq['版本']=mode
    eq['净变动']=eq.value.diff().fillna(eq.value.iloc[0]-100000)
    curves.append(eq[['date','净变动','版本']])
 df=pd.DataFrame(rows,columns='品种 合约 版本 开仓 开价 方向 初始风险 平仓 平价 点数 净利 触及目标'.split())
 df.to_csv(out/(sym+'.csv'),index=False,encoding='utf-8-sig')
 pd.concat(curves).to_csv(out/(sym+'.eq'),index=False)
 print(sym,len(rows),flush=True)

if __name__=='__main__':
 syms=[p+m for m in ['2405','2409','2501','2505','2509','2601','2605','2609','2701'] for p in ['SH','FU','JM']]
 with ProcessPoolExecutor(4) as pool:
    list(pool.map(run,syms))
