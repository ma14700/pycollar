export const storage='pycollar.watch.v1';
export const baseKey=storage+'.syncBase';

export function fields(items){
  return items.map(({id,symbol,side,lots,price,entry_time,strategy,provider,tick,entry_reason,reentered=false})=>
    ({id,symbol,side,lots,price,entry_time,strategy,provider,tick,reentered,...(entry_reason?{entry_reason}:{})}));
}

export function fingerprint(items){
  return JSON.stringify(fields(items));
}

export function syncAction(local,project,base,firstVisit){
  if(!project.saved_at)return 'local';
  const here=fingerprint(local), there=fingerprint(project.holdings);
  if(here===there)return 'same';
  if(firstVisit||here===base)return 'restore';
  if(there===base)return 'local';
  return 'conflict';
}
