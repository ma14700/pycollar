import {candleRange} from '../../utils/replayDaily.js';
import {simulationActionLabel} from '../../utils/simulatedTrading.js';

const pointText = new Intl.NumberFormat('zh-CN',{maximumFractionDigits:8}).format;
export const defaultReplayLegend={DKX:false};
export const replayAverages=[
    {name:'MA20',key:'ma20',period:20,color:'#e5a637'},
    {name:'MA55',key:'ma55',period:55,color:'#6c86df'},
    {name:'MA144',key:'ma144',period:144,color:'#bf5f9c'},
];
const dailyMa144WarmupName='MA144 预热';

function replayLegend(candleName,selection,style) {
    return {type:'scroll',data:[candleName,'DKX',...replayAverages.map(average=>average.name),'DIF','DEA','MACD'],
        selected:{...selection,MADKX:!!selection.DKX},...style};
}

function replayDkxSeries({dkx,madkx},end) {
    return [
        {name:'DKX',type:'line',data:dkx.slice(0,end),showSymbol:false,
            lineStyle:{width:1.5,color:'#9333ea'},itemStyle:{color:'#9333ea'}},
        {name:'MADKX',type:'line',data:madkx.slice(0,end),showSymbol:false,
            lineStyle:{width:1.4,type:'dashed',color:'#0891b2'},itemStyle:{color:'#0891b2'}},
    ];
}

function replayAverageSeries({name,color},data,width,showFirstSample=false) {
    return {name,type:'line',data,showSymbol:showFirstSample && data.at(-1)!=null && data.at(-2)==null,
        symbol:'circle',symbolSize:5,lineStyle:{width,color},itemStyle:{color}};
}

function replayCandleTooltip(dates,ohlc) {
    return {trigger:'axis',axisPointer:{type:'cross'},confine:true,formatter(items){
        if (!Array.isArray(items)) return items?.name || '';
        const index=items[0]?.dataIndex;
        const bar=ohlc[index];
        if (!bar) return '';
        const [open,close,low,high]=bar;
        const indicators=items.filter(item=>item.seriesType!=='candlestick' && Number.isFinite(item.value))
            .map(item=>`${item.marker} ${item.seriesName}：${pointText(item.value)}`);
        return [dates[index],`开盘：${pointText(open)}　收盘：${pointText(close)}`,
            `最高：${pointText(high)}　最低：${pointText(low)}`,
            `<strong>振幅：${pointText(candleRange(bar))} 点</strong>`,...indicators].join('<br/>');
    }};
}

export function chartOption(data, cursor, orders, stopPrice, dkx, ma144, legend) {
    const end=cursor+1, dates=data.dates.slice(0,end), ohlc=data.ohlc.slice(0,end);
    const averages={ma20:data.ma20,ma55:data.ma55,ma144};
    const dif=data.dif.slice(0,end), dea=data.dea.slice(0,end), macd=data.macd.slice(0,end);
    const marks=orders.filter(order=>order.date<=data.dates[cursor]).map(order=>({name:simulationActionLabel(order),
        coord:[order.date,order.price],value:order.stopPrice!=null?'止损':order.action,
        itemStyle:{color:order.stopPrice!=null?'#b45309':order.action.includes('多')?'#e45360':'#24a388'}}));
    const stopLine=stopPrice==null?undefined:{silent:true,symbol:'none',data:[{yAxis:stopPrice}],
        lineStyle:{type:'dashed',color:'#b45309'},label:{position:'insideEndTop',formatter:'止损 {c}'}};
    return {animation:false,backgroundColor:'transparent',legend:replayLegend('K线',legend,{top:4,textStyle:{color:'#62738b'}}),
        tooltip:replayCandleTooltip(dates,ohlc),axisPointer:{link:[{xAxisIndex:'all'}]},
        grid:[{left:62,right:26,top:45,height:'66%'},{left:62,right:26,top:'76%',height:'12%'}],
        xAxis:[{type:'category',data:dates,scale:true,axisLabel:{show:false},axisLine:{lineStyle:{color:'#d5dfed'}}},
               {type:'category',gridIndex:1,data:dates,scale:true,axisLabel:{hideOverlap:true,formatter:value=>value.slice(5,16)},axisLine:{lineStyle:{color:'#d5dfed'}}}],
        yAxis:[{scale:true,splitLine:{lineStyle:{color:'#edf1f7'}}},{gridIndex:1,scale:true,splitNumber:2,splitLine:{lineStyle:{color:'#edf1f7'}}}],
        dataZoom:[{type:'inside',xAxisIndex:[0,1],startValue:Math.max(0,end-120),endValue:end-1},{type:'slider',xAxisIndex:[0,1],bottom:0,height:20,startValue:Math.max(0,end-120),endValue:end-1}],
        series:[{name:'K线',type:'candlestick',data:ohlc,itemStyle:{color:'#e85864',color0:'#23a589',borderColor:'#e85864',borderColor0:'#23a589'},markPoint:{symbolSize:42,data:marks},markLine:stopLine},
            ...replayAverages.map(average=>replayAverageSeries(average,averages[average.key].slice(0,end),1.5)),
            ...replayDkxSeries(dkx,end),
            {name:'MACD',type:'bar',xAxisIndex:1,yAxisIndex:1,data:macd.map(value=>({value,itemStyle:{color:value>=0?'#e85864':'#23a589'}}))},
            {name:'DIF',type:'line',xAxisIndex:1,yAxisIndex:1,data:dif,showSymbol:false,lineStyle:{width:1.3,color:'#e5a637'},itemStyle:{color:'#e5a637'}},
            {name:'DEA',type:'line',xAxisIndex:1,yAxisIndex:1,data:dea,showSymbol:false,lineStyle:{width:1.3,color:'#6c86df'},itemStyle:{color:'#6c86df'}}]};
}

