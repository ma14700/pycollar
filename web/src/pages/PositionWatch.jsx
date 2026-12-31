import React, { useEffect, useState } from 'react';
import { Alert, AutoComplete, Button, Card, Col, DatePicker, Empty, Form, Input, InputNumber, Modal, message,
  Popconfirm, Row, Segmented, Select, Space, Statistic, Switch, Table, Tag, Typography } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import api from '../utils/api';
import PracticeBook from './PracticeBook';
import WatchSession from './WatchSession';
import HoldingsModal from './HoldingsModal';
import HoldingSync from './HoldingSync';
import {loadHoldings} from '../utils/holdingRows';
import {refreshHolding} from '../utils/holdingApi';
import {sessionTrade,addTrade} from '../utils/watchSession';
import {practiceError} from '../utils/practiceError';
import WatchDaily from './WatchDaily';
import {randomId} from '../utils/randomId';
import ThemedChart from '../components/ThemedChart';
import { jumpWatchWindow, initialWindow, readWindow, refreshedWindow, watchZoom, watchKeyStep, stepWatchWindow, tradeWindow } from '../utils/watchViewport';
import {watchMarkers} from '../utils/watchMarkers';
import { getChartPalette } from '../utils/chartTheme';
import { useTheme } from '../context/ThemeContext';

import {storage} from '../utils/holdingSync';
const format = 'YYYY-MM-DD HH:mm';
const fmt = n => n == null ? '—' : Number(n.toFixed(2)).toLocaleString('zh-CN', {useGrouping:false});
const providers = [{value:'tqsdk',label:'天勤'}, {value:'gm',label:'掘金'}, {value:'tdx',label:'通达信'}];
const watchStrategies = [
  {value:'C1+',label:'C1+ · 双重保护 · 3% 启动 · 1.2%'},
  {value:'C2+',label:'C2+ · 双重保护 · 3% 启动 · 1.4%'},
  {value:'C-ATR均衡',label:'C-ATR 均衡版 · 1 / 2 / 5 / 1.5 ATR'},
  {value:'C1',label:'C1 · 3% 启动 · 含跳空 1.2%'},
  {value:'C2',label:'C2 · 3% 启动 · 含跳空 1.4%'},
  {value:'C',label:'C 旧版 · 5% 启动 · 含跳空 1.5%'},
  {value:'A',label:'A 不重入 · 5% 启动 · 含跳空 1.5%'}
];
const canReenter = strategy => ['C','C1','C1+','C2','C2+','C-ATR均衡'].includes(strategy);
const defaults = {provider:'tqsdk',product:'JM0',strategy:'C1+',lots:1,tick:0.5,side:1,reentered:false};
const fallback = ['JM0','FU0','A0','MA0','SH0','AG0','P0','M0'].map(code=>({code,name:code}));
const title = p => [p.symbol,p.side===1?'多':'空',p.lots+'手',p.strategy+'版',p.entry_time].join(' · ');

const reasonProps={placeholder:'例如 60 分钟金叉，回踩 MA20 后收阳',maxLength:500,showCount:true,autoSize:{minRows:2,maxRows:5}};
function Editor({value, save, cancel}) {
  const [form] = Form.useForm();
  const product = Form.useWatch('product',form);
  const provider = Form.useWatch('provider',form);
  const strategy = Form.useWatch('strategy',form);
  const [symbols,setSymbols] = useState(fallback);
  const [contracts,setContracts] = useState([]);
  useEffect(()=>{
    api.get('/api/symbols?market_type=futures').then(r=>setSymbols(r.data.futures)).catch(()=>{});
  },[]);
  useEffect(()=>{
    if (!product || !provider) return;
    const controller=new AbortController();
    setContracts([]);
    api.get('/api/futures/contracts',{params:{symbol:product,data_provider:provider},signal:controller.signal})
      .then(r=>setContracts(r.data.contracts.map(c=>({value:c.value,label:c.label})))).catch(()=>{});
    return ()=>controller.abort();
  },[product,provider]);
  return <Modal open title={value.id==='manual'?'添加持仓':'编辑持仓'} onCancel={cancel} onOk={()=>form.submit()} okText="保存并跟踪" cancelText="取消">
    <Form form={form} layout="vertical" initialValues={value.id?{...value,entry_time:value.entry_time?dayjs(value.entry_time):undefined}:defaults}
      onFinish={v=>save({...v,id:value.id||String(Date.now()),entry_time:v.entry_time.format(format),
        symbol:v.product.slice(0,-1)+v.month,reentered:canReenter(v.strategy)&&!!v.reentered})}>
      <Row gutter={12}>
        <Col span={12}><Form.Item name="product" label="品种" required>
          <Select showSearch optionFilterProp="label" options={symbols.map(s=>({value:s.code,label:s.name}))}
            onChange={p=>form.setFieldsValue({month:undefined,tick:({JM0:0.5,P0:2})[p]??1})}/></Form.Item></Col>
        <Col span={12}><Form.Item name="provider" label="行情源"><Select options={providers}/></Form.Item></Col>
        <Col span={12}><Form.Item name="month" label="具体合约月份" rules={[{required:true,pattern:/^\d{2}(0[1-9]|1[0-2])$/,message:'请输入四位年月'}]}>
          <AutoComplete placeholder="选择或输入，如 2705" options={contracts} filterOption={(s,o)=>o.value.includes(s)}/></Form.Item></Col>
        <Col span={12}><Form.Item name="tick" label="最小报价单位（请核对）" rules={[{required:true,type:'number',min:0.000001}]}>
          <InputNumber style={{width:'100%'}} min={0.000001}/></Form.Item></Col>
      </Row>
      <Form.Item name="strategy" label="60 分钟分阶段保护">
        <Select options={watchStrategies}/>
      </Form.Item>
      {canReenter(strategy)&&<Form.Item name="reentered" valuePropName="checked" label="这一笔已经是 MA144 重入单"><Switch/></Form.Item>}
      <Form.Item name="entry_time" label="实际成交时间 · 北京时间（夜盘填自然日）" rules={[{required:true,message:'请选择成交时间'}]}>
        <DatePicker showTime={{format:'HH:mm'}} format={format} style={{width:'100%'}}/></Form.Item>
      <Row gutter={10}>
        <Col span={8}><Form.Item name="side" label="方向"><Segmented options={[{label:'多',value:1},{label:'空',value:-1}]}/></Form.Item></Col>
        <Col span={9}><Form.Item name="price" label="实际成交价" rules={[{required:true,type:'number',min:0.000001}]}><InputNumber style={{width:'100%'}}/></Form.Item></Col>
        <Col span={7}><Form.Item name="lots" label="手数" rules={[{required:true,type:'integer',min:1}]}><InputNumber min={1} precision={0} style={{width:'100%'}}/></Form.Item></Col>
      </Row>
      <Form.Item name="entry_reason" label="开仓理由（选填）">
        <Input.TextArea {...reasonProps}/>
      </Form.Item>
      <Typography.Text type="secondary">默认保存到浏览器，可手动同步到项目，不连接交易账户。</Typography.Text>
    </Form>
  </Modal>;
}

