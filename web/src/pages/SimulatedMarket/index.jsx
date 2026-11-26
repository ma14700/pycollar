import React, {useCallback, useEffect, useId, useMemo, useRef, useState} from 'react';
import {Alert, Button, Card, Col, DatePicker, Empty, Form, InputNumber, message, Popover, Row, Select, Space, Table, Tag, Typography} from 'antd';
import {CloseOutlined, PlayCircleOutlined, PauseCircleOutlined, StepBackwardOutlined, StepForwardOutlined, ReloadOutlined, FundViewOutlined, SaveOutlined} from '@ant-design/icons';
import {Link} from 'react-router-dom';
import ReactECharts from 'echarts-for-react';
import dayjs from 'dayjs';
import api from '../../utils/api.js';
import {defaultTradingSymbol} from '../../utils/tradingDefaults';
import DataProviderSelect from '../../components/DataProviderSelect';
import ContractMonthLabel from '../../components/ContractMonthLabel';
import {useBacktest} from '../../context/BacktestContext';
import {contractWindow, filterContractMonthOptions} from '../../utils/contractBacktest';
import {accountView, addPosition, applyStopLoss, closePosition, MAX_POSITION_LOTS, newAccount, openPosition, positionAtTime, simulationActionLabel, unrealizedPnl, updatePositionStop} from '../../utils/simulatedTrading';
import {buildReplayDaily,buildWeightedReplayWeekly,movingAverage} from '../../utils/replayDaily';
import {calculateDkx} from '../../utils/dkx';
import {replayRequestSelection} from '../../utils/replaySettings';
import './SimulatedMarket.css';

const money = value => Number.isFinite(value) ? value.toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}) : '—';
const color = value => value > 0 ? '#dc4b58' : value < 0 ? '#16a287' : '#42566f';
const focusQuickOrder = node => node?.focus({preventScroll:true});

const entryActions = new Set(['开多','开空','加多','加空']);
const entryColumns = [
    {title:'成交时间',dataIndex:'date',width:140},
    {title:'操作',dataIndex:'action',width:56,
        render:action=><Tag color={action.endsWith('多')?'red':'green'}>{action}</Tag>},
    {title:'成交点位',dataIndex:'price',align:'right',
        render:price=><strong className="sim-entry-price">{price.toLocaleString('zh-CN',{maximumFractionDigits:20})}</strong>},
    {title:'手数',dataIndex:'size',align:'right',width:50},
];

function SimulationEntryLedger({orders}) {
    const entries=useMemo(()=>orders.flatMap((order,index)=>entryActions.has(order.action)
        ? [{...order,sequence:orders.length-index}] : []),[orders]);

    return <section className="sim-entry-ledger" aria-labelledby="sim-entry-ledger-title">
        <div className="sim-entry-heading">
            <h3 id="sim-entry-ledger-title">开仓点位记录</h3>
            <Typography.Text type="secondary">{entries.length} 笔</Typography.Text>
        </div>
        {entries.length>0 ? <Table size="small" rowKey="sequence" columns={entryColumns} dataSource={entries}
            pagination={{pageSize:6,hideOnSinglePage:true,showSizeChanger:false}} scroll={{x:320}}/> :
            <div className="sim-entry-empty">本次模拟暂无开仓成交</div>}
    </section>;
}

function SimulationActionPopover({label,title,open,onOpenChange,type,disabled,children}) {
    const id=useId();
    const trigger=useRef(null);
    const close=()=>{
        onOpenChange(false);
        trigger.current?.focus();
    };
    return <Popover trigger="click" placement="bottomRight" open={open} onOpenChange={onOpenChange} destroyOnHidden
        content={<section id={id} className="sim-quick-order" role="dialog" aria-label={title} tabIndex={-1}
            ref={focusQuickOrder} onKeyDown={event=>{
                if (event.key==='Escape') {
                    event.stopPropagation();
                    close();
                }
            }}>
            <div className="sim-quick-order-heading"><strong>{title}</strong>
                <Button type="text" size="small" icon={<CloseOutlined/>} aria-label={`关闭${title}`} onClick={close}/>
            </div>
            <div className="sim-quick-order-body">{children}</div>
        </section>}>
        <Button ref={trigger} type={type} disabled={disabled} aria-haspopup="dialog" aria-expanded={open}
            aria-controls={open?id:undefined}>{label}</Button>
    </Popover>;
}

function SimulationTradeButtons({position,lots,reviewing,executeOrder,compact=false}) {
    const validLots=Number.isInteger(lots) && lots>=1 && lots<=MAX_POSITION_LOTS;
    return <>
        <div className="sim-order-buttons">
            {position ? <>
                <Button type="primary" danger={position.direction===1} className={position.direction===-1?'sim-short':undefined}
                    disabled={reviewing || !validLots || lots+position.size>MAX_POSITION_LOTS}
                    onClick={()=>executeOrder(addPosition,{size:lots})}>{position.direction===1?'加多':'加空'}</Button>
                <Button disabled={reviewing || !validLots || lots>position.size} onClick={()=>executeOrder(closePosition,{size:lots})}>减仓</Button>
            </> : <>
                <Button type="primary" danger disabled={reviewing || !validLots} onClick={()=>executeOrder(openPosition,{direction:1,size:lots})}>开多</Button>
                <Button type="primary" className="sim-short" disabled={reviewing || !validLots} onClick={()=>executeOrder(openPosition,{direction:-1,size:lots})}>开空</Button>
            </>}
        </div>
        {position && <>
            {!compact && validLots && lots>position.size && <Typography.Text type="secondary">本次最多可减 {position.size} 手。</Typography.Text>}
            <Button block={!compact} size={compact?'middle':'large'} disabled={reviewing} onClick={()=>executeOrder(closePosition)}>全部平仓</Button>
        </>}
    </>;
}

