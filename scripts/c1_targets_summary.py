import numpy as np
import pandas as pd
from pathlib import Path
out=Path('reports/c1_targets')
files=sorted(out.glob('??[0-9]*.csv'))
allrows=pd.concat([pd.read_csv(f) for f in files],ignore_index=True)
rows=allrows[allrows.开仓>='2024'].copy()
stats=[]
for (p,v),g in rows.groupby(['品种','版本'],sort=False):
 eq=pd.concat([pd.read_csv(f.with_suffix('.eq')) for f in files if f.stem.startswith(p)])
 x=g.净利
 curve=np.r_[0,eq.loc[(eq.版本==v)&(eq.date>=g.开仓.min()),'净变动'].cumsum()]
 assert abs(curve[-1]-x.sum())<.02,(p,v,curve[-1],x.sum())
 dd=max(np.maximum.accumulate(curve)-curve)
 mult={'JM':60,'FU':10,'SH':30}[p]
 stats.append([p,v,len(x),g.触及目标.sum(),(x>0).mean()*100,g.点数.sum(),x.sum(),dd,dd/mult,-x[x>0].sum()/x[x<0].sum(),*(x[g.开仓.str.startswith(str(y))].sum() for y in range(2024,2027))])
s=pd.DataFrame(stats,columns='品种 版本 笔数 目标止盈 胜率 点数 净利 小时回撤 回撤折点 PF 2024 2025 2026'.split())
print(len(files),s.round(2).to_string(index=False))
s.round(3).to_csv(out/'summary.csv',index=False,encoding='utf-8-sig')
rows.round(4).to_csv(out/'trades.csv',index=False,encoding='utf-8-sig')
pair=rows.pivot(index=['品种','合约','开仓','开价','方向','初始风险'],columns='版本',values='净利').reset_index()
pair['3R差额']=pair['3R'].fillna(0)-pair.C1.fillna(0)
pair.round(2).to_csv(out/'paired.csv',index=False,encoding='utf-8-sig')
for p,g in pair.groupby('品种'):
 print(p,g.nsmallest(2,'3R差额').round(1).to_string(index=False))