function Chart({bars,p,result,pick,dailyRef,reviewRange,live=false,replay=false}) {
  const [atStart,setAtStart]=useState(false);
  const {isDark}=useTheme();
  const colors=getChartPalette(isDark);
  const times=React.useMemo(()=>bars.map(b=>b[0]),[bars]);
  const viewport=React.useRef(null);
  if(!viewport.current)viewport.current=reviewRange||initialWindow(times,p.entry_time,live,replay);
  const previousEnd=React.useRef(times.at(-1));
  const range=refreshedWindow(times,viewport.current,previousEnd.current,p.entry_time,live);
  useEffect(()=>{
    previousEnd.current=times.at(-1);
    if(range!==viewport.current){
      viewport.current=range;
      dailyRef.current?.observe(range[1]);
    }
  },[times,range,dailyRef]);
  const stops=new Map(result?.stops);
  const chartRef=React.useRef(null);
  useEffect(()=>{
    // Native key repeat drives continuous movement. The existing datazoom listener
    // updates the daily chart and viewport without changing the selected fill.
    function onKeyDown(event){
      const step=watchKeyStep(event,!!reviewRange);
      const chart=chartRef.current;
      if(!step||!chart||chart.isDisposed()||(!reviewRange&&document.querySelector('[role="dialog"][aria-modal="true"]')?.getClientRects().length))return;
      event.preventDefault();
      stepWatchWindow(chart,times,viewport.current,step);
    }
    window.addEventListener('keydown',onKeyDown);
    return ()=>window.removeEventListener('keydown',onKeyDown);
  },[times,reviewRange]);
  const markers=watchMarkers(times,result);
  const index=times.findLastIndex(t=>t<=p.entry_time);
  const points=[];
  const entryLabel=p.side===1?'开多':p.side===-1?'开空':'选中';
  const badge=(text,color)=>({show:true,formatter:()=>text,position:'top',distance:2,
    color:'#fff',fontSize:11,backgroundColor:color,padding:[3,5],borderRadius:3});
  if(index>=0) points.push({value:[index,0],symbol:'circle',symbolSize:7,symbolOffset:[0,-5],
    label:badge(entryLabel+' '+p.price,colors.brand),itemStyle:{color:colors.brand}});
  markers.forEach(m=>{
    const exit=m.kind==='exit',minor=m.kind==='move';
    const text=m.kind==='start'?m.label.replace('\n',' · '):exit?m.label:'移损 '+m.price;
    points.push({value:[m.index,0],symbol:exit?'circle':'diamond',symbolSize:minor?6:9,
      symbolOffset:[0,-5],itemStyle:{color:m.color},label:badge(text,m.color)});
  });
  function locate(i){
    const chart=chartRef.current;
    if(!chart||chart.isDisposed())return;
    const start=Math.max(0,Math.min(i-18,times.length-37));
    chart.dispatchAction({type:'dataZoom',dataZoomIndex:0,startValue:start,endValue:Math.min(start+36,times.length-1)});
    chart.dispatchAction({type:'showTip',seriesIndex:0,dataIndex:i});
  }
  const option={
    animation:false,grid:[{top:60,left:12,right:76},{left:12,right:76,bottom:67}],legend:{top:0,type:'scroll'},
    tooltip:{trigger:'axis',confine:true,position:(point,params,dom,rect,size)=>
      [point[0]>size.viewSize[0]/2?8:size.viewSize[0]-size.contentSize[0]-8,8],
      extraCssText:'max-width:360px;white-space:normal;',axisPointer:{type:'cross'},formatter:items=>{
      const b=bars[items[0]?.dataIndex];
      const reasons=markers.filter(m=>m.time===b?.[0]).flatMap(m=>[m.label.replace('\n','<br/>'),...m.details.filter(Boolean)]);
      return b?[b[0],'开 '+b[1]+' 收 '+b[2],'高 '+b[4]+' 低 '+b[3],'MA20 / 55 / 144',b.slice(5,8).join(' / '),'DIF '+b[8]+' DEA '+b[9],'MACD '+b[10]+' ATR14 '+b[11],'当根有效保护价 '+fmt(stops.get(b[0])),...reasons].join('<br/>'):'';
    }},
    dataZoom:watchZoom(times,range),
    xAxis:[0,1].map(gridIndex=>({gridIndex,type:'category',data:times,axisLabel:{show:gridIndex===1,formatter:t=>t.slice(5)}})),
    yAxis:[{type:'value',scale:true,position:'right',boundaryGap:['23%','10%']},
      {gridIndex:1,type:'value',scale:true,position:'right',splitNumber:2,name:'MACD(12,26,9)',nameTextStyle:{align:'right'}},
      {gridIndex:0,type:'value',show:false,min:0,max:1,axisPointer:{show:false}}],
    series:[{name:'60 分钟',type:'candlestick',data:bars.map(b=>b.slice(1,5)),
      itemStyle:{color:colors.up,color0:colors.down,borderColor:colors.up,borderColor0:colors.down},
      markLine:{silent:true,symbol:'none',label:{show:false},data:p.price?[{yAxis:p.price,lineStyle:{color:colors.brand}}]:[]}},
      ...[20,55,144].map((n,i)=>({name:'MA'+n,type:'line',showSymbol:false,data:bars.map(b=>b[i+5]),
        lineStyle:{width:1.3},color:['#df9130',colors.brand,'#9975cf'][i]})),
      {name:'MACD',type:'bar',xAxisIndex:1,yAxisIndex:1,data:bars.map(b=>b[10]),
        itemStyle:{color:({value})=>value>=0?colors.up:colors.down}},
      ...['DIF','DEA'].map((name,i)=>({name,type:'line',xAxisIndex:1,yAxisIndex:1,showSymbol:false,
        data:bars.map(b=>b[8+i]),lineStyle:{width:1.5},color:i?'#df9130':colors.brand})),
      {name:'有效保护价',type:'line',step:'end',showSymbol:false,color:'#099c88',data:times.map(t=>stops.get(t)??null)},
      {type:'scatter',yAxisIndex:2,silent:true,tooltip:{show:false},labelLayout:{moveOverlap:'shiftX'},
        itemStyle:{opacity:1},data:points}]
  };
  const latest=React.useRef();
  latest.current=pick;
  const ready=React.useCallback(instance=>{
    chartRef.current=instance;
    instance.on('datazoom',()=>{
      viewport.current=readWindow(instance);
      if(replay)setAtStart(viewport.current[0]===instance.getOption().xAxis[0].data[0]);
      dailyRef.current?.observe(viewport.current[1]);
    });
    instance.getZr().on('click',e=>{
      const pixel=[e.offsetX,e.offsetY];
      if(instance.containPixel({gridIndex:0},pixel)){
        const i=Math.round(instance.convertFromPixel({gridIndex:0},pixel)[0]);
        latest.current?.(i);
      }
    });
  },[dailyRef,replay]);
  return <>
    {(live||replay)&&<Button size="small" style={{marginBottom:6}} onClick={()=>{
      const chart=chartRef.current;
      if(!chart||chart.isDisposed())return;
      jumpWatchWindow(chart,times,viewport.current,replay&&!atStart);
    }}>{replay&&!atStart?'回到最初 K 线':'回到最新 K 线'}</Button>}
    <ThemedChart option={option} atr={{period:14,values:bars.map(b=>b[11])}} height="clamp(510px,66vh,820px)" onChartReady={ready}/>
    {(reviewRange||markers.length>0||index>=0)&&<Space wrap size={6} style={{marginBlock:8}}>
      <Typography.Text type="secondary">交易过程 · 点击可定位</Typography.Text>
      {index>=0&&<Button size="small" onClick={()=>locate(index)} style={{borderLeft:'4px solid '+colors.brand}}>
        {result?.estimated_fill?'约 '+result.estimated_fill.start.slice(5):p.entry_time.slice(5)} · {entryLabel} {p.price}
      </Button>}
      {reviewRange&&<>
        <Button size="small" onClick={()=>{
          const chart=chartRef.current;
          if(chart&&!chart.isDisposed())chart.dispatchAction({type:'dataZoom',dataZoomIndex:0,
            startValue:times.indexOf(reviewRange[0]),endValue:times.indexOf(reviewRange[1])});
        }}>整笔交易</Button>
        <Button size="small" disabled={index<0} onClick={()=>{
          const chart=chartRef.current;
          if(index<0||!chart||chart.isDisposed())return;
          chart.dispatchAction({type:'dataZoom',dataZoomIndex:0,startValue:Math.max(0,index-55),endValue:index});
          dailyRef.current?.observe(times[index],true);
        }}>回到开仓</Button>
      </>}
      {markers.map(m=><Button size="small" key={m.kind+':'+m.index}
        onClick={()=>locate(m.index)} style={{height:'auto',whiteSpace:'normal',textAlign:'left',color:isDark?undefined:m.color,borderLeft:'4px solid '+m.color}}>
        {(m.kind==='exit'?result.exit.time:m.time).slice(5)} · {m.label.replace('\n',' · ')}
      </Button>)}
    </Space>}
    {markers.length>0&&<div>◆ 触发价用于启动跟踪，绿色阶梯线表示当根有效保护价。移损收盘确认，下根生效。● 表示实际离场时段。</div>}
  </>;
}

