from pathlib import Path
import pandas as pd
import numpy as np
from itertools import groupby
from unittest.mock import patch
from server.core import strategy
from server.core.market_cache import MarketCache
from server.core.synthetic_hour import synthesize_hour
from server.core.engine import BacktestEngine
from server.core.contract_backtest import contract_scope

out=Path('reports/c1_reverse')
out.mkdir(parents=True,exist_ok=True)
name='MA20MA55StageGuardC1Strategy'
base=getattr(strategy,name)
class Opposite(base):
    def next(self):
        if self.position and not self.order and not self.cross[0] and not self.at_backtest_end():
            side=1 if self.position.size>0 else -1
            ref=self.data.close[-1]
            if side*(self.data.close[0]-ref)<=-ref*.012:
                if not self.pre_next(): return
                self._cancel_guard()
                self.retry_side=0
                self.order=self.close()
                signals.append(str(self.data.datetime.datetime(0)))
                return
        super().next()

def run(sym):
    raw=MarketCache().latest_minutes('tqsdk',sym,'2022-01-01')
    if raw is None: return
    prod,m=sym[:2],sym[2:]
    end='2026-12-30' if m in ['2705','2703'] else None
    scope=contract_scope(prod+'0',m,strategy_name=name,end_date=end)
    bars=synthesize_hour(raw.loc[:'2026-12-30 13:50'],sym,now=pd.Timestamp('2026-12-30 13:55'))
    if bars.index[0]>=pd.Timestamp(scope['start_date']) or bars.index[-1]<pd.Timestamp(scope['end_date'])-pd.Timedelta(days=5):
        print('incomplete',sym,flush=True);return
    rows=[]; curves=[]
    global signals
    for label,cls in [('C1',base),('反向离场',Opposite)]:
        signals=[]
        e=BacktestEngine()
        e._fetch_market=lambda **kw:bars.loc[kw['start_date']:]
        with patch.object(strategy,name,cls):
            r=e.run(prod+'0','60',dict(print_log=False,fixed_size=1,commission_rate=.0001,slippage_rate=0),initial_cash=100000,strategy_name=name,data_provider='tqsdk',contract_month=m,synthesize_60=True,contract_end_date=end)
        assert 'error' not in r,r.get('error')
        exits={str(bars.index[bars.index.get_loc(pd.Timestamp(s))+1]):s for s in signals}
        first=None; total=0
        for t in r['trades']:
            if first:
                pts=(t['price']-first['price'])*first['position']
                net=pts*(60 if prod=='JM' else 30)-sum(x['commission']/abs(x['size']) for x in (first,t))
                total+=net
                rows.append([sym,label,first['date'],first['price'],'多' if first['position']>0 else '空',t['date'],t['price'],pts,net,exits.get(t['date'],'')])
            first=t if t['position'] else None
        eq=pd.DataFrame(r['equity_curve'])
        assert first is None and abs(total-eq.value.iloc[-1]+100000)<.02
        eq['版本']=label
        curves.append(eq[['date','value','版本']])
    pd.DataFrame(rows,columns='合约 版本 开仓 开价 方向 平仓 平价 点数 净利 反向信号K线起点'.split()).to_csv(out/(sym+'.csv'),index=False,encoding='utf-8-sig')
    pd.concat(curves).to_csv(out/(sym+'.eq'),index=False)
    print(sym,len(rows),len(signals),flush=True)

def summary():
    dfs=[]; stats=[]
    for prod in ['SH','JM','SH2703']:
        files=sorted(f for f in out.glob(prod+'*.csv') if f.stem!='SH2703' or prod=='SH2703')
        if not files:continue
        df=pd.concat([pd.read_csv(f) for f in files])
        df=df[df.开仓>='2024'].copy()
        dfs.append(df)
        for v,g in df.groupby('版本'):
            vals=[0.]
            for f in files:
                eq=pd.read_csv(f.with_suffix('.eq'))
                eq=eq[eq.版本==v]
                pre=eq.loc[eq.date<g.开仓.min()]
                eq=eq.loc[eq.date>=g.开仓.min()]
                if len(eq):
                    offset=100000 if pre.empty else pre.value.iloc[-1]
                    vals.extend((eq.value-offset+vals[-1]).tolist())
            assert abs(vals[-1]-g.净利.sum())<.05
            x=g.净利
            dd=max(np.maximum.accumulate(vals)-vals)
            stats.append([prod,v,len(g),g.反向信号K线起点.count(),(x>0).mean()*100,g.点数.sum(),x.sum(),dd,x[x>0].sum(),x[x<0].sum(),max([len(list(b)) for a,b in groupby(x<0) if a] or [0]),*(x[g.开仓.str.startswith(str(y))].sum() for y in range(2024,2027))])
    s=pd.DataFrame(stats,columns='品种 版本 笔数 新退出 胜率 点数 净利 小时最大回撤 总盈利 总亏损 最长连亏 2024 2025 2026'.split())
    print(s.round(2).to_string(index=False))
    s.to_csv(out/'summary.csv',index=False,encoding='utf-8-sig')
    all_rows=pd.concat(dfs)
    pair=all_rows[all_rows.版本=='C1'].merge(all_rows[all_rows.版本!='C1'],on=['合约','开仓','方向','开价'],how='outer',suffixes=['原','新'])
    pair['变化']=pair.净利新.fillna(0)-pair.净利原.fillna(0)
    pair=pair[(pair.变化.abs()>.001)|pair.反向信号K线起点新.notna()]
    pair.round(3).to_csv(out/'compare.csv',index=False,encoding='utf-8-sig')
    for prod in ['SH','JM']:
        z=pair[(pair.合约.str.startswith(prod))&(pair.合约!='SH2703')]
        print(prod,'better',sum(z.变化>0),'worse',sum(z.变化<0),'missed',z.净利新.isna().sum())
        print(z[['合约','方向','开仓','平仓原','平仓新','净利原','净利新','变化']].sort_values('变化').round(1).to_string(index=False))
    all_rows.to_csv(out/'trades.csv',index=False,encoding='utf-8-sig')
if __name__=='__main__':
    for m in ['2405','2409','2501','2505','2509','2601','2605','2609','2701','2705','2703']:
        for p in ['JM','SH']:
            if p+m!='JM2703' and not (out/(p+m+'.eq')).exists():run(p+m)
    summary()
