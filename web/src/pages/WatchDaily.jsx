import React,{forwardRef,useImperativeHandle,useState} from 'react';
import {Card,Tag,Typography} from 'antd';
import ThemedChart from '../components/ThemedChart';
import {useTheme} from '../context/ThemeContext';
import {getChartPalette} from '../utils/chartTheme';
import {watchDaily} from '../utils/watchDaily';
import {initialWindow} from '../utils/watchViewport';

export default forwardRef(function WatchDaily({info,entry,initialTime},ref){
  const {isDark}=useTheme();
  const colors=getChartPalette(isDark);
  const [cursor,setCursor]=useState(()=>({
    time:initialTime??initialWindow(info.bars.map(b=>b[0]),entry)[1],atOpen:!!entry
  }));
  useImperativeHandle(ref,()=>({observe(time,atOpen=false){
    setCursor(old=>old.time===time&&old.atOpen===atOpen?old:{time,atOpen});
  }}),[]);
  const daily=watchDaily(info,cursor.time,cursor.atOpen);
  if(!daily)return <Card size="small">当前时段暂缺日线数据</Card>;
  const {dates,candles,ma,dif,dea,hist,asOf}=daily;
  const line=(name,data,color,axis=0)=>({name,type:'line',data,showSymbol:false,
    xAxisIndex:axis,yAxisIndex:axis,color,lineStyle:{width:1.3}});
  const opt={
    animation:false,legend:{type:'scroll',top:0,itemWidth:13,itemHeight:9,textStyle:{fontSize:11}},
    grid:[{top:36,left:8,right:56},{left:8,right:56,bottom:24}],
    tooltip:{trigger:'axis',confine:true,axisPointer:{type:'cross'},formatter:items=>{
      const i=items[0]?.dataIndex;
      if(!candles[i])return '';
      const [o,c,l,h]=candles[i];
      return [dates[i],'开 '+o+'　收 '+c,'高 '+h+'　低 '+l,...items.filter(x=>typeof x.value==='number')
        .map(x=>x.seriesName+' '+x.value.toFixed(2))].join('<br/>');
    }},
    xAxis:[0,1].map(gridIndex=>({type:'category',gridIndex,data:dates,
      axisLabel:{show:gridIndex===1,formatter:v=>v.slice(5),hideOverlap:true,fontSize:10}})),
    yAxis:[0,1].map(gridIndex=>({type:'value',gridIndex,scale:true,position:'right',splitNumber:gridIndex?2:4,
      axisLabel:{fontSize:10},name:gridIndex?'MACD':'',nameTextStyle:{fontSize:10,align:'right'}})),
    dataZoom:[{type:'inside',startValue:Math.max(0,dates.length-56),endValue:dates.length-1}],
    series:[
      {type:'candlestick',name:'日线',data:candles,itemStyle:{color:colors.up,color0:colors.down,
        borderColor:colors.up,borderColor0:colors.down}},
      ...[20,55,144].map((n,i)=>line('MA'+n,ma(n),['#df9130',colors.brand,'#9975cf'][i])),
      {type:'bar',name:'MACD',data:hist,xAxisIndex:1,yAxisIndex:1,
        itemStyle:{color:p=>p.value>=0?colors.up:colors.down}},
      line('DIF',dif,colors.brand,1),line('DEA',dea,'#df9130',1)
    ]
  };
  return <Card size="small" style={{marginBottom:12}} title={'日线 · '+dates.at(-1)} extra={<Tag>只读</Tag>}>
    <ThemedChart option={opt} height={315}/>
    <Typography.Text type="secondary" style={{fontSize:12}}>
      截至 {asOf} {cursor.atOpen?'开盘':'收盘'} · 夜盘归入下一交易日
    </Typography.Text>
  </Card>;
});