function PracticeReview({row}){
  const dailyRef=React.useRef(null);
  const [info,setInfo]=useState(row.snapshot??null);
  const [error,setError]=useState('');
  const [attempt,setAttempt]=useState(0);
  useEffect(()=>{
    if(row.snapshot)return;
    const controller=new AbortController();
    setError('');
    const url=row.book_id?'/api/practice/'+row.book_id+'/trades/'+row.id+'/chart':'/api/strategy/position-chart';
    const params=row.book_id?undefined:{symbol:row.entry.symbol,provider:row.entry.provider,
      entry_time:row.entry.entry_time,saved_until:row.outcome.updated,local_only:true};
    api.get(url,{params,signal:controller.signal,timeout:90000})
      .then(r=>{if(!controller.signal.aborted)setInfo(r.data)})
      .catch(e=>{
        if(!controller.signal.aborted)setError(typeof e.response?.data?.detail==='string'
          ?e.response.data.detail:'读取历史 K 线失败，请检查服务后重试。');
      });
    return ()=>controller.abort();
  },[row,attempt]);
  if(error)return <Alert showIcon type="warning" message={error}
    action={<Button onClick={()=>setAttempt(n=>n+1)}>重试</Button>}/>;
  if(!info)return <Card loading/>;
  if(!info.bars?.length)return <Alert type="warning" message="没有可回看的 K 线"/>;
  const {entry,outcome}=row;
  const range=tradeWindow(info.bars.map(b=>b[0]),entry.entry_time,outcome.exit?.time);
  return <Row gutter={[12,12]} style={{marginBottom:16}}>
    <Col xs={24} lg={16}>
      <Chart bars={info.bars} p={entry} result={outcome} dailyRef={dailyRef} reviewRange={range}
        pick={i=>{if(info.bars[i])dailyRef.current?.observe(info.bars[i][0])}}/>
      <Typography.Text type="secondary">只读回看 · ← → 逐根移动，点击 K 线同步日线。行情截至 {info.updated}，不新增交易。</Typography.Text>
    </Col>
    <Col xs={24} lg={8}>
      <WatchDaily ref={dailyRef} info={info} initialTime={range[1]}/>
      <Card size="small" title="保护价路径">
        {outcome.events.filter(e=>e.action==='开仓 · 初始止损'||e.action.includes('双重保护生效')||e.action.includes('下根生效')).map(e=>
          <div key={e.time+e.action}>{e.time.slice(5)} · {e.action.split(' · ')[0]} <b>{e.price}</b></div>)}
      </Card>
    </Col>
  </Row>;
}

