from scripts import eight_atr_review as review
from server.core.strategy_stage_guard import MA20MA55StageGuardCATR1Strategy as Strategy
from pathlib import Path
import datetime

if __name__=='__main__':
    original=Strategy.install_rr_protection
    def by_date(self,order):
        self.p.price_tick=1 if self.data.datetime.datetime(0)>=datetime.datetime(2026,4,9,21) else 2
        try:
            return original(self,order)
        finally:
            self.p.price_tick=2
    Strategy.install_rr_protection=by_date
    review.OUT=review.OUT/'p_actual_tick'
    df,s=review.process('P')
    for table,file in [(df,'trades'),(s,'summary')]:
        table.round(3).to_csv(review.OUT/(file+'.csv'),index=False,encoding='utf-8-sig')
    print(s.round(2).to_string(index=False))
