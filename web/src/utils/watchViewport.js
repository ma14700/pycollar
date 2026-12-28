// Use timestamps so a cache refresh can prepend or append history without scrolling.
export function initialWindow(times, entry, live=false, replay=false) {
  const end = live || replay ? times.length-1 : entry ? Math.max(0, times.findLastIndex(t => t <= entry)) : Math.min(55, times.length - 1);
  const count = live ? 120 : 56;
  return [times[Math.max(0, end - count + 1)], times[end]];
}

export function refreshedWindow(times, range, previousEnd, entry, live=false) {
  if ((!live&&entry) || range[1] !== previousEnd || times.at(-1) <= previousEnd) return range;
  if(live){
    const left=times.indexOf(range[0]);
    const right=times.indexOf(previousEnd);
    return left<0||right<left?initialWindow(times,null,true):[times.at(-1-(right-left)),times.at(-1)];
  }
  const oldRight = times.indexOf(previousEnd);
  const oldLeft = times.indexOf(range[0]);
  if (oldLeft < 0 || oldRight < oldLeft) return range;
  return [times[times.length - 1 - (oldRight - oldLeft)], times.at(-1)];
}

export function watchZoom(times, [left, right]) {
  const start = times.findIndex(t => t >= left);
  const startValue = start < 0 ? times.length - 1 : start;
  const endValue = Math.max(startValue, times.findLastIndex(t => t <= right));
  const range = {startValue, endValue};
  return [
    {type:'inside', ...range},
    {type:'slider', ...range, showDataShadow:false, bottom:6, height:22}
  ];
}

export function readWindow(instance) {
  const {dataZoom, xAxis} = instance.getOption();
  const {startValue, endValue} = dataZoom[0];
  return [xAxis[0].data[startValue], xAxis[0].data[endValue]];
}

export function tradeWindow(times, entry, exit) {
  if(!times.length)return [];
  const first=Math.max(0,times.findLastIndex(t=>t<=entry));
  const last=exit?Math.max(first,times.findLastIndex(t=>t<=exit)):times.length-1;
  return [times[Math.max(0,first-8)],times[Math.min(times.length-1,last+3)]];
}

export function watchKeyStep(event, review=false) {
  if (event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey ||
      event.metaKey || event.shiftKey) return 0;
  const step = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0;
  if (!step || (!review&&event.target?.closest?.('[role="dialog"]')) || event.target?.closest?.(
    'input,textarea,select,[contenteditable],[role="combobox"],[role="slider"],[role="menu"],[role="listbox"],[role="tablist"],[role="radiogroup"],[role="spinbutton"],[role="switch"]'
  )) return 0;
  return step;
}

export function stepWatchWindow(chart, times, range, step) {
  const {startValue, endValue} = watchZoom(times, range)[0];
  if (startValue + step < 0 || endValue + step >= times.length) return;
  chart.dispatchAction({type:'dataZoom', dataZoomIndex:0,
    startValue:startValue + step, endValue:endValue + step});
}

export function jumpWatchWindow(chart,times,range,toStart){
  const {startValue,endValue}=watchZoom(times,range)[0];
  const span=endValue-startValue;
  const left=toStart?0:times.length-1-span;
  chart.dispatchAction({type:'dataZoom',dataZoomIndex:0,startValue:left,endValue:left+span});
}
