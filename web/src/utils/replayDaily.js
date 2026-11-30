import {calculateDkx} from './dkx.js';

// Construct the in-progress daily bar only from candles already revealed by replay.
function shiftDay(day, offset) {
    const value=new Date(`${day}T00:00:00Z`);
    value.setUTCDate(value.getUTCDate()+offset);
    return value.toISOString().slice(0,10);
}
function nextWeekday(day) {
    const value=new Date(`${day}T00:00:00Z`);
    do { value.setUTCDate(value.getUTCDate()+1); } while (value.getUTCDay()===0 || value.getUTCDay()===6);
    return value.toISOString().slice(0,10);
}
function lowerBound(dates, value) {
    let lo=0,hi=dates.length;
    while(lo<hi){const mid=(lo+hi)>>1;if(dates[mid]<value)lo=mid+1;else hi=mid;}
    return lo;
}
function lastCompletedIndex(ends, availableAt) {
    let lo=0, hi=ends.length;
    while (lo<hi) {
        const mid=(lo+hi)>>1;
        if (ends[mid]<=availableAt) lo=mid+1;
        else hi=mid;
    }
    return lo-1;
}
function tradingDayInfo(timestamp, dailyDates) {
    const day=timestamp.slice(0,10), hour=Number(timestamp.slice(11,13));
    if(hour>=4 && hour<21) return {day, estimated:false};
    // The next actual daily bar provides the trading calendar across holidays.
    const nightStart=hour>=21 ? day : shiftDay(day,-1);
    const next=dailyDates[lowerBound(dailyDates, `${nightStart}~`)];
    return {day:next || nextWeekday(nightStart), estimated:!next};
}
export function replayTradingDay(timestamp, dailyDates) {
    return tradingDayInfo(timestamp,dailyDates).day;
}
export function candleRange([,,low,high]) {
    return Math.abs(high-low);
}
export function replayRangeAverage(bars,cursor) {
    const sampleSize=50;
    const first=Math.max(0,cursor-sampleSize+1);
    const count=cursor-first+1;
    if (!bars?.[cursor] || count<1) return {points:null,count:0};
    let total=0;
    for (let index=first;index<=cursor;index++) total+=candleRange(bars[index]);
    return {points:total/count,count};
}
export function movingAverage(bars, period, minBars=period) {
    let sum=0;
    return bars.map((bar,index)=>{
        sum+=bar[1];
        if (index>=period) sum-=bars[index-period][1];
        const count=Math.min(index+1,period);
        return count>=minBars ? sum/count : null;
    });
}
// Match the 12/26/9 EMA convention used by the 60-minute replay backend.
function exponentialAverage(values, period) {
    const alpha=2/(period+1);
    let average=null, count=0;
    return values.map(value=>{
        if(value==null || !Number.isFinite(value)) return null;
        average=average==null ? value : alpha*value+(1-alpha)*average;
        count++;
        return count>=period ? average : null;
    });
}
function calculateMacd(bars) {
    const closes=bars.map(bar=>bar[1]);
    const fast=exponentialAverage(closes,12), slow=exponentialAverage(closes,26);
    const dif=closes.map((_,i)=>fast[i]==null || slow[i]==null ? null : fast[i]-slow[i]);
    const dea=exponentialAverage(dif,9);
    const macd=dif.map((value,i)=>value==null || dea[i]==null ? null : 2*(value-dea[i]));
    return {dif,dea,macd};
}

export function replayIndicators(bars,ma144MinBars=144) {
    return {ma20:movingAverage(bars,20),ma55:movingAverage(bars,55),ma144:movingAverage(bars,144,ma144MinBars),
        ...calculateMacd(bars),...calculateDkx(bars)};
}

