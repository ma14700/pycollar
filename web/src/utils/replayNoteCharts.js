import api from './api.js';
import {buildReplayDaily, buildWeightedReplayWeekly, replayIndicators} from './replayDaily.js';

const indicatorKeys=['ma20','ma55','ma144','dif','dea','macd'];
export const noteChartKeys=['main','daily','weekly'];

export function captureNoteChart(data,end=data?.dates.length) {
    if (!end) return null;
    const first=Math.max(0,end-120);
    return Object.fromEntries(['dates','ohlc',...indicatorKeys].map(key=>[key,data[key].slice(first,end)]));
}

function noteMarket(snapshot,history) {
    const first=snapshot.candles[0].date;
    const earlier=history?.dates.findIndex(date=>date>=first) ?? 0;
    const end=earlier<0?history?.dates.length:earlier;
    return {
        dates:[...(history?.dates.slice(0,end) || []),...snapshot.candles.map(candle=>candle.date)],
        ohlc:[...(history?.ohlc.slice(0,end) || []),...snapshot.candles.map(candle=>candle.ohlc)],
    };
}

export function legacyMainNoteChart(snapshot,history) {
    const market=noteMarket(snapshot,history);
    const indicators=replayIndicators(market.ohlc);
    for (const key of indicatorKeys) {
        if (snapshot.indicators[key]!=null) indicators[key][market.dates.length-1]=snapshot.indicators[key];
    }
    return captureNoteChart({...market,...indicators});
}

export async function recoverNoteCharts(snapshot,signal) {
    const saved=snapshot.charts || {};
    const weighted=snapshot.data_source==='weighted';
    const request={symbol:snapshot.symbol, data_provider:snapshot.data_provider, data_source:snapshot.data_source,
        start_date:snapshot.candles[0].date.slice(0,10)};
    const intraday={period:snapshot.period,synthesize_60:snapshot.synthesize_60};
    const reference={...request,symbol:snapshot.symbol.replace(/\d+$/,'0'),data_source:'weighted',
        data_provider:snapshot.data_provider==='akshare'?'tqsdk':snapshot.data_provider};
    const fetch=async (options,daily=false)=>{
        try {
            const {data}=await api.post(daily?'/api/simulated-market/daily':'/api/simulated-market',
                daily?options:{...options,...intraday},{signal});
            return data;
        } catch {
            return null;
        }
    };
    const needsOwnDaily=!saved.daily || (!saved.weekly && weighted);
    const needsWeighted=!saved.weekly && !weighted;
    const [history,daily,weightedDaily,weightedMarket]=await Promise.all([
        (!saved.main || needsOwnDaily) ? fetch(request) : null,
        needsOwnDaily ? fetch(request,true) : null,
        needsWeighted ? fetch(reference,true) : null,
        needsWeighted ? fetch(reference) : null,
    ]);
    if (signal.aborted) return {};
    const market=noteMarket(snapshot,history);
    const cursor=market.dates.length-1;
    const recovered={};
    if (!saved.main) recovered.main=legacyMainNoteChart(snapshot,history);
    if (!saved.daily) recovered.daily=captureNoteChart(buildReplayDaily(market,daily,cursor));
    if (!saved.weekly) {
        const timestamp=market.dates[cursor];
        const availableAt=snapshot.candle_end_ms ?? history?.bar_end_ms?.[history.dates.indexOf(timestamp)];
        const weekly=buildWeightedReplayWeekly(weighted?daily:weightedDaily,weighted?market:weightedMarket,
            timestamp,!weighted && snapshot.data_provider==='akshare' && !snapshot.synthesize_60,availableAt,Number(snapshot.period));
        recovered.weekly=captureNoteChart(weekly);
    }
    return recovered;
}
