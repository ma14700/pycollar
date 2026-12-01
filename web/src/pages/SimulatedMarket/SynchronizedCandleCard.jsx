import React, {memo, useMemo, useState} from 'react';
import {Alert, Button, Card, Empty, Tag} from 'antd';
import RegisteredChart from '../../components/RegisteredChart';
import {defaultReplayLegend, replayAverages, synchronizedChartOption} from './candleCharts';
import {money} from './replayFormat';

const synchronizedLabels={
    hourly:['60分钟线','60分K','5分钟合成'],
    daily:['日线','日K','日线'],
    weekly:['周线','周K','加权周线'],
};

export default memo(function SynchronizedCandleCard({data,period='daily',sourceMinutes='60',loading,error,onRetry,referenceProvider,intradayLoading,intradayError}) {
    const [legend,setLegend]=useState(defaultReplayLegend);
    const weekly=period==='weekly', daily=period==='daily';
    const [periodLabel,candleName,badge]=synchronizedLabels[period];
    const option=useMemo(()=>data ? synchronizedChartOption(data,candleName,legend,daily) : null,[data,candleName,legend,daily]);
    const chartEvents=useMemo(()=>({legendselectchanged:event=>setLegend(current=>({...current,...event.selected}))}),[]);
    const latestAverages=data ? replayAverages.map(average=>({...average,value:data[average.key].at(-1)})) : [];
    const needsWarmup=latestAverages.some(average=>average.value==null);
    const dailyMa144Warming=daily && data && data.dates.length<144 && legend.MA144!==false;
    const retryLabel=weekly?'重新加载加权行情':'重新加载日线';
    const progress=weekly ? (data?.tradingDays ? `进行中 · 已计入 ${data.tradingDays} 个交易日` : '本周暂无已完成行情')
        : `已计入 ${data?.currentBars} 根${sourceMinutes}分钟线`;
    const note=weekly ? `使用${{gm:'掘金',tdx:'通达信',tqsdk:'天勤'}[referenceProvider] || '天勤'}加权行情，随回放更新。`
        : daily ? `当日日线由已回放的${sourceMinutes}分钟线合成，夜盘归入对应交易日。`
        : '由已回放的5分钟线按交易时段合成。';
    return <Card className={`sim-card sim-sync-chart sim-${period}`} title={`同步${periodLabel}`} extra={<Tag color="blue">{badge}</Tag>}>
        {loading ? <div className="sim-sync-placeholder">正在加载{periodLabel}…</div>
            : error ? <Alert type="warning" showIcon message={`${periodLabel}暂不可用`}
                description={<><div>{error}</div><Button type="link" size="small" onClick={onRetry}>{retryLabel}</Button></>}/>
            : data ? <>
                <div className="sim-sync-caption">
                    <strong>{weekly?`${data.weekStart} ～ ${data.weekEnd}`:daily?data.day:data.dates.at(-1)?.slice(0,16)}{data.estimated?'（暂估）':''}</strong>
                    <span>{progress}</span>
                </div>
                <div className="sim-sync-averages" role="group" aria-label={`${periodLabel}均线`}>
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
                    {daily && ` 最早日 K 为 ${data.dates[0]}。`}
                </div>}
                {dailyMa144Warming && <div className="sim-sync-warmup">
                    MA144 预热（{data.dates.length}/144 根）。虚线按已有日 K 收盘价均值绘制。
                </div>}
                <RegisteredChart option={option} notMerge onEvents={chartEvents} style={{height:310}}/>
                <div className="sim-sync-note">
                    {note}
                    {weekly && !data.currentBars && (intradayLoading?' 正在加载当日加权行情。':' 当前计入已完成交易日。')}
                    {data.estimated?' 暂无后续交易日历，夜盘日期暂估。':''}
                </div>
            </> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`暂无${periodLabel}数据`}/>}
        {!loading && !error && intradayError && <Alert type="warning" showIcon message="当日加权行情暂不可用"
            description={<><div>{intradayError}</div><Button type="link" size="small" onClick={onRetry}>{retryLabel}</Button></>}/>}
    </Card>;
});
