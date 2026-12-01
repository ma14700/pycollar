import React, {useEffect, useMemo, useRef, useState} from 'react';
import {Alert, Button, Drawer, Empty, Form, Input, Segmented, Skeleton, Tag, Typography, message} from 'antd';
import api from '../../utils/api';
import ThemedChart from '../../components/ThemedChart';
import {useTheme} from '../../context/ThemeContext';
import {getChartPalette} from '../../utils/chartTheme';
import {buildKlineIndicatorPanels} from '../../utils/klineIndicators';
import {candleRange} from '../../utils/replayDaily';
import {legacyMainNoteChart, noteChartKeys, recoverNoteCharts} from '../../utils/replayNoteCharts';
import {randomId} from '../../utils/randomId.js';
import './BacktestNotes.css';

const decimal=new Intl.NumberFormat('zh-CN',{maximumFractionDigits:8});
const providerNames={tqsdk:'天勤',gm:'掘金',tdx:'通达信',akshare:'新浪'};
const metrics=[['MA20','ma20'],['MA55','ma55'],['MA144','ma144'],['DIF','dif'],['DEA','dea'],['MACD','macd'],['DKX','dkx'],['MADKX','madkx']];

export const noteNumber=value=>Number.isFinite(value) ? decimal.format(value) : '—';

const averages=[['MA20','ma20','#e5a637'],['MA55','ma55','#6c86df'],['MA144','ma144','#bf5f9c']];

function SnapshotChart({data,period}) {
    const {isDark}=useTheme();
    const option=useMemo(()=>{
        const palette=getChartPalette(isDark);
        const {dates,ohlc,dif,dea,macd}=data;
        const panels=buildKlineIndicatorPanels({dates,values:ohlc,macd:{dif,dea,hist:macd}});
        const startValue=Math.max(0,dates.length-70);
        const endValue=dates.length-1;
        return {
            animation:false,
            legend:{type:'scroll',top:3},
            grid:[{left:56,right:18,top:44,height:'49%'},{left:56,right:18,top:'69%',bottom:52}],
            axisPointer:{link:[{xAxisIndex:'all'}]},
            tooltip:{trigger:'axis',axisPointer:{type:'cross'},confine:true,formatter:items=>{
                const index=items[0]?.dataIndex, candle=ohlc[index];
                if (!candle) return '';
                const [open,close,low,high]=candle.map(noteNumber);
                const values=items.filter(item=>item.seriesType!=='candlestick' && Number.isFinite(item.value))
                    .map(item=>`${item.marker} ${item.seriesName} ${noteNumber(item.value)}`);
                return [dates[index],`开盘 ${open}　收盘 ${close}`,`最高 ${high}　最低 ${low}`,
                    `振幅 ${noteNumber(candleRange(candle))} 点`,...values].join('<br/>');
            }},
            xAxis:panels.xAxis.map((axis,index)=>({...axis,boundaryGap:true,
                axisLabel:{show:index===1,hideOverlap:true,formatter:date=>period==='weekly'?date:date.slice(5,16)}})),
            yAxis:panels.yAxis.map((axis,index)=>({...axis,name:index===1?'MACD':'',splitArea:{show:false}})),
            dataZoom:[{type:'inside',xAxisIndex:[0,1],startValue,endValue},
                {type:'slider',xAxisIndex:[0,1],startValue,endValue,height:15,bottom:5}],
            series:[{name:'K 线',type:'candlestick',data:ohlc,
                itemStyle:{color:palette.up,color0:palette.down,borderColor:palette.up,borderColor0:palette.down}},
                ...averages.map(([name,key,color])=>({name,type:'line',data:data[key],
                    showSymbol:data[key].filter(Number.isFinite).length===1,symbolSize:5,itemStyle:{color},lineStyle:{color,width:1.35}})),
                ...panels.series],
        };
    },[data,isDark,period]);
    return <ThemedChart option={option} height={400} chartKey={period}/>;
}