function SimulationStopControls({position,reviewing,stopDraft,setStopDraft,stopLotsDraft,setStopLotsDraft,changeStop,compact=false}) {
    const id=useId();
    const stopPriceId=`${id}-stop-price`, stopLotsId=`${id}-stop-lots`;
    const activeStop=position.stopPrice ?? null;
    const activeStopLots=position.stopLots ?? null;
    const stopUnchanged=stopDraft===activeStop && stopLotsDraft===activeStopLots;
    return <section className="sim-stop" aria-label="止损单设置">
        <div className="sim-stop-heading">{!compact && <strong>止损单设置</strong>}
            <Tag color={activeStop==null?'default':'orange'}>{activeStop==null?'未设置':`生效中 ${activeStop} · ${activeStopLots==null?'全部':`${activeStopLots} 手`}`}</Tag>
        </div>
        <div className="sim-stop-fields">
            <div><label htmlFor={stopPriceId}>止损价</label>
                <InputNumber id={stopPriceId} min={0} value={stopDraft} onChange={setStopDraft}
                    disabled={reviewing} placeholder="输入价格"/></div>
            <div><label htmlFor={stopLotsId}>止损手数</label>
                <InputNumber id={stopLotsId} min={1} max={Number.MAX_SAFE_INTEGER} precision={0} value={stopLotsDraft}
                    onChange={setStopLotsDraft} disabled={reviewing} placeholder="全部"/></div>
        </div>
        <div className="sim-stop-controls">
            <Button disabled={reviewing || stopDraft==null || stopUnchanged} onClick={()=>changeStop(stopDraft,stopLotsDraft)}>{activeStop==null?'设置止损':'更新止损'}</Button>
            {activeStop!=null && <Button type="link" size="small" disabled={reviewing} onClick={()=>changeStop(null)}>撤销止损</Button>}
        </div>
        <small>止损价须{position.direction===1?'低于':'高于'}当前收盘价，下一根 K 线起生效。手数留空或超过当时持仓时全平，成交后撤销该止损单。跳空按开盘价成交。</small>
    </section>;
}

function SimulationOrderControls({
    price, date, multiplier, marginRate, available, reviewing, position, stopFilled,
    lots, setLots, executeOrder, children,
}) {
    const lotsId=useId();
    return <>
        <div className="sim-order-price"><span>{reviewing?'交易进度收盘价':'当前收盘价'}</span><strong>{money(price)}</strong><small>{date}</small></div>
        {reviewing && <Alert type="info" showIcon message="回到最新回放位置后可继续下单"/>}
        <div className="sim-order-row"><span>合约乘数</span><b>{multiplier} 元 / 点 / 手</b></div>
        <div className="sim-order-row"><span>保证金率</span><b>{marginRate*100}%</b></div>
        <div className="sim-order-row"><span>当前持仓</span><b>{position?`${position.direction===1?'多':'空'} ${position.size} 手`:'空仓'}</b></div>
        {position && <div className="sim-order-row"><span>持仓均价</span><b>{money(position.price)}</b></div>}
        {stopFilled && <Alert type="warning" showIcon message={`${simulationActionLabel(stopFilled)}已成交`}
            description={`成交价 ${money(stopFilled.price)} · 止损价 ${money(stopFilled.stopPrice)} · ${stopFilled.size} 手`}/>}
        <div className="sim-lots">
            <label htmlFor={lotsId}>{position?'加减仓手数':'开仓手数'}</label>
            <InputNumber id={lotsId} min={1} max={MAX_POSITION_LOTS} precision={0} value={lots} onChange={setLots} disabled={reviewing} style={{width:120}}/>
        </div>
        <SimulationTradeButtons position={position} lots={lots} reviewing={reviewing} executeOrder={executeOrder}/>
        {children}
        <p className="sim-order-note">手动下单按当前 K 线收盘价成交。加仓更新持仓均价，减仓结算所选手数并分摊开仓手续费。</p>
        {available<0&&<Alert type="warning" showIcon message="可用资金为负" description="当前模拟不自动强平，请自行处理持仓。"/>}
    </>;
}

