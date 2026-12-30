// Event timestamps are close times. A touch belongs to the hour containing the fill.
export function watchMarkers(times,result){
  if(!result)return [];
  const events=result.events||[];
  const activation=events.find(e=>e.kind==='activation'||e.action.includes('启动结构跟踪'));
  const moves=events.filter(e=>e.kind==='trail'||e.action==='结构止盈 · 下根生效');
  const markers=[];
  function put(index,kind,label,price,color,details){
    if(index<0)return;
    markers.push({index,kind,label,price,color,details,time:times[index]});
  }
  const confirmIndex=e=>e.bar_time?times.indexOf(e.bar_time):times.findLastIndex(t=>t<e.time);
  const stops=new Map(result.stops||[]);
  const current=e=>stops.get(times[confirmIndex(e)]);
  const transition=e=>{
    const from=current(e);
    return (from==null?'':from+' → ')+e.price;
  };
  if(activation){
    const index=confirmIndex(activation);
    const update=events.find(e=>(e.kind==='guard'||moves.includes(e))&&confirmIndex(e)===index);
    const price=current(activation);
    const protection=update?'下根保护 '+transition(update):price==null?'':'保护不变 '+price;
    put(index,'start',(result.trail_label??result.trail_activate_pct+'%')+' 启动 · 触发价 '+activation.price+
      (protection?'\n'+protection:''),activation.price,'#4f56c8',[activation.detail]);
  }
  moves.forEach((e,i)=>{
    const first=i===0,last=i===moves.length-1;
    const source=e.source_time||e.detail?.match(/^(\d{4}-\d\d-\d\d \d\d:\d\d) 起/)?.[1];
    const index=source?times.indexOf(source):confirmIndex(e);
    const label=first?'首次移损':last?(result.exit?'末次移损':'最近移损'):'移损';
    const start=markers.find(m=>m.index===index&&m.kind==='start');
    if(start){
      start.label=start.label.split('\n')[0]+'\n'+label+' '+transition(e)+'（下根生效）';
      start.price=e.price;
      start.details.push(e.detail);
    }else{
      const effective=index===confirmIndex(e)?'下根生效':'启动后生效';
      put(index,first?'first':last?'last':'move',label+' '+transition(e)+'（'+effective+'）',e.price,last?'#b45309':'#008579',[e.detail]);
    }
  });
  const exit=result.exit;
  if(exit)put(times.findLastIndex(t=>t<=exit.time),'exit','离场 '+exit.price,exit.price,'#b4385a',
    [exit.time+' · '+exit.reason+' · 成交价 '+exit.price]);
  return markers;
}
