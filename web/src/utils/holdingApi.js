import api from './api.js';

export function replayHolding(entry,signal,localOnly=true){
  return api.post('/api/strategy/position-watch',{...entry,local_only:localOnly,live:true},{signal,timeout:90000});
}

export const refreshHolding=(entry,signal)=>replayHolding(entry,signal,false);
