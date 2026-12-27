import React, { useMemo } from 'react';
import ReactECharts from '../../components/RegisteredChart';
import { useTheme } from '../../context/ThemeContext';
import { getChartPalette } from '../../utils/chartTheme';

const lines = [['ma20','#e19b26'],['ma55','#538bfc'],['ma144','#aa72db']];
const fmt = v => Number(v.toFixed(3));

function options(rows, dates, dark, boundary) {
  const p = getChartPalette(dark);
  const labels = rows.map((_, i) => dates?.[i] || ('第 ' + (i+1) + ' 根'));
  const grids = [{top:10,height:'61%'},{top:'71%',height:'20%'}];
  const axis = { type:'category', data:labels, axisLabel:{show:false}, axisTick:{show:false},
    axisLine:{lineStyle:{color:p.axisLine}} };
  return {
    animation:false,
    grid:grids.map(g=>({...g,left:6,right:64})),
    axisPointer:{link:[{xAxisIndex:'all'}]},
    tooltip:{trigger:'axis',confine:true,backgroundColor:p.tooltipBg,borderColor:p.tooltipBorder,
      textStyle:{color:p.tooltipText},axisPointer:{type:'cross'},
      formatter:items=>{
        const i=items[0]?.dataIndex, r=rows[i];
        if(!r) return '';
        return [labels[i], '开 '+r.Open+'　高 '+r.High,'低 '+r.Low+'　收 '+r.Close,
          ...lines.map(([key])=>key.toUpperCase()+'　'+fmt(r[key])),
          'DIF '+fmt(r.dif)+'　DEA '+fmt(r.dea),'柱 '+fmt(r.hist)+'　持仓变化 '+r.oiChange,
          'ATR(14) '+(items.find(s=>s.seriesId==='wilder-atr')?.data ?? '—')].join('<br/>');
      }},
    xAxis:[axis,{...axis,gridIndex:1,axisLabel:{show:true,color:p.text,hideOverlap:true,showMinLabel:false,
      formatter:s=>s.length===16?s.slice(5):s}}],
    yAxis:grids.map((_,i)=>({scale:true,position:'right',gridIndex:i,splitNumber:i?2:5,
      axisLabel:{color:p.text},splitLine:{lineStyle:{color:p.splitLine}}})),
    dataZoom:[{type:'inside',xAxisIndex:[0,1],filterMode:'filter',minValueSpan:12}],
    series:[
      {name:'K线',type:'candlestick',data:rows.map(r=>[r.Open,r.Close,r.Low,r.High]),
        itemStyle:{color:p.up,color0:p.down,borderColor:p.up,borderColor0:p.down},
        markArea:boundary?{silent:true,itemStyle:{color:p.brandAreaStart},
          data:[[{xAxis:labels[boundary-1]},{xAxis:labels.at(-1)}]]}:undefined},
      ...lines.map(([key,color])=>({type:'line',name:key,data:rows.map(r=>r[key]),showSymbol:false,lineStyle:{color,width:1.5}})),
      {type:'bar',xAxisIndex:1,yAxisIndex:1,data:rows.map(r=>({value:r.hist,itemStyle:{color:r.hist>=0?p.up:p.down}}))},
      ...['dif','dea'].map((key,i)=>({type:'line',showSymbol:false,xAxisIndex:1,yAxisIndex:1,
        data:rows.map(r=>r[key]),lineStyle:{width:1.2,color:lines[i][1]}}))
    ]
  };
}

export default function CandlePanel({item, daily=false}) {
  const {isDark}=useTheme();
  const past=daily?item.daily:item.hour;
  const r=past.at(-1);
  const dates=daily?item.dailyDates:item.dates;
  const option=useMemo(()=>options(daily?past:past.concat(item.future||[]),dates,isDark,
    !daily && item.future ? past.length : 0),[past,dates,daily,item.future,isDark]);
  return <section className="blind-box">
    <div className="blind-row"><strong>{daily?'日线':'60 分钟'}</strong>
      <small>{daily?'仅看决策前已收盘日线':item.future?'阴影为后 6 根':'北京时间 · 日期隐藏'}</small></div>
    <div className="blind-numbers">开 {r.Open}&emsp;高 {r.High}&emsp;低 {r.Low}&emsp;收 {r.Close}&emsp;增仓 {r.oiChange}</div>
    <div className="blind-row">{lines.map(([k,c])=><span key={k} style={{color:c}}>{k.toUpperCase()} {fmt(r[k])}</span>)}</div>
    <ReactECharts option={option} notMerge style={{height:320}}/>
    <small>MACD 柱&emsp;{past.slice(-3).map(v=>fmt(v.hist)).join(' → ')}&emsp;·&emsp;DIF {fmt(r.dif)}&emsp;DEA {fmt(r.dea)}</small>
  </section>;
}
