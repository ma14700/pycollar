// Rebuild only the observed part of the trading day, including its night session.
export function watchDaily(info, time, atOpen=false) {
  const {bars,warmup,trading_dates:days,hour_ends:ends}=info;
  if(!days || !ends || !warmup)return null;
  const last=bars.findLastIndex(b=>b[0]<=time);
  if(last<0)return null;
  const candles=[],dates=[];
  const limit=warmup.length+last;
  for(let i=0;i<=limit;i++){
    const bar=i<warmup.length?warmup[i]:bars[i-warmup.length].slice(1,5);
    const [o,c,l,h]=i===limit&&atOpen?Array(4).fill(bar[0]):bar;
    if(days[i]!==dates.at(-1)){
      dates.push(days[i]);
      candles.push([o,c,l,h]);
    }else{
      const day=candles.at(-1);
      day[1]=c;
      day[2]=Math.min(day[2],l);
      day[3]=Math.max(day[3],h);
    }
  }
  // Prefer official OHLC for completed days. Never replace the observed day.
  if(info.daily_prefix?.length){
    const history=new Map(dates.map((day,i)=>[day,candles[i]]));
    for(const [day,...ohlc] of info.daily_prefix){
      if(day<days[warmup.length]&&day<dates.at(-1))history.set(day,ohlc);
    }
    dates.splice(0,dates.length,...Array.from(history.keys()).sort());
    candles.splice(0,candles.length,...dates.map(day=>history.get(day)));
  }
  const closes=candles.map(d=>d[1]);
  const ma=n=>closes.map((_,i)=>i+1<n?null:closes.slice(i+1-n,i+1).reduce((a,b)=>a+b,0)/n);
  let fast=closes[0],slow=fast,signal=0;
  const dif=[],dea=[],hist=[];
  for(const c of closes){
    fast+=(c-fast)*2/13;
    slow+=(c-slow)*2/27;
    const d=fast-slow;
    signal+=(d-signal)*2/10;
    dif.push(d);dea.push(signal);hist.push(2*(d-signal));
  }
  return {dates,candles,ma,dif,dea,hist,asOf:atOpen?bars[last][0]:ends[limit]};
}
