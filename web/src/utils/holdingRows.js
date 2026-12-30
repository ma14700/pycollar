import {futuresMap} from '../constants/index.js';

export function contractLabel(symbol){
  const name=futuresMap[symbol.toUpperCase().replace(/\d+$/,'')];
  return name?name+' '+symbol:symbol;
}

export function holdingSummary(rows){
  let closed=0,floating=0,count=0;
  for(const {pnl,outcome} of rows){
    if(!Number.isFinite(pnl))continue;
    const cents=Math.round(pnl*100);
    if(outcome?.exit)closed+=cents;
    else floating+=cents;
    count++;
  }
  return {count,closed:closed/100,floating:floating/100,total:(closed+floating)/100};
}

export function holdingRows(list,results,query,filter){
  const needle=query.trim().toUpperCase();
  return list.map(entry=>{
    const value=results.get(entry);
    const outcome=value?.outcome;
    const status=!value?'计算中':value.mismatch?'核对成交':value.error?'行情不足':outcome.exit?'模拟离场':outcome.stop==null?'待离场':'持有中';
    const price=outcome?.exit?.price??outcome?.last;
    const pnl=price==null?null:(price-entry.price)*entry.side*entry.lots*outcome.multiplier;
    return {entry,status,price,pnl:Number.isFinite(pnl)?pnl:null,outcome,error:value?.error};
  }).filter(({entry,status})=>
    (filter==='全部'||status===filter)&&
    [contractLabel(entry.symbol),entry.strategy,entry.entry_time,entry.entry_reason??''].some(v=>v.toUpperCase().includes(needle)));
}

export function formatHoldingTime(minutes){
  if(minutes==null)return '—';
  const days=Math.floor(minutes/1440),hours=Math.floor(minutes%1440/60),rest=minutes%60;
  return (days?days+'天':'')+(hours?hours+'小时':'')+(rest||!minutes?rest+'分':'');
}

export function holdingPeriod(entry,data){
  const start=data.estimated_fill?.start??entry.entry_time;
  const end=data.exit?.time??data.updated;
  const timestamp=t=>Date.parse(t.replace(' ','T')+'+08:00');
  const minutes=start&&end?(timestamp(end)-timestamp(start))/60000:NaN;
  if(!Number.isFinite(minutes)||minutes<0)return {};
  // signal is the preceding hour's close. The series includes warmup and post-exit bars.
  let bars;
  if(data.signal&&data.confirmed&&Array.isArray(data.bars)){
    bars=data.bars.filter(([time])=>time>=data.signal&&time<=end).length;
    if(data.updated>data.confirmed&&end>=data.confirmed)bars++;
  }
  return {minutes,bars};
}

// Limit concurrent local replays. A failed contract must not block other rows.
export async function loadHoldings(entries,signal,load,receive){
  const queue=entries.values();
  async function worker(){
    while(!signal.aborted){
      const {value:entry,done}=queue.next();
      if(done)return;
      let value;
      try{
        const {data}=await load(entry,signal);
        value={outcome:{...data,period:holdingPeriod(entry,data)}};
        delete value.outcome.bars;
      }catch(e){
        const detail=e.response?.data?.detail;
        value={mismatch:e.response?.status===409,error:typeof detail==='string'?detail:'读取失败，请打开持仓刷新行情后重试。'};
      }
      if(!signal.aborted)receive(entry,value);
    }
  }
  await Promise.all([worker(),worker()]);
}
