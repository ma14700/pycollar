import test from 'node:test';
import assert from 'node:assert/strict';
import * as echarts from 'echarts';
import {jumpWatchWindow, initialWindow, readWindow, refreshedWindow, watchZoom, watchKeyStep, stepWatchWindow, tradeWindow} from '../src/utils/watchViewport.js';

const times=Array.from({length:170},(_,i)=>new Date(Date.UTC(2026,8,1,i)).toISOString());

test('holding mode follows newest bars with an old entry until the user scrolls away',()=>{
  const first=times.slice(0,160);
  const range=initialWindow(first,times[20],true);
  assert.deepEqual(range,[times[40],times[159]]);
  assert.deepEqual(refreshedWindow(times,range,first.at(-1),times[20],true),[times[50],times[169]]);
  assert.deepEqual(refreshedWindow(times,[times[130],times[159]],first.at(-1),times[20],true),[times[140],times[169]]);
  const past=[times[10],times[65]];
  assert.deepEqual(refreshedWindow(times,past,first.at(-1),times[20],true),past);
  assert.deepEqual(initialWindow(times,null,true),[times[50],times[169]]);
  assert.deepEqual(initialWindow(times.slice(0,80),null,true),[times[0],times[79]]);
});

test('saved trade overview includes entry and intrabar exit, or the last saved bar',()=>{
  assert.deepEqual(tradeWindow(times,times[15],times[99].replace(':00:00',':30:00')),[times[7],times[102]]);
  assert.deepEqual(tradeWindow(times,times[3]),[times[0],times.at(-1)]);
  assert.deepEqual(tradeWindow([],times[3]),[]);
  assert.deepEqual(tradeWindow(times,times[15],'2020'),[times[7],times[18]]);
  const event={key:'ArrowRight',target:{closest:selector=>selector==='[role="dialog"]'}};
  assert.equal(watchKeyStep(event),0);
  assert.equal(watchKeyStep(event,true),1);
});

test('left/right support repeats and ignore form controls and shortcuts',()=>{
  assert.equal(watchKeyStep({key:'ArrowLeft'}),-1);
  assert.equal(watchKeyStep({key:'ArrowRight',repeat:true}),1);
  for(const opts of [{target:{closest:()=>true}},{altKey:true},{ctrlKey:true},{isComposing:true},{defaultPrevented:true}]){
    assert.equal(watchKeyStep({key:'ArrowRight',...opts}),0);
  }
});

test('refresh follows only the latest window without a selected entry',()=>{
  const tail=[times[110],times[165]];
  assert.deepEqual(refreshedWindow(times,tail,times[165]),[times[114],times[169]]);
  assert.equal(refreshedWindow(times,tail,times[165],times[120]),tail);
  assert.equal(refreshedWindow(times,tail,times[166]),tail);
});

test('watch starts at first bars and saved positions end at entry',()=>{
  assert.deepEqual(initialWindow(times),[times[0],times[55]]);
  assert.deepEqual(initialWindow(times.slice(0,8)),[times[0],times[7]]);
  assert.deepEqual(initialWindow(times,times[120]),[times[65],times[120]]);
});

test('ECharts keeps dragged range on fill, replay and refreshed history',()=>{
  const chart=echarts.init(null,null,{renderer:'svg',ssr:true,width:960,height:500});
  try {
    let window=initialWindow(times);
    chart.on('datazoom',()=>{window=readWindow(chart)});
    function draw(labels,entry){
      chart.setOption({
        animation:false,xAxis:{type:'category',data:labels},yAxis:{},
        dataZoom:watchZoom(labels,window),
        series:[{type:'line',data:labels.map((_,i)=>i),
          markPoint:{data:entry?[{coord:[entry,entry]}]:[]}}]
      },true);
    }
    draw(times);
    assert.deepEqual(readWindow(chart),[times[0],times[55]]);
    const step=delta=>stepWatchWindow(chart,times,window,delta);
    step(-1);
    assert.deepEqual(window,[times[0],times[55]]);
    step(1);step(1);step(-1);
    assert.deepEqual(window,[times[1],times[56]]);
    chart.dispatchAction({type:'dataZoom',dataZoomIndex:0,startValue:149,endValue:168});
    step(1);step(1);
    assert.deepEqual(window,[times[150],times[169]]);
    chart.dispatchAction({type:'dataZoom',dataZoomIndex:1,start:40,end:60});
    const dragged=readWindow(chart);
    assert.deepEqual(dragged,[times[68],times[101]]);
    draw(times,99);
    assert.deepEqual(readWindow(chart),dragged);
    draw(['2026-08-31',...times,'2026-10-01'],100);
    assert.deepEqual(readWindow(chart),dragged);
  }finally{chart.dispose()}
});

test('normal replay starts at latest and jumps to either edge at the current zoom',()=>{
  assert.deepEqual(initialWindow(times,null,false,true),[times[114],times[169]]);
  assert.deepEqual(initialWindow(times.slice(0,8),null,false,true),[times[0],times[7]]);
  const moves=[];
  const chart={dispatchAction:({startValue,endValue})=>moves.push([startValue,endValue])};
  jumpWatchWindow(chart,times,[times[80],times[112]],true);
  jumpWatchWindow(chart,times,[times[0],times[32]],false);
  assert.deepEqual(moves,[[0,32],[137,169]]);
});
