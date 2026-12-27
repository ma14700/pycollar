import test from 'node:test';
import assert from 'node:assert/strict';
import * as echarts from 'echarts';
import {initialWindow, readWindow, refreshedWindow, watchZoom} from '../src/utils/watchViewport.js';

const times=Array.from({length:170},(_,i)=>new Date(Date.UTC(2026,8,1,i)).toISOString());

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
    chart.dispatchAction({type:'dataZoom',dataZoomIndex:1,start:40,end:60});
    const dragged=readWindow(chart);
    assert.deepEqual(dragged,[times[68],times[101]]);
    draw(times,99);
    assert.deepEqual(readWindow(chart),dragged);
    draw(['2026-08-31',...times,'2026-10-01'],100);
    assert.deepEqual(readWindow(chart),dragged);
  }finally{chart.dispose()}
});