function SnapshotCharts({snapshot}) {
    const [period,setPeriod]=useState('main');
    const [recovery,setRecovery]=useState(null);
    const saved=snapshot.charts;
    const missing=noteChartKeys.some(key=>!saved?.[key]);
    const legacyMain=useMemo(()=>saved?.main ? null : legacyMainNoteChart(snapshot),[saved?.main,snapshot]);
    useEffect(()=>{
        if (!missing) return;
        const controller=new AbortController();
        recoverNoteCharts(snapshot,controller.signal).then(charts=>{
            if (!controller.signal.aborted) setRecovery({charts});
        }).catch(()=>{if (!controller.signal.aborted) setRecovery({charts:{}});});
        return ()=>controller.abort();
    },[missing,snapshot]);

    const options=[{label:`${snapshot.period} 分钟`,value:'main'},{label:'日线',value:'daily'},{label:'加权周线',value:'weekly'}];
    const label=options.find(option=>option.value===period).label;
    const data=saved?.[period] || recovery?.charts[period] || (period==='main' ? legacyMain : null);
    return <div className="replay-note-chart">
        <Segmented aria-label="快照 K 线周期" value={period} onChange={setPeriod} options={options}/>
        {!saved?.[period] && <Typography.Text type="secondary" className="replay-note-chart-source">
            {recovery ? '按记录时点补绘' : '正在读取可用于补绘的历史行情'}
        </Typography.Text>}
        {data ? <div role="img" aria-label={`${label}行情快照`}><SnapshotChart data={data} period={period}/></div>
            : !recovery ? <Skeleton active/> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`该时点的${label}数据暂不可用`}/>}
    </div>;
}

export function ReplayNoteSnapshot({snapshot,showChart=false}) {
    const {candles,indicators,position}=snapshot;
    const candle=candles.at(-1);
    const [open,close,low,high]=candle.ohlc;
    const prices=[['开盘',open],['最高',high],['最低',low],['收盘',close],['振幅（点）',candleRange(candle.ohlc)],['QK（点）',indicators.qk]];

    return <section className="replay-note-snapshot" aria-label="行情快照">
        <div className="replay-note-context">
            <strong>{snapshot.symbol} <time>{candle.date}</time></strong>
            <div>
                <Tag color="blue">{snapshot.period} 分钟{snapshot.synthesize_60?' · 合成':''}</Tag>
                <Tag>{providerNames[snapshot.data_provider]}</Tag>
                <Tag>{snapshot.data_source==='weighted'?'加权指数':/\d{3,4}$/.test(snapshot.symbol)?'具体合约':'主力连续'}</Tag>
            </div>
        </div>
        {showChart && <SnapshotCharts snapshot={snapshot}/>}
        <dl className="replay-note-metrics">
            {prices.map(([name,value])=><div key={name}><dt>{name}</dt><dd>{noteNumber(value)}</dd></div>)}
        </dl>
        <details className="replay-note-indicators">
            <summary>技术指标与持仓</summary>
            <dl className="replay-note-metrics">
                {metrics.map(([label,key])=><div key={key}><dt>{label}</dt><dd>{noteNumber(indicators[key])}</dd></div>)}
            </dl>
            <p>QK 取最近 {indicators.qk_count} 根 K 线的平均振幅。</p>
            <p>{position ? `持${position.direction===1?'多':'空'} ${position.size} 手 · 均价 ${noteNumber(position.price)} · 浮动盈亏 ${noteNumber(position.unrealized)} 元` : '空仓'}</p>
            {position?.stop_price!=null && <p>止损价 {noteNumber(position.stop_price)}</p>}
        </details>
    </section>;
}

export function ReplayNoteDrawer({snapshot,onClose,open=true}) {
    const [noteId]=useState(randomId);
    const [content,setContent]=useState('');
    const [saving,setSaving]=useState(false);
    const [error,setError]=useState('');
    const savingRef=useRef(false);

    const save=async()=>{
        if (savingRef.current || !content.trim()) return;
        savingRef.current=true;
        setSaving(true);
        setError('');
        try {
            await api.put(`/api/backtest-notes/${noteId}`,{content:content.trim(),snapshot});
            message.success('已保存到「回测心得」');
            onClose();
        } catch {
            setError('保存失败，请重试。已输入的文字仍在当前面板。');
        } finally {
            savingRef.current=false;
            setSaving(false);
        }
    };

    return <Drawer title="回测想法" open={open} width="min(560px, 100vw)" placement="right" maskClosable={false}
        closable={!saving} keyboard={!saving} onClose={onClose} extra={<Button type="primary" loading={saving}
            disabled={!content.trim()} onClick={save}>保存心得</Button>}>
        <Form layout="vertical" className="replay-note-form">
            <Form.Item label="交易想法" htmlFor="replay-note-content">
                <Input.TextArea id="replay-note-content" placeholder="记录当时的判断、入场理由或复盘想法" value={content}
                    onChange={event=>setContent(event.target.value)} maxLength={4000} showCount autoSize={{minRows:5,maxRows:10}} disabled={saving}/>
            </Form.Item>
        </Form>
        {error && <Alert showIcon type="error" message={error} className="replay-note-error"/>}
        <ReplayNoteSnapshot snapshot={snapshot}/>
    </Drawer>;
}