function Result({data,p}){
  const exit=data.exit;
  const active=data.stop!=null;
  const amount=x=>fmt((x-p.price)*p.side*p.lots*data.multiplier);
  const moving=data.reason==='结构止盈';
  const protection=data.last_protection??data.stop??data.stops.at(-1)?.[1];
  const trailLabel=data.trail_label??data.trail_activate_pct+'%';
  const bigLabel=data.big_label??data.big_candle_pct+'%';
  const started=data.best>=p.price*(data.trail_activate_pct/100);
  const steps=data.events.filter(e=>e.action.includes('下根生效')||e.action==='开仓 · 初始止损'||e.action.includes('双重保护生效'));
  return <>
    {['C1+','C2+'].includes(p.strategy)&&<Alert type="info" showIcon message={p.strategy+(data.dual?' 双重保护 · '+(data.dual.active?'虚拟单更紧':'原单优先'):' · 原单保护')}
      description={data.dual?(data.dual.signal_bar?data.dual.signal_bar+' 起的 K 线于 '+data.dual.time+' 收盘确认，按收盘价虚拟开仓 ':data.dual.time+' 虚拟开仓 ')+fmt(data.dual.entry)+'，原单保护 '+fmt(data.dual.actual)+'，虚拟保护 '+fmt(data.dual.virtual)+'。未加仓。':'持仓后若出现同向 MA20/55 新交叉，按确认 K 线收盘价虚拟开仓，下根起检查保护，只收紧，不加仓。'}/>}
    {data.estimated_fill&&<Alert showIcon type="info"
      message={`估算成交区间 ${data.estimated_fill.start.slice(11)}–${data.estimated_fill.end.slice(11)} · 已按此跟踪`}
      description={`所选小时内首次出现 ${p.price}。该段只计算成交价至收盘价的变化，无法判断影线先后。可编辑记录填写实际成交分钟。`}/>}
    <Alert showIcon type={exit?'warning':active?'success':'info'}
      message={exit?'模拟已离场 · '+exit.reason:active?'仍持有 · '+data.reason:'待下一根开盘离场'}
      description={exit?exit.time+' 参考平仓价 '+exit.price+' '+amount(exit.price)+' 元':active?'触及有效保护价离场，反叉收盘确认后下根反手。':data.status}/>
    <Row gutter={[10,12]} style={{marginTop:12}}>
      {[[exit?'最后保护价':'有效止损价',protection],
        ['移动止盈价',moving?protection:started?'等待收紧':'未启动'],
        ['初始止损',data.initial],['信号 ATR14',fmt(data.atr)],[(data.guard_label??'2%')+' 保本触发',data.guard],[trailLabel+' 跟踪触发价（非止损价）',data.trail],
        ...(data.big_candle_pct!=null&&data.trail_activate_pct!==5?[['5% 参考价（不触发）',data.reference5]]:[]),
        ['大K线门槛（含跳空）',bigLabel],['最高浮盈幅度（已确认）',fmt(data.best/p.price*100)+'%'],
        ['最近5分钟收盘',data.last],[exit?'参考盈亏（元）':'参考浮盈亏（元）',amount(exit?.price??data.last)]].map(([label,x])=>
        <Col span={12} key={label}><Statistic title={label} value={x??'—'} groupSeparator="" valueStyle={{fontSize:19}}/></Col>)}
    </Row>
    <Typography.Paragraph type="secondary" style={{marginTop:12,marginBottom:0}}>
      {exit&&<>{data.status}<br/></>}
      {started
        ? '已达'+trailLabel+'，按前收至本收同向变动 ≥ '+bigLabel+' 推进保护（含跳空）。'
        : trailLabel+' 是启动门槛，无固定止盈价。'}
    </Typography.Paragraph>
    <div style={{marginTop:10}}>保护价路径 <strong>{steps.map(e=>fmt(e.price)).join(' → ')}</strong></div>
    {steps.length>1&&<Typography.Text type="secondary">{steps.at(-1).detail}</Typography.Text>}
    <div><a href="#watch-history">查看逐次调整和离场依据 ↓</a></div>
  </>;
}