const defaultReplayLegend={DKX:false};
const replayAverages=[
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

const chartOption = (data, cursor, orders, stopPrice, dkx, ma144, legend) => {
    const end=cursor+1, dates=data.dates.slice(0,end), ohlc=data.ohlc.slice(0,end);
    const averages={ma20:data.ma20,ma55:data.ma55,ma144};
    const dif=data.dif.slice(0,end), dea=data.dea.slice(0,end), macd=data.macd.slice(0,end);
    const marks=orders.filter(order=>order.date<=data.dates[cursor]).map(order=>({name:simulationActionLabel(order),
        coord:[order.date,order.price],value:order.stopPrice!=null?'止损':order.action,
        itemStyle:{color:order.stopPrice!=null?'#b45309':order.action.includes('多')?'#e45360':'#24a388'}}));
    const stopLine=stopPrice==null?undefined:{silent:true,symbol:'none',data:[{yAxis:stopPrice}],
        lineStyle:{type:'dashed',color:'#b45309'},label:{position:'insideEndTop',formatter:'止损 {c}'}};
    return {animation:false,backgroundColor:'transparent',legend:replayLegend('K线',legend,{top:4,textStyle:{color:'#62738b'}}),
        tooltip:{trigger:'axis',axisPointer:{type:'cross'}},axisPointer:{link:[{xAxisIndex:'all'}]},
        grid:[{left:62,right:26,top:45,height:'57%'},{left:62,right:26,top:'72%',height:'16%'}],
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
};


function synchronizedChartOption(data,candleName,legend,weekly) {
    const end=data.dates.length, start=Math.max(0,end-45);
    const selection={...legend,[dailyMa144WarmupName]:legend.MA144!==false};
    const averages=replayAverages.flatMap(average=>{
        const values=data[average.key];
        if (weekly || average.key!=='ma144') return [replayAverageSeries(average,values,1.5,true)];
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
        tooltip:{trigger:'axis',axisPointer:{type:'cross'}},axisPointer:{link:[{xAxisIndex:'all'}]},
        grid:[{left:44,right:14,top:35,height:'52%'},{left:44,right:14,top:'70%',height:'19%'}],
        xAxis:[{type:'category',data:data.dates,axisLabel:{show:false},axisLine:{lineStyle:{color:'#d9e2ee'}}},
            {type:'category',gridIndex:1,data:data.dates,axisLabel:{hideOverlap:true,fontSize:9,formatter:value=>value.slice(5)},axisLine:{lineStyle:{color:'#d9e2ee'}}}],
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

function SynchronizedCandleCard({data,weekly=false,loading,error,onRetry,referenceProvider,intradayLoading,intradayError}) {
    const [legend,setLegend]=useState(defaultReplayLegend);
    const period=weekly?'周线':'日线';
    const candleName=weekly?'周K':'日K';
    const option=useMemo(()=>data ? synchronizedChartOption(data,candleName,legend,weekly) : null,[data,candleName,legend,weekly]);
    const chartEvents=useMemo(()=>({legendselectchanged:event=>setLegend(current=>({...current,...event.selected}))}),[]);
    const latestAverages=data ? replayAverages.map(average=>({...average,value:data[average.key].at(-1)})) : [];
    const needsWarmup=latestAverages.some(average=>average.value==null);
    const dailyMa144Warming=!weekly && data && data.dates.length<144 && legend.MA144!==false;
    const retryLabel=weekly?'重新加载加权行情':'重新加载日线';
    const progress=weekly ? (data?.tradingDays ? `进行中 · 已计入 ${data.tradingDays} 个交易日` : '本周暂无已完成行情')
        : `进行中 · 已计入 ${data?.currentBars} 根60分钟线`;
    return <Card className={`sim-card sim-sync-chart ${weekly?'sim-weekly':'sim-daily'}`} title={`同步${period}`} extra={<Tag color="blue">{weekly?'加权周线':period}</Tag>}>
        {loading ? <div className="sim-sync-placeholder">正在加载{period}…</div>
            : error ? <Alert type="warning" showIcon message={`${period}暂不可用`}
                description={<><div>{error}</div><Button type="link" size="small" onClick={onRetry}>{retryLabel}</Button></>}/>
            : data ? <>
                <div className="sim-sync-caption">
                    <strong>{weekly?`${data.weekStart} ～ ${data.weekEnd}`:data.day}{data.estimated?'（暂估）':''}</strong>
                    <span>{progress}</span>
                </div>
                <div className="sim-sync-averages" role="group" aria-label={`${period}均线`}>
                    {latestAverages.map(({name,period,color,value})=>{
                        const visible=legend[name]!==false;
                        const label=value==null ? `${data.dates.length}/${period} 根` : visible ? money(value) : '已隐藏';
                        return <button key={name} type="button" disabled={value==null}
                            aria-pressed={visible} onClick={()=>setLegend(current=>({...current,[name]:current[name]===false}))}>
                            <span><i style={{backgroundColor:color}}/>{name}</span>
                            <strong>{label}</strong>
                        </button>;
                    })}
                </div>
                {needsWarmup && <div className="sim-sync-warmup">
                    历史根数达到均线周期后自动显示。
                    {!weekly && ` 最早日 K 为 ${data.dates[0]}。`}
                </div>}
                {dailyMa144Warming && <div className="sim-sync-warmup">
                    MA144 预热（{data.dates.length}/144 根）。虚线按已有日 K 收盘价均值绘制。
                </div>}
                <ReactECharts option={option} notMerge onEvents={chartEvents} style={{height:310}}/>
                <div className="sim-sync-note">
                    {weekly?`使用${referenceProvider==='gm'?'掘金':'天勤'}加权行情，随回放更新。`:'当日日线由已显示的60分钟行情合成，夜盘归入下一交易日。'}
                    {weekly && !data.currentBars && (intradayLoading?' 正在加载当日加权行情。':' 当前计入已完成交易日。')}
                    {data.estimated?' 暂无后续交易日历，夜盘日期暂估。':''}
                </div>
            </> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`暂无${period}数据`}/>}
        {!loading && !error && intradayError && <Alert type="warning" showIcon message="当日加权行情暂不可用"
            description={<><div>{intradayError}</div><Button type="link" size="small" onClick={onRetry}>{retryLabel}</Button></>}/>}
    </Card>;
}

export default function SimulatedMarketPage() {
    const [form]=Form.useForm();
    const [symbols,setSymbols]=useState([]), [contracts,setContracts]=useState([]), [catalogError,setCatalogError]=useState('');
    const [contractError,setContractError]=useState(''), [contractsLoading,setContractsLoading]=useState(false);
    const [contractReload,setContractReload]=useState(0);
    const {only159Contracts}=useBacktest();
    const [loading,setLoading]=useState(false), [market,setMarket]=useState(null);
    const [hourLegend,setHourLegend]=useState(defaultReplayLegend);
    const [replay,setReplay]=useState({cursor:0,account:null});
    const {cursor,account}=replay;
    const [quickPanel,setQuickPanel]=useState(null);
    const [reviewCursor,setReviewCursor]=useState(null);
    const [daily,setDaily]=useState(null), [dailyLoading,setDailyLoading]=useState(false), [dailyError,setDailyError]=useState('');
    const [weeklyReference,setWeeklyReference]=useState(null);
    const weeklyRequest=useRef(null);
    const [playing,setPlaying]=useState(false), [lots,setLots]=useState(1), [speed,setSpeed]=useState(800), [session,setSession]=useState(null);
    const [stopDraft,setStopDraft]=useState(null);
    const [stopLotsDraft,setStopLotsDraft]=useState(null);
    const product=Form.useWatch('symbol',form), contract=Form.useWatch('contract_month',form), provider=Form.useWatch('data_provider',form), mode=Form.useWatch('data_source_mode',form)||'contract', controller=useRef(null);
    const previousProduct=useRef(), previousStart=useRef(null);
    const revision=useRef(0);
    const [savedSnapshot,setSavedSnapshot]=useState(null), [saving,setSaving]=useState(false), [saveError,setSaveError]=useState('');
    const contractRange=mode==='contract' && contract ? contractWindow(contract) : null;
    const contractProvider=provider==='gm'?'gm':'tqsdk';
    const changeContract = value => {
        if(value && !contract) previousStart.current=form.getFieldValue('start_date');
        if(value && form.getFieldValue('data_provider')==='akshare') {
            form.setFieldValue('data_provider','tqsdk');
            message.info('具体合约已切换为天勤行情，也可选择掘金');
        }
        form.setFieldValue('start_date',value ? dayjs(contractWindow(value).start_date) : previousStart.current || form.getFieldValue('start_date'));
        if(!value) previousStart.current=null;
    };
    const changeMode = value => {
        if(value!=='contract' && contract){form.setFieldsValue({contract_month:undefined,start_date:previousStart.current || form.getFieldValue('start_date')});previousStart.current=null;}
    };
    useEffect(()=>{const cancel=new AbortController(); api.get('/api/symbols',{params:{market_type:'futures'},signal:cancel.signal}).then(({data})=>{
        const list=data.futures||[];setSymbols(list);form.setFieldValue('symbol',defaultTradingSymbol(list)?.code);
    }).catch(error=>{if(!api.isCancel(error)) setCatalogError('交易品种加载失败，请刷新页面重试');});return()=>{cancel.abort();controller.current?.abort();};},[form]);
    useEffect(()=>{
        if(previousProduct.current !== product){
            if(previousProduct.current && form.getFieldValue('contract_month')) {
                form.setFieldsValue({contract_month:undefined,start_date:previousStart.current || form.getFieldValue('start_date')});
            }
            previousStart.current=null;
        }
        previousProduct.current=product;
    },[product,form]);
    useEffect(()=>{
        setContracts([]);
        setContractError('');
        setContractsLoading(false);
        if(!product || mode!=='contract') return;
        const cancel=new AbortController();
        setContractsLoading(true);
        api.get('/api/futures/contracts',{params:{symbol:product,data_provider:contractProvider},signal:cancel.signal})
            .then(({data})=>{if(!cancel.signal.aborted) setContracts(data.contracts||[]);})
            .catch(error=>{
                if(cancel.signal.aborted) return;
                const detail=error.response?.data?.detail;
                setContractError(typeof detail==='string'?detail:'合约列表加载失败');
            })
            .finally(()=>{if(!cancel.signal.aborted) setContractsLoading(false);});
        return()=>cancel.abort();
    },[product,mode,contractProvider,contractReload]);
    const atEnd=market&&cursor>=market.dates.length-1;
    const advanceReplay = useCallback(()=>{
        setReplay(current=>{
            const next=current.cursor+1;
            if (next>=market.dates.length) return current;
            const account=applyStopLoss(current.account,market.ohlc[next],{
                multiplier:market.multiplier,fee:session.fee,date:market.dates[next],
            });
            return {cursor:next,account};
        });
    },[market,session]);
    useEffect(()=>{
        if (!playing || !market) return;
        if (atEnd) {
            setPlaying(false);
            return;
        }
        const timer=setTimeout(advanceReplay,speed);
        return ()=>clearTimeout(timer);
    },[playing,market,atEnd,cursor,advanceReplay,speed]);
    const position=account?.position;
    const hasPosition=!!position;
    const latestOrder=account?.orders[0];
    const stopFilled=latestOrder?.stopPrice!=null ? latestOrder : null;
    useEffect(()=>{
        if (!hasPosition || stopFilled) {
            setStopDraft(null);
            setStopLotsDraft(null);
        }
        if (!hasPosition) {
            setLots(1);
            setQuickPanel(current=>current==='stop'?null:current);
        }
    },[hasPosition,stopFilled]);
    const loadDaily = (symbol, startDate, dataProvider, dataSource, cancel) => {
        setDaily(null);setDailyError('');setDailyLoading(true);
        api.post('/api/simulated-market/daily',{symbol,start_date:startDate,data_provider:dataProvider,data_source:dataSource},{signal:cancel.signal})
            .then(({data})=>{if(controller.current===cancel && !cancel.signal.aborted)setDaily(data);})
            .catch(error=>{if(controller.current===cancel && !api.isCancel(error))setDailyError(error.response?.data?.detail || '日线加载失败，请重试');})
            .finally(()=>{if(controller.current===cancel)setDailyLoading(false);});
    };
    const loadWeeklyReference = (settings,startDate,cancel) => {
        const provider=settings.data_provider==='akshare'?'tqsdk':settings.data_provider;
        const params={symbol:settings.product,start_date:startDate,data_provider:provider,data_source:'weighted'};
        const request={};
        weeklyRequest.current=request;
        setWeeklyReference({daily:null,market:null,loading:true,intradayLoading:true,error:'',intradayError:''});
        const update=changes=>{
            if(controller.current===cancel && weeklyRequest.current===request && !cancel.signal.aborted) {
                setWeeklyReference(current=>({...current,...changes}));
            }
        };
        api.post('/api/simulated-market/daily',params,{signal:cancel.signal})
            .then(({data})=>update({daily:data,loading:false}))
            .catch(error=>update({loading:false,error:error.response?.data?.detail || '加权日线加载失败，请重试'}));
        api.post('/api/simulated-market',{...params,synthesize_60:settings.synthesize_60},{signal:cancel.signal})
            .then(({data})=>update({market:data,intradayLoading:false}))
            .catch(error=>update({intradayLoading:false,intradayError:error.response?.data?.detail || '加权60分钟行情加载失败，请重试'}));
    };
    const resetReplay = (source, settings) => {
        setPlaying(false);
        setQuickPanel(null);
        setReplay({cursor:source.start_index,account:newAccount(settings.initial_cash)});
        setReviewCursor(null);
        setStopDraft(null);
        setStopLotsDraft(null);
        setLots(1);
        setSession({...settings,id:crypto.randomUUID()});
        setSavedSnapshot(null);
        setSaveError('');
    };
    const start = async values => {
        if (saving) return;
        setPlaying(false);setLoading(true);controller.current?.abort();
        if(dailyLoading){setDailyLoading(false);setDailyError('日线加载已中断，请重试');}
        if(weeklyReference?.loading || weeklyReference?.intradayLoading) {
            setWeeklyReference(current=>({...current,loading:false,intradayLoading:false,
                error:current.loading?'加权日线加载已中断，请重试':current.error,
                intradayError:current.intradayLoading?'加权60分钟行情加载已中断，请重试':current.intradayError}));
        }
        const cancel=new AbortController();controller.current=cancel;
        try {const {symbol,data_source}=replayRequestSelection(values);
            const {data}=await api.post('/api/simulated-market',{symbol,start_date:values.start_date?.format('YYYY-MM-DD'),data_provider:values.data_provider||'tqsdk',data_source,synthesize_60:values.synthesize_60||false},{signal:cancel.signal});
            const settings={initial_cash:values.initial_cash,margin_rate:values.margin_rate/100,fee:values.fee,
                product:values.symbol,symbol,data_source,data_provider:data.data_info.provider || values.data_provider || 'tqsdk',
                synthesize_60:values.synthesize_60||false};
            const startDate=data.dates[data.start_index].slice(0,10);
            setMarket(data);
            resetReplay(data,settings);
            loadDaily(symbol,startDate,settings.data_provider,data_source,cancel);
            if (data_source==='weighted') setWeeklyReference(null);
            else loadWeeklyReference(settings,startDate,cancel);
        } catch(error){if(!api.isCancel(error)) message.error(error.response?.data?.detail || error.message || '行情加载失败');}
        finally{if(controller.current===cancel)setLoading(false);}
    };
    const price=market?.ohlc[cursor]?.[1], view=account&&session?accountView(account,price,market.multiplier,session.margin_rate):null;
    const visibleCursor=reviewCursor ?? cursor;
    const reviewing=reviewCursor!==null;
    const replayTime=market?.dates[visibleCursor], visiblePrice=market?.ohlc[visibleCursor]?.[1];
    const orderHistory=account?.orders;
    const reviewPosition=useMemo(()=>reviewing && orderHistory ? positionAtTime(orderHistory,replayTime) : null,
        [reviewing,orderHistory,replayTime]);
    const floating=reviewing ? (reviewPosition ? unrealizedPnl(reviewPosition,visiblePrice,market.multiplier) : null) : view?.unrealized;
    const visibleStop=reviewing ? null : position?.stopPrice;
    const alreadyRecorded=savedSnapshot?.cursor===cursor && savedSnapshot.account===account;
    const recordSimulation = async () => {
        if (saving || loading || reviewing || alreadyRecorded) return;
        setPlaying(false);
        setSaving(true);
        setSaveError('');
        const payload={revision:++revision.current,symbol:session.symbol,data_provider:market.data_info.provider || 'tqsdk',
            data_source:market.data_info.data_source || session.data_source,synthesize_60:session.synthesize_60,
            start_date:market.dates[market.start_index],current_time:market.dates[cursor],current_price:price,
            initial_cash:session.initial_cash,balance:account.balance,multiplier:market.multiplier,
            margin_rate:session.margin_rate,fee:session.fee,position:account.position,orders:account.orders};
        try {
            await api.put(`/api/simulation-records/${session.id}`,payload);
            setSavedSnapshot({cursor,account});
        } catch (error) {
            const detail=error.response?.data?.detail;
            setSaveError(typeof detail==='string'?detail:'请检查后端连接，然后再次点击「记录模拟」。本次模拟仍在当前页面。');
        } finally {
            setSaving(false);
        }
    };
    const hourDkx=useMemo(()=>market ? calculateDkx(market.ohlc) : null,[market]);
    const hourMa144=useMemo(()=>market ? (market.ma144 ?? movingAverage(market.ohlc,144)) : null,[market]);
    const missingHourAverages=[market?.ma55[visibleCursor]==null && 'MA55',hourMa144?.[visibleCursor]==null && 'MA144'].filter(Boolean);
    const option=useMemo(()=>market&&orderHistory ? chartOption(market,visibleCursor,orderHistory,visibleStop,hourDkx,hourMa144,hourLegend) : null,
        [market,visibleCursor,orderHistory,visibleStop,hourDkx,hourMa144,hourLegend]);
    const dailyView=useMemo(()=>buildReplayDaily(market,daily,visibleCursor),[market,daily,visibleCursor]);
    const replayIsWeighted=session?.data_source==='weighted';
    const weeklyDaily=replayIsWeighted?daily:weeklyReference?.daily;
    const weeklyMarket=replayIsWeighted?market:weeklyReference?.market;
    const clockAtBarEnd=session?.data_provider==='akshare' && !session.synthesize_60;
    const weeklyView=useMemo(()=>buildWeightedReplayWeekly(weeklyDaily,weeklyMarket,replayTime,clockAtBarEnd),
        [weeklyDaily,weeklyMarket,replayTime,clockAtBarEnd]);
    const hourChartEvents=useMemo(()=>({legendselectchanged:event=>setHourLegend(event.selected)}),[]);
    const retryDaily=()=>loadDaily(session.symbol,market.dates[market.start_index].slice(0,10),
        session.data_provider,session.data_source,controller.current);
    const retryWeekly=()=>replayIsWeighted?retryDaily():loadWeeklyReference(session,market.dates[market.start_index].slice(0,10),controller.current);
    const canStepBackward=Boolean(market && !loading && visibleCursor>market.start_index);
    const canStepForward=Boolean(market && !loading && (!atEnd || reviewing));
    const stepBackward = useCallback(()=>{
        if (!canStepBackward) return;
        setPlaying(false);
        setReviewCursor(current=>Math.max(market.start_index,(current ?? cursor)-1));
    },[canStepBackward,market,cursor]);
    const stepForward = useCallback(()=>{
        if (!canStepForward) return;
        setPlaying(false);
        if (reviewing) {
            setReviewCursor(current=>current!==null && current+1<cursor ? current+1 : null);
            return;
        }
        advanceReplay();
    },[canStepForward,reviewing,cursor,advanceReplay]);
    useEffect(()=>{
        if (!market || loading) return;
        const onKeyDown=event=>{
            if (event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
            if (event.key!=='ArrowLeft' && event.key!=='ArrowRight') return;
            if (event.target instanceof Element && event.target.closest(
                'input,textarea,select,[contenteditable],[role="combobox"],[role="slider"],[role="menu"],[role="listbox"],[role="dialog"],[role="tablist"],[role="radiogroup"]',
            )) return;
            event.preventDefault();
            if (event.key==='ArrowLeft') stepBackward();
            else stepForward();
        };
        window.addEventListener('keydown',onKeyDown);
        return ()=>window.removeEventListener('keydown',onKeyDown);
    },[market,loading,stepBackward,stepForward]);
    const executeOrder = (execute, details = {}) => {
        if (reviewing) return;
        setPlaying(false);
        try {
            const next=execute(account,{
                price, multiplier:market.multiplier, marginRate:session.margin_rate,
                fee:session.fee, date:market.dates[cursor], ...details,
            });
            setReplay({cursor,account:next});
            if (!account.position || !next.position) setLots(1);
        } catch(error) {
            message.error(error.message);
        }
    };
    const changeStop = (stopPrice,stopLots = null) => {
        if (!position || reviewing) return;
        setPlaying(false);
        try {
            const next=updatePositionStop(account,stopPrice,price,stopLots);
            setReplay({cursor,account:next});
            setStopDraft(stopPrice);
            setStopLotsDraft(stopLots);
        } catch (error) {
            message.error(error.message);
        }
    };
    const changeQuickPanel = (panel,open) => setQuickPanel(current=>open?panel:current===panel?null:current);
    const stopControlProps={position,reviewing,stopDraft,setStopDraft,stopLotsDraft,setStopLotsDraft,changeStop};
    const orderControls=view && <SimulationOrderControls price={price} date={market.dates[cursor]}
        multiplier={market.multiplier} marginRate={session.margin_rate} available={view.available}
        reviewing={reviewing} position={position} stopFilled={stopFilled}
        lots={lots} setLots={setLots} executeOrder={executeOrder}>
        {position && <SimulationStopControls {...stopControlProps}/>}
    </SimulationOrderControls>;
    const columns=[{title:'时间',dataIndex:'date',width:165},{title:'操作',dataIndex:'action',width:100,render:(action,order)=><Tag color={order.stopPrice!=null?'orange':action.includes('多')?'red':'green'}>{simulationActionLabel(order)}</Tag>},
        {title:'成交价',dataIndex:'price',width:100},{title:'手数',dataIndex:'size',width:70},{title:'手续费',dataIndex:'fee',width:100,render:money},
        {title:'本次净盈亏',dataIndex:'pnl',width:120,render:v=>v==null?'—':<span style={{color:color(v)}}>{money(v)}</span>}];
    return <div className="sim-market">
        <div className="sim-hero"><div><div className="sim-eyebrow"><FundViewOutlined/> HISTORICAL REPLAY</div><h1>模拟交易盘面</h1><p>回到历史行情，逐根观察走势，练习开仓和平仓。</p></div><span>60 MIN / REPLAY</span></div>
        {catalogError&&<Alert type="error" showIcon message={catalogError}/>}
        <Card className="sim-card" title="模拟设置">
            <Form form={form} layout="vertical" onFinish={start} initialValues={{data_provider:'tqsdk',data_source_mode:'contract',start_date:dayjs().subtract(30,'day'),initial_cash:100000,margin_rate:10,fee:0,synthesize_60:false}}>
                <Row gutter={[16,0]}>
                    <Col xs={24} md={12} xl={8}><DataProviderSelect form={form} contractOnly={!!contractRange}/></Col>
                    <Col xs={24} md={8} xl={4}><Form.Item name="symbol" label="交易品种" rules={[{required:true,message:'请选择品种'}]}><Select showSearch optionFilterProp="label" options={symbols.map(x=>({value:x.code,label:x.name}))}/></Form.Item></Col>
                    <Col xs={24} md={8} xl={4}><Form.Item name="data_source_mode" label="合约类型"><Select onChange={changeMode} options={[{value:'contract',label:'具体合约（可选）'},{value:'weighted',label:'加权指数'},{value:'main',label:'主力连续'}]}/></Form.Item></Col>
                    {mode==='contract' && <Col xs={24} md={8} xl={4}>
                        <Form.Item name="contract_month" htmlFor={null} label={<ContractMonthLabel label="具体合约（可选）"/>}
                            extra={contractError && <span>{contractError} <Button type="link" size="small" onClick={()=>setContractReload(value=>value+1)}>重试</Button></span>}>
                            <Select aria-label="具体合约（可选）" allowClear showSearch optionFilterProp="label" placeholder="未选择时使用主力连续"
                                loading={contractsLoading} options={filterContractMonthOptions(contracts,only159Contracts)}
                                notFoundContent={contractsLoading?'正在加载合约…':contractError?'合约加载失败':'暂无可用合约'}
                                onChange={changeContract}/>
                        </Form.Item>
                    </Col>}
                    <Col xs={24} md={8} xl={4}><Form.Item name="start_date" label="模拟开始日期" rules={[{required:true,message:'请选择开始日期'}]} extra={contractRange ? `默认 ${contractRange.start_date}，结束 ${contractRange.end_date}；开始日期可调整` : undefined}><DatePicker style={{width:'100%'}} disabledDate={date=>!!contractRange && date && date.isAfter(dayjs(contractRange.end_date),'day')}/></Form.Item></Col>
                    <Col xs={24} md={8} xl={4}><Form.Item name="initial_cash" label="初始资金（元）" rules={[{required:true,type:'number',min:1}]}><InputNumber min={1} style={{width:'100%'}}/></Form.Item></Col>
                    <Col xs={12} md={8} xl={3}><Form.Item name="margin_rate" label="保证金率（%）" rules={[{required:true,type:'number',min:0.01,max:100}]}><InputNumber min={0.01} max={100} style={{width:'100%'}}/></Form.Item></Col>
                    <Col xs={12} md={8} xl={3}><Form.Item name="fee" label="单边手续费（元/手）" rules={[{required:true,type:'number',min:0}]}><InputNumber min={0} style={{width:'100%'}}/></Form.Item></Col>
                    <Col xs={24} md={12} xl={12} className="sim-start"><Button type="primary" size="large" htmlType="submit" loading={loading} disabled={saving} icon={<PlayCircleOutlined/>}>加载行情并开始</Button></Col>
                </Row>
                {mode==='weighted' && provider==='akshare' && <Alert type="warning" showIcon message="新浪来源暂不支持模拟加权指数，请选择天勤或掘金" style={{marginBottom:12}}/>}
            </Form>
            <Typography.Text type="secondary">按所选行情供应商的已完成 K 线回放；调整设置后请重新加载。开始日期之前的行情用于指标预热。选择具体合约时默认使用合约回测开始日期，可自行调整。</Typography.Text>
        </Card>
        {!market ? <Card className="sim-card sim-empty"><Empty description="选择品种和日期，加载历史行情后开始模拟"/></Card> : <>
            {market.analysis_window && <Alert type="info" showIcon message={`合约回放窗口：${market.analysis_window.start} ～ ${market.analysis_window.end}`} description="仅回放窗口内的行情；更早数据用于均线和 MACD 预热。"/>}
            <div className="sim-save-bar">
                <Typography.Text type="secondary" role="status">
                    {saving?'正在记录本次模拟…':reviewing?'回到最新回放位置后可记录':alreadyRecorded?'本次进度已记录':savedSnapshot?'有未记录的变更':'点击「记录模拟」保存当前进度与成交'}
                </Typography.Text>
                <Space wrap>
                    {savedSnapshot && <Link to={`/simulation-history/${session.id}`}>查看已保存记录</Link>}
                    <Button type="primary" icon={<SaveOutlined/>} loading={saving} disabled={loading || reviewing || alreadyRecorded} onClick={recordSimulation}>记录模拟</Button>
                </Space>
            </div>
            {saveError && <Alert type="error" showIcon message="模拟记录保存失败" description={saveError}/>}
            <div className="sim-stats">
                <div><span>{reviewing?'最新交易权益':'账户权益'}</span><strong>{money(view.equity)}</strong><small>初始 {money(session.initial_cash)}</small></div>
                <div><span>{reviewing?'最新可用资金':'可用资金'}</span><strong>{money(view.available)}</strong><small>占用保证金 {money(view.margin)}</small></div>
                <div><span>{reviewing?'回看浮动盈亏':'浮动盈亏'}</span><strong style={{color:color(floating)}}>{money(floating)}</strong>
                    <small>{reviewing ? (reviewPosition ? `当时持${reviewPosition.direction===1?'多':'空'} ${reviewPosition.size} 手 · 均价 ${money(reviewPosition.price)}` : '当时空仓') : '按当前收盘价计算'}</small></div>
                <div><span>{reviewing?'回看收盘价':'当前价格'}</span><strong>{money(visiblePrice)}</strong><small>{session.symbol} · {replayTime}</small></div>
            </div>
            <Row gutter={[16,16]}><Col xs={24} xl={17} xxl={18}><Card className="sim-card sim-chart" title={<Space><span>行情回放</span><Tag color="blue">{session.symbol}</Tag><Tag>60分钟</Tag><Tag>{market.data_info.provider_name}</Tag><Tag>{session.data_source==='weighted'?'加权指数':market.analysis_window?'具体合约':'主力连续'}</Tag></Space>} extra={<span className="sim-progress">{visibleCursor-market.start_index+1} / {market.dates.length-market.start_index} 根</span>}>
                {missingHourAverages.length>0 && <Alert type="warning" showIcon style={{marginBottom:12}} message="均线预热数据不足"
                    description={`${missingHourAverages.join('、')}将在累积足够的 60 分钟 K 线后显示。`}/>}
                <div className="sim-controls"><Space wrap>
                    <Button icon={<StepBackwardOutlined/>} disabled={!canStepBackward} onClick={stepBackward} title="快捷键 ←" aria-keyshortcuts="ArrowLeft">上一根</Button>
                    <Button icon={<StepForwardOutlined/>} disabled={!canStepForward} onClick={stepForward} title="快捷键 →" aria-keyshortcuts="ArrowRight">下一根</Button>
                    {reviewing && <Button onClick={()=>setReviewCursor(null)}>回到最新</Button>}
                    <Button type="primary" ghost disabled={reviewing || atEnd} icon={playing?<PauseCircleOutlined/>:<PlayCircleOutlined/>} onClick={()=>setPlaying(v=>!v)}>{playing?'暂停':'自动播放'}</Button>
                    <Select value={speed} onChange={setSpeed} style={{width:110}} options={[{value:1500,label:'慢速'},{value:800,label:'正常'},{value:300,label:'快速'}]}/>
                    <Button icon={<ReloadOutlined/>} disabled={saving || loading} onClick={()=>resetReplay(market,session)}>重新模拟</Button>
                    <SimulationActionPopover label="模拟下单" title="快捷模拟下单" type="primary"
                        open={quickPanel==='order'} onOpenChange={open=>changeQuickPanel('order',open)}>
                        {orderControls}
                    </SimulationActionPopover>
                    <div className="sim-trade-shortcuts" role="group" aria-label="下单快捷按钮">
                        <label htmlFor="sim-shortcut-lots">手数</label>
                        <InputNumber id="sim-shortcut-lots" min={1} max={MAX_POSITION_LOTS} precision={0} value={lots}
                            onChange={setLots} disabled={reviewing} style={{width:76}}/>
                        <SimulationTradeButtons compact position={position} lots={lots} reviewing={reviewing} executeOrder={executeOrder}/>
                        {position && <SimulationActionPopover label="止损" title="快捷止损" disabled={reviewing}
                            open={quickPanel==='stop'} onOpenChange={open=>changeQuickPanel('stop',open)}>
                            <SimulationStopControls compact {...stopControlProps}/>
                        </SimulationActionPopover>}
                    </div>
                </Space>
                    <span role="status">{reviewing ? (reviewPosition ? <>回看浮动盈亏 <b style={{color:color(floating)}}>{money(floating)} 元</b></> : '回看中 · 当时空仓')
                        : atEnd?'已到最后一根行情':'未来行情尚未显示'}</span></div>
                <ReactECharts option={option} notMerge onEvents={hourChartEvents} style={{height:570}}/>
                <SimulationEntryLedger orders={orderHistory}/>
            </Card></Col><Col xs={24} xl={7} xxl={6}><div className="sim-side-stack">
                <SynchronizedCandleCard key={`daily-${session.id}`} data={dailyView} loading={dailyLoading} error={dailyError} onRetry={retryDaily}/>
                <SynchronizedCandleCard weekly data={weeklyView} loading={replayIsWeighted?dailyLoading:weeklyReference?.loading}
                    error={replayIsWeighted?dailyError:weeklyReference?.error} onRetry={retryWeekly} referenceProvider={session.data_provider}
                    intradayLoading={weeklyReference?.intradayLoading} intradayError={weeklyReference?.intradayError}/>
                <Card className="sim-card sim-order" title="模拟下单" extra={<Tag color="processing">模拟</Tag>}>
                {orderControls}
            </Card></div></Col></Row>
            <Card className="sim-card" title="模拟成交记录" extra={`${account.orders.length} 笔`}><Table rowKey={(_,index)=>index} columns={columns} dataSource={account.orders} pagination={{pageSize:8,hideOnSinglePage:true}} scroll={{x:650}} locale={{emptyText:'暂无模拟成交'}}/></Card>
            <Alert type="info" showIcon message="模拟口径" description="按所选来源的 K 线时间回放，手动下单按收盘价成交，止损单按触发价或跳空开盘价成交。净盈亏包含开平仓手续费，保证金按当前价格估算，不另计滑点、不自动强平。点「记录模拟」保存当前进度、持仓和成交，同一次模拟再次记录会更新原条目。离开页面后可查看已保存记录。"/>
        </>}
    </div>;
}
