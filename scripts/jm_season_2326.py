"""python -m scripts.jm_season_2326"""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import numpy as np
from server.core.engine import BacktestEngine

from server.core.synthetic_hour import synthesize_hour

def run(m,raw,bars):
    sym='JM'+m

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


from server.core.market_cache import MarketCache
from server.core.strategy_stage_guard import MA20MA55StageGuardC1Strategy as C1
from server.core.execution_delay import SignalDelayBroker as Broker

def compare(m):
    raw=MarketCache().latest_minutes('tqsdk','JM'+m,'2022-01-01')
    bars=synthesize_hour(raw,'JM'+m,now=pd.Timestamp('2026-12-31 15:00'))
    install=C1.install_rr_protection
    thresholds=C1._guard_thresholds
    execute=Broker._try_exec_stop
    results=[]
    def start(self,order):
        children=install(self,order)
        time=self.data.datetime.datetime(0)
        self.fixed=mode=='全年3R' or (mode=='一季度3R' and time.month<=3)
        side=np.sign(self.position.size)
        price=order.executed.price
        risk=abs(price-side*self.level)
        self.tp=price+side*3*risk
        meta.append([str(time),risk,self.tp if self.fixed else None,False])
        return children
    def limits(self,i,price):
        if not self.fixed:return thresholds(self,i,price)
        return None
    def stop(b,o,op,h,l,sl,cl):
        s=1 if o.issell() else -1
        tp=o.owner.tp
        if o.owner.fixed and s*((h if s>0 else l)-tp)>=0:
            t=pd.Timestamp(o.data.datetime.datetime(0))
            part=raw.loc[t:bars.at[t,'bar_end']-pd.Timedelta(minutes=1)]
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
    for mode in ['全年C1','全年3R','一季度3R']:
        meta=[]
        with patch.object(C1,'install_rr_protection',start),patch.object(C1,'_guard_thresholds',limits),patch.object(Broker,'_try_exec_stop',stop):
            rows,eq=run(m,raw,bars)
        assert [x[1] for x in rows]==[x[0] for x in meta]
        results.append(([r+[mode]+v[1:] for r,v in zip(rows,meta)],eq.assign(方案=mode)))
    print(m,raw.index[0],raw.index[-1],flush=True)
    return results

if __name__=='__main__':
    out=Path('reports/jm_season_2326')
    out.mkdir(exist_ok=True,parents=True)
    with ProcessPoolExecutor(4) as pool:
        rr=[x for batch in pool.map(compare,'2305 2309 2401 2405 2409 2501 2505 2509 2601 2605 2609 2701 2705'.split()) for x in batch]
    df=pd.DataFrame([t for rows,_ in rr for t in rows],columns='合约 开仓 开价 方向 平仓 平价 点数 手续费 净利 方案 风险点 目标 已止盈'.split())
    df=df[df.开仓>='2023']
    eq=pd.concat([e for _,e in rr])
    stats=[]
    for mode,g in df.groupby('方案',sort=False):
        for y in ['2023','2024','2025','2026','合计']:
            a=g if y=='合计' else g[g.开仓.str.startswith(y)]
            z=eq[(eq.方案==mode)&(eq.date>=a.开仓.min())&(eq.date<(g[g.开仓> a.开仓.max()].开仓.min() if y not in ('2026','合计') else '2027'))]
            v=np.r_[0,z.delta.cumsum()]
            x=a.净利
            assert abs(v[-1]-x.sum())<.02
            dd=max(np.maximum.accumulate(v)-v)
            q=a[a.开仓.str[5:7]<='03']
            stats.append([mode,y,len(x),sum(x>0),100*(x>0).mean(),a.点数.sum(),x.sum(),dd,dd/60,-x[x>0].sum()/x[x<0].sum(),len(q),q.净利.sum(),q.已止盈.sum()])
    st=pd.DataFrame(stats,columns='方案 年份 笔数 胜 胜率 毛点数 净利 回撤 回撤点 PF 一季度笔数 一季度净利 达标'.split())
    print(st.round(3).to_string(index=False))
    for mode,expected in [('全年C1',58111.104),('一季度3R',62385.804)]:
        assert abs(df.loc[(df.方案==mode)&(df.开仓>='2025'),'净利'].sum()-expected)<.01
    print('verified 2025-26')
    d=df.pivot(index=['开仓','方向'],columns='方案',values='净利').fillna(0)
    print(d[(d['全年C1']-d['一季度3R']).abs()>.01].round(2))
    for name,table in [('summary',st),('trades',df),('comparison',d.reset_index())]:
        table.round(4).to_csv(out/(name+'.csv'),index=False,encoding='utf-8-sig')
