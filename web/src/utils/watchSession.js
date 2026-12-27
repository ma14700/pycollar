export function sessionTrade(entry,result,snapshot,source){
  const outcome={...result};
  delete outcome.bars;
  const end=outcome.exit?.price??outcome.last;
  const pnl=(end-entry.price)*entry.side*entry.lots*outcome.multiplier;
  const i=snapshot.bars.findLastIndex(b=>b[0]<=entry.entry_time);
  const covered=i>=0 && entry.entry_time<snapshot.hour_ends?.[snapshot.hour_ends.length-snapshot.bars.length+i]
    && snapshot.updated===result.updated && (!result.exit||result.exit.time<snapshot.confirmed);
  return {key:entry.id,entry,outcome,snapshot:covered?snapshot:null,pnl,practice:!!source,books:source?[source.name]:[]};
}

export function addTrade(rows,row){
  return rows.some(r=>r.key===row.key)?rows:[row,...rows];
}

export function saveRequest(requests,row,book,createId){
  const key=row.key+':'+book.id;
  if(!requests.has(key))requests.set(key,createId());
  return {...row.entry,request_id:requests.get(key)};
}
