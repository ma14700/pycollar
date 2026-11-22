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
function movingAverage(bars, period) {
    let sum=0;
    return bars.map((bar,index)=>{sum+=bar[1];if(index>=period)sum-=bars[index-period][1];return index+1>=period?sum/period:null;});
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
export function buildReplayDaily(market, daily, cursor) {
    if(!market || !daily || cursor<0 || cursor>=market.dates.length) return null;
    const {day,estimated}=tradingDayInfo(market.dates[cursor],daily.dates);
    const stop=lowerBound(daily.dates,day);
    const dates=daily.dates.slice(0,stop), bars=daily.ohlc.slice(0,stop).map(bar=>bar.slice());
    let first=cursor;
    while(first>0 && replayTradingDay(market.dates[first-1],daily.dates)===day) first--;
    const visible=market.ohlc.slice(first,cursor+1);
    if(!visible.length) return null;
    const current=[visible[0][0],visible.at(-1)[1],Math.min(...visible.map(bar=>bar[2])),Math.max(...visible.map(bar=>bar[3]))];
    dates.push(day);bars.push(current);
    return {day,dates,ohlc:bars,ma20:movingAverage(bars,20),ma55:movingAverage(bars,55),
        ...calculateMacd(bars),...calculateDkx(bars),currentBars:visible.length,estimated};
}