export function synchronizedChartOption(data,candleName,legend,daily) {
    const end=data.dates.length, start=Math.max(0,end-45);
    const selection={...legend,[dailyMa144WarmupName]:legend.MA144!==false};
    const averages=replayAverages.flatMap(average=>{
        const values=data[average.key];
        if (!daily || average.key!=='ma144') return [replayAverageSeries(average,values,1.5,true)];
        const firstComplete=average.period-1;
        // Share the first full-window value so the dashed and solid segments meet.
        const partial=values.map((value,index)=>index<=firstComplete?value:null);
        const complete=values.map((value,index)=>index>=firstComplete?value:null);
        const warmup=replayAverageSeries({...average,name:dailyMa144WarmupName},partial,1.5,true);
        warmup.lineStyle.type='dashed';
        return [warmup,replayAverageSeries(average,complete,1.5,true)];
    });
    return {animation:false,legend:replayLegend(candleName,selection,{
        data:[candleName,'DKX','DIF','DEA','MACD'],top:0,textStyle:{fontSize:10,color:'#72839b'},
    }),
        tooltip:replayCandleTooltip(data.dates,data.ohlc),axisPointer:{link:[{xAxisIndex:'all'}]},
        grid:[{left:44,right:14,top:35,height:'52%'},{left:44,right:14,top:'70%',height:'19%'}],
        xAxis:[{type:'category',data:data.dates,axisLabel:{show:false},axisLine:{lineStyle:{color:'#d9e2ee'}}},
            {type:'category',gridIndex:1,data:data.dates,axisLabel:{hideOverlap:true,fontSize:9,formatter:value=>value.slice(5,16)},axisLine:{lineStyle:{color:'#d9e2ee'}}}],
        yAxis:[{scale:true,axisLabel:{fontSize:9},splitLine:{lineStyle:{color:'#edf1f7'}}},
            {gridIndex:1,scale:true,splitNumber:2,axisLabel:{fontSize:9},splitLine:{lineStyle:{color:'#edf1f7'}}}],
        dataZoom:[{type:'inside',xAxisIndex:[0,1],startValue:start,endValue:end-1}],
        series:[{name:candleName,type:'candlestick',data:data.ohlc,itemStyle:{color:'#e85864',color0:'#23a589',borderColor:'#e85864',borderColor0:'#23a589'}},
            ...averages,
            ...replayDkxSeries(data,end),
            {name:'MACD',type:'bar',xAxisIndex:1,yAxisIndex:1,data:data.macd.map(value=>({value,itemStyle:{color:value>=0?'#e85864':'#23a589'}}))},
            {name:'DIF',type:'line',xAxisIndex:1,yAxisIndex:1,data:data.dif,showSymbol:false,lineStyle:{width:1,color:'#e5a637'},itemStyle:{color:'#e5a637'}},
            {name:'DEA',type:'line',xAxisIndex:1,yAxisIndex:1,data:data.dea,showSymbol:false,lineStyle:{width:1,color:'#6c86df'},itemStyle:{color:'#6c86df'}}]};
}
