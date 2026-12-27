// Use timestamps so a cache refresh can prepend or append history without scrolling.
export function initialWindow(times, entry) {
  const end = entry ? Math.max(0, times.findLastIndex(t => t <= entry)) : Math.min(55, times.length - 1);
  return [times[Math.max(0, end - 55)], times[end]];
}

export function refreshedWindow(times, range, previousEnd, entry) {
  if (entry || range[1] !== previousEnd || times.at(-1) <= previousEnd) return range;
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
