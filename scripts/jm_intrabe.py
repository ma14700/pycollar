"""Run from repository root with python -m scripts.jm_intrabe."""
from pathlib import Path
import json
from itertools import groupby
import numpy as np
import pandas as pd
from server.core.engine import BacktestEngine
from server.core.market_cache import MarketCache
from server.core.synthetic_hour import synthesize_hour

from server.core.execution_delay import SignalDelayBroker
from math import ceil
from concurrent.futures import ProcessPoolExecutor
OUT=Path('jm_intrabe')
MONTHS=['2505','2509','2601','2605','2609','2701','2705']
CASES=[v+k for v in ['C1','C2'] for k in ['原版','先顺','先逆']]
original=SignalDelayBroker._try_exec_stop

def run(m):
    sym='JM'+m
    raw=MarketCache().latest_minutes('tqsdk',sym,'2022-01-01')
    parts={}
    bars=synthesize_hour(raw.loc[:'2026-12-25 22:59'],sym,now=pd.Timestamp('2026-12-25 23:00'),execution_quarters=parts)
    logs=[]
    def check(self,order,op,hi,lo,stop,cl):
        pos=self.getposition(order.data)
        side=1 if pos.size>0 else -1
        entry=pos.price
        target=entry+side*ceil(entry*.02/.5-1e-9)*.5
        if side*(stop-entry)>=0 or side*((hi if side>0 else lo)-target)<0:
            return original(self,order,op,hi,lo,stop,cl)
        hour=pd.Timestamp(order.data.datetime.datetime(0))
        armed=False
        for stamp,o,h,l,c in parts[hour]:
            fav,adv=(h,l) if side>0 else (l,h)
            ambiguous=not armed and side*(o-stop)>0 and side*(o-target)<0 and side*(fav-target)>=0 and side*(adv-entry)<=0
            if ambiguous: logs.append([v,sym,hour,stamp,entry,target,'顺序不明'])
            path=(o,fav,adv,c) if v.endswith('先顺') else (o,adv,fav,c)
            for j,x in enumerate(path):
                level=entry if armed else stop
                if side*(x-level)<=0:
                    if not armed:
                        return original(self,order,op,hi,lo,stop,cl)
                    price=x if not j else entry
                    logs.append([v,sym,hour,stamp,entry,price,'盘中平仓'])
                    order.addinfo(guard_reason='成本保护')
                    return self._execute(order,ago=0,price=price)
                if not armed and side*(x-target)>=0:
                    armed=True
                    logs.append([v,sym,hour,stamp,entry,target,'触发保本'])
        assert armed
        # Surviving positions get the existing close update and structural logic.
    for v in CASES:
        SignalDelayBroker._try_exec_stop=original if v.endswith('原版') else check
        e=BacktestEngine()
        e._fetch_market=lambda **kw: bars.loc[kw['start_date']:]
        r=e.run('JM0','60',dict(include_gap=True,print_log=False,fixed_size=1,commission_rate=.0001,slippage_rate=0),
            initial_cash=100000,strategy_name='MA20MA55StageGuard'+v[:2]+'Strategy',data_provider='tqsdk',
            contract_month=m,synthesize_60=True,contract_end_date='2026-12-25' if m=='2705' else None)
        assert 'error' not in r,r.get('error')
        (OUT/f'{v}_{m}.json').write_text(json.dumps({k:r[k] for k in ['trades','equity_curve']},default=str),encoding='utf8')
    print(m,flush=True)
    return logs

def report():
    rows, summary = [], []
    for v in CASES:
        values = []
        for m in MONTHS:
            d = json.loads((OUT/f'{v}_{m}.json').read_text(encoding='utf8'))
            first = None
            net = 0
            for t in d['trades']:
                if first:
                    fee = sum(x['commission']/abs(x['size']) for x in (first,t))
                    pnl = (t['price']-first['price'])*first['position']*60-fee
                    net += pnl
                    if first['date'] >= '2025':
                        rows.append([v,'JM'+m,first['date'],first['price'],'多' if first['position']>0 else '空',
                                     t['date'],t['price'],round(pnl,3)])
                first = t if t['position'] else None
            curve = pd.DataFrame(d['equity_curve'])
            assert first is None and abs(net-(curve.value.iloc[-1]-100000))<.02
            curve['value'] += (values[-1].value.iloc[-1] if values else 0)-100000
            values.append(curve)
        eq = pd.concat(values,ignore_index=True)
        for start in ['2025']:
            subset = [x for x in rows if x[0]==v and x[2]>=start]
            pnl = np.array([x[-1] for x in subset])
            equity = eq.loc[eq.date < subset[0][2],'value'].iloc[-1]
            curve = np.r_[0,eq.loc[eq.date>=subset[0][2],'value']-equity]
            assert abs(curve[-1]-pnl.sum())<.02
            years = [sum(x[-1] for x in subset if x[2].startswith(str(y))) for y in range(2025,2027)]
            streak = max(len(list(g)) for loss,g in groupby(pnl<0) if loss)
            dd = max(np.maximum.accumulate(curve)-curve)
            summary.append([v,start,*years,pnl.sum(),len(pnl),100*(pnl>0).mean(),
                            -pnl[pnl>0].sum()/pnl[pnl<0].sum(),dd,pnl.min(),streak,pnl.sum()-sum(sorted(pnl)[-3:])])
    df = pd.DataFrame(rows,columns='版本 合约 开仓时间 开仓价 方向 平仓时间 平仓价 净盈亏'.split())
    df.to_csv(OUT/'trades.csv',index=False,encoding='utf-8-sig')
    j = df.pivot(index=['合约','开仓时间','开仓价','方向'],columns='版本',values='净盈亏')
    j[j.fillna(0).nunique(axis=1)>1].to_csv(OUT/'changes.csv',encoding='utf-8-sig')
    s = pd.DataFrame(summary,columns='版本 起始年 2025 2026 净利 笔数 胜率百分比 PF 小时权益最大回撤 最差单笔 最长连亏 剔除最大三笔盈利后'.split())

    s.round(3).to_csv(OUT/'summary.csv',index=False,encoding='utf-8-sig')
    print(s.round(2).to_string(index=False))

if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    with ProcessPoolExecutor(5) as pool:
        logs=sum(pool.map(run,MONTHS),[])
    pd.DataFrame(logs,columns='版本 合约 小时起点 五分钟起点 开仓价 价格 事件'.split()).to_csv(OUT/'events.csv',index=False,encoding='utf-8-sig')
    report()