function visibleDailyCandles(market,daily,timestamp,cursor) {
    const {day,estimated}=tradingDayInfo(timestamp,daily.dates);
    const stop=lowerBound(daily.dates,day);
    const dates=daily.dates.slice(0,stop), bars=daily.ohlc.slice(0,stop).map(bar=>bar.slice());
    const latest=market?.dates[cursor];
    if (!latest || replayTradingDay(latest,daily.dates)!==day) {
        return {day,dates,ohlc:bars,currentBars:0,estimated};
    }
    let first=cursor;
    while(first>0 && replayTradingDay(market.dates[first-1],daily.dates)===day) first--;
    const visible=market.ohlc.slice(first,cursor+1);
    const current=[visible[0][0],visible.at(-1)[1],Math.min(...visible.map(bar=>bar[2])),Math.max(...visible.map(bar=>bar[3]))];
    dates.push(day);bars.push(current);
    return {day,dates,ohlc:bars,currentBars:visible.length,estimated};
}

export function buildReplayDaily(market,daily,cursor) {
    const timestamp=market?.dates[cursor];
    if (!daily || !timestamp) return null;
    const visible=visibleDailyCandles(market,daily,timestamp,cursor);
    return {...visible,...replayIndicators(visible.ohlc,1)};
}

export function buildReplayHourly(market,cursor) {
    if (!market?.hour_slots?.length) return null;
    const dates=[], ohlc=[];
    let currentBars=0;
    for (const slot of market.hour_slots) {
        if (slot.ranges[0][0]>cursor) break;
        let merged=null, count=0;
        for (const [first,end] of slot.ranges) {
            const stop=Math.min(end,cursor+1);
            for (let index=first;index<stop;index++) {
                const [open,close,low,high]=market.ohlc[index];
                if (merged) {
                    merged[1]=close;
                    merged[2]=Math.min(merged[2],low);
                    merged[3]=Math.max(merged[3],high);
                } else {
                    merged=[open,close,low,high];
                }
                count++;
            }
        }
        dates.push(slot.date);
        ohlc.push(merged);
        currentBars=count;
    }
    return dates.length ? {dates,ohlc,...replayIndicators(ohlc),currentBars} : null;
}

function replayWeekEnd(day) {
    const daysSinceMonday=(new Date(`${day}T00:00:00Z`).getUTCDay()+6)%7;
    return shiftDay(day,4-daysSinceMonday);
}

export function buildWeightedReplayWeekly(daily,market,timestamp,clockAtBarEnd=false,availableAt,periodMinutes=60) {
    if (!daily || !timestamp) return null;
    if (Number.isFinite(availableAt) && market?.bar_end_ms?.length && market.bar_end_ms.length===market.dates.length) {
        const last=lastCompletedIndex(market.bar_end_ms,availableAt);
        return buildReplayWeekly(visibleDailyCandles(market,daily,timestamp,last));
    }
    let limit=timestamp;
    if (clockAtBarEnd) {
        // A Sina bar is stamped at the end. Its TqSdk reference uses bar starts.
        const time=new Date(`${timestamp.replace(' ','T')}Z`);
        time.setUTCMinutes(time.getUTCMinutes()-periodMinutes);
        limit=time.toISOString().slice(0,19).replace('T',' ');
    }
    const last=market ? lowerBound(market.dates,`${limit}~`)-1 : -1;
    return buildReplayWeekly(visibleDailyCandles(market,daily,timestamp,last));
}

export function buildReplayWeekly(dailyView) {
    if (!dailyView?.dates.length) return null;
    const dates=[], bars=[];
    let tradingDays=0;
    // Historical daily bars and the in-progress replay day share the trading calendar.
    dailyView.dates.forEach((day,index)=>{
        const friday=replayWeekEnd(day);
        const [open,close,low,high]=dailyView.ohlc[index];
        if (friday!==dates.at(-1)) {
            dates.push(friday);
            bars.push([open,close,low,high]);
            tradingDays=1;
        } else {
            const previous=bars.at(-1);
            previous[1]=close;
            previous[2]=Math.min(previous[2],low);
            previous[3]=Math.max(previous[3],high);
            tradingDays++;
        }
    });
    const lastWeek=dates.at(-1);
    const weekEnd=dailyView.day ? replayWeekEnd(dailyView.day) : lastWeek;
    return {dates,ohlc:bars,...replayIndicators(bars),weekStart:shiftDay(weekEnd,-4),weekEnd,
        tradingDays:lastWeek===weekEnd?tradingDays:0,currentBars:dailyView.currentBars,estimated:dailyView.estimated};
}