function Tracker({config,record,save,practice,book,saving,setSaving,remember,live,addPosition,marketRevision}){
  const opening=React.useRef(null);
  useEffect(()=>()=>{if(opening.current)setSaving(false)},[setSaving]);
  const trackingId=React.useRef(null);
  const [p,setP]=useState(record||config);
  const [saved,setSaved]=useState(null);
  const [pending,setPending]=useState(null);

  const [info,setInfo]=useState(null);
  const bars=info?.bars;
  const [replaying,setReplaying]=useState(false);
  const [replayError,setReplayError]=useState('');
  const [data,setData]=useState(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [refresh,setRefresh]=useState(0);
  const [auto,setAuto]=useState(true);
  const manual=React.useRef(false);
  const dailyRef=React.useRef(null);
  const symbol=config.symbol;
  const side=p.side;
  const [reason,setReason]=useState(record?.entry_reason??'');
  const order=side&&!practice?p:null;
  useEffect(()=>{
    const controller=new AbortController();
    let timer;
    const {signal}=controller;
    async function chart(local_only){
      const {data}=await api.get('/api/strategy/position-chart',{
        signal,timeout:90000,params:{symbol,provider:config.provider,local_only,live}
      });
      if(data&&!signal.aborted)setInfo({...data,local_only});
      return data;
    }
    async function load(){
      setBusy(true);setError('');
      try{
        const force=manual.current;
        manual.current=false;
        const local=!force&&await chart(true).catch(()=>null);
        if(!signal.aborted&&!local?.current)await chart(false);
      }catch(e){
        if(signal.aborted)return;
        const msg=e.response?.data?.detail;
        setError(typeof msg==='string'?msg:'行情更新失败，请核对合约或切换行情源');
      }finally{
        if(!signal.aborted){
          setBusy(false);
          if(auto)timer=setTimeout(()=>setRefresh(n=>n+1),60000);
        }
      }
    }
    load();
    return ()=>{controller.abort();clearTimeout(timer)};
  },[symbol,config.provider,refresh,auto,live,marketRevision]);

  useEffect(()=>{
    if(practice)return;
    setReplayError('');
    if(!order||!info){setReplaying(false);return}
    const controller=new AbortController();
    const {signal}=controller;
    setReplaying(true);
    async function replay(){
      try{
        const local_only=order.entry_time>=info.bars[0][0];
        const {data:result}=await api.post('/api/strategy/position-watch',{...order,local_only,live},{signal,timeout:90000});
        if(!signal.aborted){
          if(result.trail_activate_pct==null)throw new Error('old-api');
          setData(result);
          if(opening.current===order){
            remember({...order,id:trackingId.current},result,info);
          }
        }
      }catch(e){
        if(signal.aborted)return;
        const msg=e.response?.data?.detail;
        setReplayError(e.message==='old-api'||(Array.isArray(msg)&&msg.some(x=>x.loc?.includes('strategy')))
          ?'当前后端不支持此策略版本，请使用已更新的持仓跟踪服务。':typeof msg==='string'?msg:'持仓回放失败，请核对合约和开仓时间');
        setData(null);
      }finally{
        if(!signal.aborted){
          setReplaying(false);
          if(opening.current===order){opening.current=null;setSaving(false)}
        }
      }
    }
    replay();
    return ()=>controller.abort();
  },[order,info,practice,remember,setSaving,live]);
  async function enter(s,retry){
    if(saving)return;
    if(live){
      try{
        save({...p,entry_reason:reason.trim(),side:s,id:randomId()});
      }catch{
        setReplayError('持仓未保存，请检查浏览器本地存储空间。');
      }
      return;
    }
    setData(null);setReplayError('');
    if(!practice){
      trackingId.current=randomId();
      opening.current={...p,entry_reason:reason.trim(),side:s,id:undefined};
      setSaving(true);setP(opening.current);return;
    }
    const request=retry||{...p,side:s,request_id:randomId()};
    setSaving(true);
    try{
      const {data:row}=await api.post('/api/practice/'+book.id+'/trades',request,{timeout:90000});
      remember({...p,side:s,id:request.request_id},row.outcome,info,book);
      setP({...p,side:s});setSaved(row);setData(row.outcome);setPending(null);
    }catch(e){
      if(!e.response||e.response.status>=500)setPending(request);
      setReplayError(practiceError(e));
    }finally{setSaving(false)}
  }
  function change(values){
    if(saving||pending)return;
    setSaved(null);
    setReplayError('');setData(null);
    setP(old=>({...old,...values,side:null}));
  }
  function pick(i){
    const b=bars[i];
    if(b&&!saving&&!pending){
      if(side)setReason('');
      if(live){
        dailyRef.current?.observe(b[0]);
        change({entry_time:b[0],price:b[1],id:undefined,reentered:false,...(side?{lots:1,strategy:defaults.strategy,entry_reason:''}:{})});
        return;
      }
      dailyRef.current?.observe(b[0],true);
      change({entry_time:b[0],price:b[1],id:undefined,reentered:false,...(side?{entry_reason:''}:{})});
    }
  }
  const valid=!!info&&!saving&&!!p.entry_time&&p.price>0&&p.lots>=1&&p.tick>0&&(!practice||!!book&&!saved&&!pending);
  return <>
    <Space wrap style={{marginBottom:10}}>
      <Tag color="blue">{symbol} · 60 分钟</Tag>
      {live&&info?.updated>info?.confirmed&&<Tag color="gold">最新小时线未收盘</Tag>}
      <Button size="small" icon={<ReloadOutlined/>} loading={busy} onClick={()=>{manual.current=true;setRefresh(n=>n+1)}}>刷新</Button>
      <Switch size="small" checked={auto} onChange={setAuto}/>每分钟刷新
      <Typography.Text type="secondary">{info&&'小时线确认至 '+info.confirmed} {info?.updated&&' · 5分钟截至 '+info.updated}</Typography.Text>
    </Space>
    {error&&<Alert message={error} type="error" showIcon/>}
    {replayError&&<Alert message={replayError} type="error" showIcon/>}
    {pending&&<Button loading={saving} onClick={()=>enter(pending.side,pending)}>重试保存同一笔</Button>}
    {info?.local_only&&(info.current?<Tag color="green">本地缓存已覆盖最近常规交易时段</Tag>:<Tag color="gold">{busy?'本地缓存 · 正在后台更新':'本地缓存 · 尚未更新'}</Tag>)}
    {info?.cached&&!info.local_only&&<Alert message="未能取得新行情，仅显示本地缓存，请核对截止时间或切换行情源。" type="warning" showIcon/>}
    {info&&!info.cached&&info.current===false&&<Tag color="gold">最新时段未确认，休市或行情延迟时请核对截止时间</Tag>}
    <Row gutter={[14,14]}>
      <Col xs={24} lg={16}>
        <Card size="small" title={live?'点击 K 线新增持仓':'点击 K 线选择开仓位置'} extra={<Tag>北京时间</Tag>}>
          {bars?<Chart bars={bars} p={p} result={data} pick={pick} dailyRef={dailyRef} live={live} replay={!live&&!practice}/>:<Empty style={{margin:'140px auto'}} description={busy?'正在加载合约 K 线…':'暂无图形'}/>}
          <Typography.Text type="secondary"><kbd>←</kbd> 后退一根，<kbd>→</kbd> 前进一根，按住连续移动。滚轮缩放，拖动浏览。{live?'点图后在右侧核对成交价和时间，选择方向保存。':'按所选 K 线开盘成交，ATR 取上一根收盘值。'}绿色阶梯线为当根有效保护价。</Typography.Text>
        </Card>
      </Col>
      <Col xs={24} lg={8}>
        {bars&&<WatchDaily ref={dailyRef} info={info} entry={live?undefined:p.entry_time} initialTime={!practice?bars.at(-1)[0]:undefined}/>}
        <Card size="small" title={live&&!side&&p.entry_time?'新增持仓 · '+symbol:p.entry_time||'请在左图选择 K 线'} extra={side?<Tag color={side===1?'red':'green'}>{side===1?'多单':'空单'}</Tag>:null}>
          <Space direction="vertical" style={{width:'100%'}} size={12}>
            {live&&record&&side?<><b>{title(p)} · 开仓价 {p.price}</b>
              <div style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}><b>开仓理由 </b>{p.entry_reason?.trim()||'未填写'}</div>
              {data?<Result data={data} p={p}/>:replaying?'正在计算保护价…':replayError?'请核对上方提示，可通过「编辑记录」修正成交信息。':'等待持仓行情'}
            </>:live&&!p.entry_time?<><Typography.Text>点击左侧 K 线，自动带入时间和开盘价。</Typography.Text>
              <Button onClick={()=>addPosition()}>手动录入</Button></>:<>
            {live&&<Space wrap>
              <DatePicker aria-label="成交时间" value={dayjs(p.entry_time)} allowClear={false}
                showTime={{format:'HH:mm'}} format={format} onChange={v=>change({entry_time:v.format(format)})}/>
              <Button onClick={()=>{
                setReplayError('');setData(null);setP(record||config);setReason(record?.entry_reason??'');
                dailyRef.current?.observe(bars.at(-1)[0]);
              }}>取消新增</Button>
            </Space>}
            {live&&bars?.some(b=>b[0]===p.entry_time&&b[1]!==p.price)&&
              <Alert type="info" showIcon message="将按本小时内首次覆盖成交价的 5 分钟线估算"
                description="如有实际成交分钟，可直接修改上方时间。"/>}
            <Select disabled={saving||!!pending} style={{width:'100%'}} value={p.strategy} onChange={strategy=>{if(practice)return change({strategy,reentered:false});setData(null);setP({...p,strategy,reentered:false})}}
              options={watchStrategies}/>
            <Row gutter={8}>
              {[['price','开仓价'],['lots','手数'],['tick','最小变动价位']].map(([key,label],i)=>
                <Col span={[9,6,9][i]} key={key}>{label}<InputNumber aria-label={label} style={{width:'100%'}} min={i===1?1:0.000001} precision={i===1?0:undefined} value={p[key]} onChange={x=>change({[key]:x})}/></Col>)}
            </Row>
            {!practice&&<div style={{paddingBottom:16}}>开仓理由（选填）
              <Input.TextArea {...reasonProps} aria-label="开仓理由" disabled={saving} value={reason}
                onChange={e=>setReason(e.target.value)}/>
            </div>}
            {canReenter(p.strategy)&&<Space><Switch size="small" checked={p.reentered} onChange={reentered=>change({reentered})}/>本笔为 MA144 重入单</Space>}
            <Row gutter={8}>{[1,-1].map(s=><Col span={12} key={s}>
              <Button block type="primary" style={valid?{background:s===1?'#cf4149':'#08856b'}:{}} disabled={!valid} onClick={()=>enter(s)}>{live?(s===1?'保存多单':'保存空单'):(s===1?'开多':'开空')}</Button>
            </Col>)}</Row>
            {live?<Typography.Text type="secondary">默认取所选 K 线的开盘价。保存为独立持仓，仅在本机跟踪，不发送委托。</Typography.Text>:practice?<>{saved?<><Alert type="success" showIcon message={'已存入「'+book.name+'」'} description={'初始止损 '+saved.outcome.initial+' · 保本触发 '+saved.outcome.guard+' · 结构启动 '+saved.outcome.trail+'。点选其他 K 线继续练习。'}/>
              <Button block onClick={()=>setData(data?null:saved.outcome)}>{data?'隐藏本笔结果':'查看本笔结果'}</Button>
              {data&&<Result data={data} p={p}/>}</>:<Typography.Text type="secondary">{saving?'正在回放并保存…':!book?'请先选择练习记录或输入名称保存。':'点击开多或开空，自动保存并显示本次模拟交易。'}</Typography.Text>}</>:
              data?<><Result data={data} p={p}/><Button block onClick={()=>save({...p,entry_reason:reason.trim(),id:p.id||trackingId.current||randomId()})}>{p.id?'更新跟踪记录':'保存到跟踪列表'}</Button></>:
              <Typography.Text type="secondary">{side&&replaying?'正在逐根回放…':'选择方向后，回放至最新行情。仅模拟，不发送委托。'}</Typography.Text>}
            </>}
          </Space>
        </Card>
      </Col>
    </Row>
    {data?.notes.map(note=><Alert key={note} style={{marginTop:10}} type="warning" message={note} showIcon/>)}
    {data&&<Card id="watch-history" style={{marginTop:14}} title="保护价变动与离场依据" extra={<Tag>ATR 取自 {data.signal}</Tag>}>
      <Table size="small" pagination={false} rowKey={r=>r.time+r.action} scroll={{x:800}} dataSource={data.events}
        columns={[{title:'北京时间',dataIndex:'time'},{title:'策略事件',dataIndex:'action'},{title:'相关价位',dataIndex:'price',render:fmt},{title:'计算依据与生效时间',dataIndex:'detail',render:v=>v||'—'}]}/>
    </Card>}
  </>;
}

