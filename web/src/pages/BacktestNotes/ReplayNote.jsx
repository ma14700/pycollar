import React, {useMemo, useRef, useState} from 'react';
import {Alert, Button, Drawer, Form, Input, Tag, message} from 'antd';
import api from '../../utils/api';
import ThemedChart from '../../components/ThemedChart';
import {useTheme} from '../../context/ThemeContext';
import {getChartPalette} from '../../utils/chartTheme';
import {candleRange} from '../../utils/replayDaily';
import {randomId} from '../../utils/randomId.js';
import './BacktestNotes.css';

const decimal=new Intl.NumberFormat('zh-CN',{maximumFractionDigits:8});
const providerNames={tqsdk:'天勤',gm:'掘金',akshare:'新浪'};
const metrics=[['MA20','ma20'],['MA55','ma55'],['MA144','ma144'],['DIF','dif'],['DEA','dea'],['MACD','macd'],['DKX','dkx'],['MADKX','madkx']];

export const noteNumber=value=>Number.isFinite(value) ? decimal.format(value) : '—';

function SnapshotChart({candles}) {
    const {isDark}=useTheme();
    const option=useMemo(()=>{
        const palette=getChartPalette(isDark);
        return {
            animation:false,
            grid:{left:54,right:16,top:16,bottom:36},
            tooltip:{trigger:'axis',axisPointer:{type:'cross'},confine:true,formatter:items=>{
                const candle=candles[items[0]?.dataIndex];
                if (!candle) return '';
                const [open,close,low,high]=candle.ohlc.map(noteNumber);
                return `${candle.date}<br/>开盘 ${open}　收盘 ${close}<br/>最高 ${high}　最低 ${low}`;
            }},
            xAxis:{type:'category',data:candles.map(candle=>candle.date),axisLabel:{hideOverlap:true,formatter:date=>date.slice(5,16)}},
            yAxis:{type:'value',scale:true,splitNumber:4},
            series:[{type:'candlestick',data:candles.map(candle=>candle.ohlc),
                itemStyle:{color:palette.up,color0:palette.down,borderColor:palette.up,borderColor0:palette.down}}],
        };
    },[candles,isDark]);
    return <ThemedChart option={option} height={245}/>;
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
        {showChart && <div className="replay-note-chart" role="img" aria-label={`保存时最近 ${candles.length} 根 K 线`}>
            <SnapshotChart candles={candles}/>
        </div>}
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

export function ReplayNoteDrawer({snapshot,onClose}) {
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

    return <Drawer title="回测想法" open width="min(560px, 100vw)" placement="right" maskClosable={false}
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
