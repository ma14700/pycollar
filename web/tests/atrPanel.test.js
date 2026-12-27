import test from 'node:test';
import assert from 'node:assert/strict';
import { wilderAtr, withAtrPanel } from '../src/utils/atrPanel.js';

test('Wilder includes gaps, seeds from N ranges and restarts after invalid data', () => {
  const bars = [[10,11,9,11], [14,15,14,15], [13,12,12,13], [12,12,12,12]];
  assert.deepEqual(wilderAtr([...bars, null, ...bars], 2),
    [null,3,3,1.5,null,null,3,3,1.5]);
  assert.deepEqual(wilderAtr(bars, 1), [2,4,3,0]);
});

test('ATR preserves saved warmup, axis indices, zoom and original option', () => {
  const option = { grid: [{}, {}, {}], xAxis: [0,1,2].map(gridIndex => ({ gridIndex, data: ['a','b'] })),
    yAxis: [{},{},{}], dataZoom: [{type:'inside',start:40},{type:'slider'}],
    series:[{type:'candlestick',data:[[1,2,1,2],[2,3,2,3]]}] };
  const result = withAtrPanel(option, { period: 21, values: [5,6] });
  assert.equal(result.series.at(-1).name, 'ATR(21)');
  assert.deepEqual(result.series.at(-1).data, [5,6]);
  assert.equal(result.xAxis[3].gridIndex, 3);
  assert.equal(result.dataZoom[0].start, 40);
  for (const z of result.dataZoom) assert.deepEqual(z.xAxisIndex, [0,1,2,3]);
  assert.equal(option.grid.length, 3);
  assert.equal(withAtrPanel(result), result);
  const other = { series: [{ type:'pie' }] };
  assert.equal(withAtrPanel(other), other);
});

test('bottom trade markers stay aligned with candles after zoom and leave ATR independent',async()=>{
  const echarts=await import('echarts');
  const chart=echarts.init(null,null,{renderer:'svg',ssr:true,width:900,height:600});
  try{
    const times=['a','b','c','d'];
    chart.setOption(withAtrPanel({animation:false,grid:[{top:60},{bottom:67}],
      xAxis:[0,1].map(gridIndex=>({gridIndex,type:'category',data:times})),
      yAxis:[{scale:true},{gridIndex:1},{gridIndex:0,show:false,min:0,max:1}],
      dataZoom:[{type:'inside'}],series:[
        {type:'candlestick',data:times.map(()=>[10,11,9,12])},
        {type:'scatter',yAxisIndex:2,data:[{value:[2,0],symbolOffset:[0,-11],label:{show:true,formatter:'ENTRY'}}]}
      ]},{values:[4,5,6,7]}));
    assert.equal(chart.getOption().series.at(-1).yAxisIndex,3);
    for(const startValue of [0,1]){
      chart.dispatchAction({type:'dataZoom',dataZoomIndex:0,startValue,endValue:3});
      assert.match(chart.renderToSVGString(),/ENTRY/);
      const [x,y]=chart.convertToPixel({seriesIndex:1},[2,0]);
      assert.equal(x,chart.convertToPixel({seriesIndex:0},[2,9])[0]);
      assert.equal(y,288);
    }
  }finally{chart.dispose()}
});