function defaultMonth(){
  const now=new Date();
  const target=new Date(Date.UTC(now.getFullYear(),now.getMonth()+2,1));
  while(![0,4,8].includes(target.getUTCMonth()))target.setUTCMonth(target.getUTCMonth()+1);
  return target.toISOString().slice(2,7).replace('-','');
}

export default function PositionWatch(){
  const [marketRevision,setMarketRevision]=useState(0);
  const [session,setSession]=useState([]);
  const [revision,setRevision]=useState(0);
  const remember=React.useCallback((entry,result,snapshot,source)=>{
    const row=sessionTrade(entry,result,snapshot,source);
    setSession(old=>addTrade(old,row));
  },[]);
  const [mode,setMode]=useState('replay');
  const practice=mode==='practice';
  const live=mode==='holding';
  const lastHolding=React.useRef(null);
  const replayConfig=React.useRef(null);
  const [book,setBook]=useState(null);
  const [saving,setSaving]=useState(false);
  const [list,setList]=useState(()=>{try{return JSON.parse(localStorage.getItem(storage))||[]}catch{return []}});
  const [record,setRecord]=useState(null);
  const [showHoldings,setShowHoldings]=useState(false);
  const [progress,setProgress]=useState(null);
  const batch=React.useRef(null);
  useEffect(()=>()=>batch.current?.abort(),[]);
  async function refreshAll(){
    if(batch.current||!list.length)return;
    const controller=new AbortController();
    batch.current=controller;
    const total=list.length;
    const issues=[];
    let done=0;
    setProgress({done,total});
    try{
      await loadHoldings(list,controller.signal,refreshHolding,(entry,{outcome,error,mismatch})=>{
        const reason=error?(mismatch?'核对成交':'失败'):outcome.cached?'使用缓存':!outcome.current?'行情滞后':'';
        if(reason)issues.push(entry.symbol+' '+reason);
        setProgress({done:++done,total});
      });
      if(controller.signal.aborted)return;
      setMarketRevision(n=>n+1);
      if(issues.length)message.warning('已更新 '+(total-issues.length)+'/'+total+' 笔，'+issues.join('、'),7);
      else message.success('已更新全部 '+total+' 笔持仓行情');
    }finally{
      batch.current=null;
      if(!controller.signal.aborted)setProgress(null);
    }
  }
  const [viewId,setViewId]=useState(0);
  const [symbols,setSymbols]=useState(fallback);
  const [contracts,setContracts]=useState([]);
  const [product,setProduct]=useState('JM0');
  const [provider,setProvider]=useState('tqsdk');
  const [months,setMonths]=useState(()=>({'tqsdk:JM0':defaultMonth()}));
  const monthKey=provider+':'+product;
  const month=months[monthKey]??'';
  const [loadingMonths,setLoadingMonths]=useState(false);
  const [monthError,setMonthError]=useState(false);
  const [editing,setEditing]=useState(null);
  const symbol=product.slice(0,-1)+month;
  useEffect(()=>{
    api.get('/api/symbols?market_type=futures').then(r=>setSymbols(r.data.futures)).catch(()=>{});
  },[]);
  useEffect(()=>{
    const controller=new AbortController();
    setContracts([]);setLoadingMonths(true);setMonthError(false);
    api.get('/api/futures/contracts',{params:{symbol:product,data_provider:provider},signal:controller.signal,timeout:15000})
      .then(r=>{
        if(controller.signal.aborted)return;
        const options=r.data.contracts.map(c=>({value:c.value,label:c.label}));
        setContracts(options);
        if(!options.length)setMonthError(true);
      }).catch(()=>{if(!controller.signal.aborted)setMonthError(true)})
      .finally(()=>{if(!controller.signal.aborted)setLoadingMonths(false)});
    return ()=>controller.abort();
  },[product,provider]);
  function update(items){
    localStorage.setItem(storage,JSON.stringify(items));
    setList(items);setEditing(null);
  }
  function switchMode(next){
    if(next==='holding'){
      replayConfig.current={product,provider,months};
      select(list.find(item=>item.id===lastHolding.current)||list[0]||null);
    }else if(live){
      lastHolding.current=record?.id;
      const prev=replayConfig.current;
      setProduct(prev.product);setProvider(prev.provider);setMonths(prev.months);
      setRecord(null);
    }else setRecord(null);
    setMode(next);
  }
  function select(item){
    setRecord(item);
    if(item){setProduct(item.product);setProvider(item.provider);setMonths(old=>({...old,[item.provider+':'+item.product]:item.month}))}
  }
  function openPosition(item){
    setShowHoldings(false);
    select(item);
    setViewId(v=>v+1);
  }
  function removePosition(item){
    update(list.filter(p=>p.id!==item.id));
    if(record?.id===item.id)select(null);
  }
  function restoreHoldings(items){
    const original=localStorage.getItem(storage);
    if(JSON.stringify(JSON.parse(original)||[])!==JSON.stringify(list))throw new Error('持仓已变化');
    if(list.length)localStorage.setItem(storage+'.backup.'+Date.now(),original);
    update(items);
    openPosition(items[0]||null);
  }
  function saveReason(entry,text){
    try{
      if(!list.includes(entry)||JSON.stringify(JSON.parse(localStorage.getItem(storage))||[])!==JSON.stringify(list)){
        message.warning('持仓记录已变化，请刷新后重新核对');
        return false;
      }
      const updated={...entry,entry_reason:text};
      update(list.map(item=>item.id===entry.id?updated:item));
      if(record?.id===entry.id)setRecord(updated);
      message.success(text?'开仓理由已保存':'开仓理由已清空');
      return true;
    }catch{
      message.error('保存失败，请检查浏览器本地存储空间');
      return false;
    }
  }
  function save(p){
    update([p,...list.filter(x=>x.id!==p.id)]);
    if(live)select(p);
    else lastHolding.current=p.id;
  }
  const config={...defaults,product,provider,month,symbol,side:null,tick:({JM0:0.5,P0:2})[product]??1};
  function addPosition(values={}){
    setEditing({...config,id:'manual',side:1,...values});
  }
  return <>
    <Card size="small" style={{marginBottom:12}}>
      <Space wrap>
        <Segmented disabled={saving} value={mode} onChange={switchMode} options={[
          {label:'普通回放',value:'replay'},{label:'练习模式',value:'practice'},{label:'持仓模式',value:'holding'}
        ]}/>
        <Select disabled={saving} aria-label="品种" showSearch optionFilterProp="label" style={{width:155}} value={product} onChange={v=>{setProduct(v);select(null)}}
          options={symbols.map(s=>({value:s.code,label:s.name}))}/>
        <AutoComplete disabled={saving} aria-label="合约月份" style={{width:205}} value={month} onChange={v=>{setMonths(old=>({...old,[monthKey]:v}));select(null)}}
          placeholder={loadingMonths?'正在加载月份…':'选择合约或输入年月'} options={contracts} allowClear
          filterOption={(v,o)=>v.length===4||o.value.includes(v)}/>
        <Select disabled={saving} options={providers} value={provider} onChange={v=>{setProvider(v);select(null)}}/>
        {live&&<>
        <Button type="primary" disabled={saving||!!progress} onClick={()=>setShowHoldings(true)}>全部持仓（{list.length}）</Button>
        <Button icon={<ReloadOutlined/>} disabled={saving||!list.length} loading={!!progress} onClick={refreshAll}>
          {progress?`更新中 ${progress.done}/${progress.total}`:'全部更新'}
        </Button>
        <Select disabled={saving} style={{width:285}} allowClear placeholder="已保存的持仓" value={record?.id}
          options={list.map(p=>({value:p.id,label:title(p)}))} onChange={v=>select(list.find(p=>p.id===v)||null)}/>
        {record&&<>
          <Button disabled={saving} onClick={()=>setEditing(record)}>编辑记录</Button>
          <Popconfirm disabled={saving} title="移除本地记录？" onConfirm={()=>removePosition(record)}><Button disabled={saving} danger>移除</Button></Popconfirm>
        </>}
        <Button disabled={saving} onClick={()=>addPosition()}>手动录入</Button>
        <HoldingSync disabled={saving||!!progress} list={list} restore={restoreHoldings}/>
        </>}
      </Space>
    </Card>
    {practice&&<PracticeBook book={book} select={setBook} disabled={saving} Review={PracticeReview} revision={revision}/>}
    {monthError&&<Alert type="warning" message="合约列表暂不可用，可以直接输入四位年月。"/>}
    {/^\d{2}(0[1-9]|1[0-2])$/.test(month)?<Tracker key={JSON.stringify([provider,symbol,record,mode,practice&&book?.id,viewId])} marketRevision={marketRevision} live={live} addPosition={addPosition} config={config} record={record} save={save} practice={practice} book={book} saving={saving} setSaving={setSaving} remember={remember}/>:
      <Alert type="info" message="请选择具体合约或输入四位年月，如 2705"/>}
    <Typography.Paragraph type="secondary" style={{marginTop:12}}>请核对合约和最小变动价位。按已完成 5 分钟线检查触价，时间标为该线起点。仅供回放，未计费用和滑点。{practice?'练习记录保存在项目数据库，同名可跨合约续记。':'持仓默认保存在本机浏览器，可在持仓模式手动同步到项目。'}</Typography.Paragraph>
    {!live&&<WatchSession rows={session} book={book} tracked={list} track={save} Review={PracticeReview}
      onSaved={(key,name)=>{
        setSession(old=>old.map(r=>r.key===key?{...r,books:[...r.books,name]}:r));
        setRevision(n=>n+1);
      }}/> }
    {live&&showHoldings&&<HoldingsModal saveReason={saveReason} list={list} current={record} close={()=>setShowHoldings(false)}
      onUpdated={entry=>{if(entry.symbol===symbol&&entry.provider===provider)setMarketRevision(n=>n+1)}}
      openPosition={openPosition} edit={setEditing} remove={removePosition} add={()=>addPosition()}
      Review={PracticeReview} providers={providers}/>}
    {editing&&<Editor value={editing} cancel={()=>setEditing(null)} save={v=>save({...v,id:v.id==='manual'?String(Date.now()):v.id})}/>}
  </>;
}
