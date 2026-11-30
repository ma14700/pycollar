import test from 'node:test';
import assert from 'node:assert/strict';
import {buildReplayDaily,buildReplayHourly,buildReplayWeekly,buildWeightedReplayWeekly,candleRange,replayRangeAverage,replayTradingDay} from '../src/utils/replayDaily.js';

test('weekly reference uses completed bars even when both feeds share a start label', () => {
    const daily={dates:['2026-11-19','2026-11-20'],ohlc:[[100,104,98,105],[104,106,103,108]]};
    const weighted={dates:['2026-11-20 10:00:00','2026-11-20 11:15:00'],bar_end_ms:[1000,2000],
        ohlc:[[104,105,100,106],[105,999,104,999]]};
    const available=buildWeightedReplayWeekly(daily,weighted,'2026-11-20 11:15:00',false,1500);
    assert.equal(available.currentBars,1);
    assert.equal(available.ohlc.at(-1)[1],105);
    assert.equal(buildWeightedReplayWeekly(daily,weighted,'2026-11-20 11:15:00',false,2000).ohlc.at(-1)[1],999);
    assert.equal(buildWeightedReplayWeekly(daily,null,'2026-11-20 11:15:00',false,1500).currentBars,0);
});
import {calculateDkx} from '../src/utils/dkx.js';
import api from '../src/utils/api.js';
import {captureNoteChart,recoverNoteCharts} from '../src/utils/replayNoteCharts.js';

test('QK uses up to 50 candle ranges through the current replay bar',()=>{
    const bars=Array.from({length:60},(_,index)=>[100,100,100,101+index]);
    assert.deepEqual(replayRangeAverage(bars,55),{points:31.5,count:50});
    assert.deepEqual(replayRangeAverage(bars,56),{points:32.5,count:50});
    assert.deepEqual(replayRangeAverage(bars,2),{points:2,count:3});
    assert.deepEqual(replayRangeAverage(undefined,0),{points:null,count:0});
    assert.equal(candleRange([100,101,95,105.5]),10.5);
});

test('saved note chart keeps warmed indicators and ends at the replay cursor',()=>{
    const dates=Array.from({length:180},(_,i)=>new Date(Date.UTC(2026,0,i+1)).toISOString().slice(0,10));
    const view={dates,ohlc:dates.map((_,i)=>[i+1,i+1,i+1,i+1])};
    for (const key of ['ma20','ma55','ma144','dif','dea','macd']) view[key]=dates.map((_,i)=>i);
    const chart=captureNoteChart(view,160);
    assert.equal(chart.dates.length,120);
    assert.equal(chart.dates.at(-1),dates[159]);
    assert.equal(chart.ma144.at(-1),159);
});

test('old notes recover daily and weekly prices only through the recorded replay candle',async()=>{
    const adapter=api.defaults.adapter;
    const day='2026-11-20';
    const dates=[day+' 09:00:00',day+' 10:00:00',day+' 11:00:00'];
    const ohlc=[[100,102,99,103],[102,104,98,105],[104,999,90,999]];
    const daily={dates:['2026-11-19',day,'2026-11-23'],ohlc:[[90,100,89,103],[100,999,80,1000],[999,1000,70,1001]]};
    api.defaults.adapter=async config=>({data:config.url.endsWith('/daily')?daily:{dates,ohlc}});
    try {
        const snapshot={symbol:'JM2701',period:'60',data_provider:'gm',data_source:'main',indicators:{ma55:101},
            candles:[{date:dates[1],ohlc:[102,104,98,106]}]};
        const charts=await recoverNoteCharts(snapshot,new AbortController().signal);
        assert.equal(charts.main.dates.at(-1),dates[1]);
        assert.deepEqual(charts.main.ohlc.at(-1),[102,104,98,106]);
        assert.equal(charts.main.ma55.at(-1),101);
        assert.deepEqual(charts.daily.ohlc.at(-1),[100,104,98,106]);
        assert.deepEqual(charts.weekly.ohlc.at(-1),[90,104,89,105]);
        api.defaults.adapter=async config=>({data:config.url.endsWith('/daily')?daily:{dates,ohlc,bar_end_ms:[1000,2000,3000]}});
        const timed=await recoverNoteCharts({...snapshot,candle_end_ms:1500},new AbortController().signal);
        assert.deepEqual(timed.weekly.ohlc.at(-1),[90,102,89,103]);
    } finally { api.defaults.adapter=adapter; }
});

test('hourly replay aggregates only revealed five-minute bars, including both sides of a break',()=>{
    const market={ohlc:[[100,102,98,104],[102,105,101,107],[1,2,1,1000],[105,108,97,110],[108,113,108,120],[100,999,90,1000]],
        hour_slots:[{date:'2026-11-20 09:00:00',ranges:[[0,1]]},
            {date:'2026-11-20 11:15:00',ranges:[[1,2],[3,5]]},
            {date:'2026-11-20 14:15:00',ranges:[[5,6]]}]};
    const first=buildReplayHourly(market,1);
    assert.deepEqual(first.ohlc,[[100,102,98,104],[102,105,101,107]]);
    const afterBreak=buildReplayHourly(market,4);
    assert.deepEqual(afterBreak.dates,['2026-11-20 09:00:00','2026-11-20 11:15:00']);
    assert.deepEqual(afterBreak.ohlc.at(-1),[102,113,97,120]);
    assert.equal(afterBreak.currentBars,3);
    assert.deepEqual(buildReplayHourly(market,1),first);
    assert.equal(buildReplayHourly(market,5).ohlc.at(-1)[1],999);
});

test('night session advances to next trading date across weekends and holidays',()=>{
    const days=['2026-09-30','2026-10-09','2026-10-12'];
    assert.equal(replayTradingDay('2026-09-30 21:00:00',days),'2026-10-09');
    assert.equal(replayTradingDay('2026-10-09 09:00:00',days),'2026-10-09');
    assert.equal(replayTradingDay('2026-10-09 21:00:00',days),'2026-10-12');
    assert.equal(replayTradingDay('2026-10-12 21:00:00',days),'2026-10-13');
});

test('daily candle evolves only from revealed 60-minute bars and hides future daily data',()=>{
    const daily={dates:['2026-10-08','2026-10-09','2026-10-12'],ohlc:[[80,82,78,84],[100,999,90,1000],[200,300,190,310]]};
    const market={dates:['2026-10-08 21:00:00','2026-10-08 22:00:00','2026-10-09 09:00:00','2026-10-09 10:00:00'],
        ohlc:[[100,102,99,103],[102,104,101,105],[104,101,100,106],[101,190,99,200]]};
    const first=buildReplayDaily(market,daily,0), third=buildReplayDaily(market,daily,2);
    assert.deepEqual(first.dates,['2026-10-08','2026-10-09']);
    assert.deepEqual(first.ohlc.at(-1),[100,102,99,103]);
    assert.deepEqual(third.ohlc.at(-1),[100,101,99,106]);
    assert.equal(third.currentBars,3);
    assert.equal(third.estimated,false);
    assert.ok(!third.ohlc.flat().includes(999));
    assert.ok(!third.ohlc.flat().includes(190));
    assert.deepEqual(first.ma144,[82,92]);
    assert.deepEqual(third.ma144,[82,91.5]);
});

test('partial daily moving averages use preceding daily closes and current close',()=>{
    const dates=Array.from({length:150},(_,i)=>new Date(Date.UTC(2026,0,i+1)).toISOString().slice(0,10));
    const daily={dates,ohlc:dates.map((_,i)=>[i+1,i+1,i+1,i+1])};
    const day=dates[55], market={dates:[`${day} 09:00:00`],ohlc:[[100,100,100,100]]};
    const result=buildReplayDaily(market,daily,0);
    assert.equal(result.ma20.at(-1),(Array.from({length:19},(_,i)=>37+i).reduce((a,b)=>a+b,0)+100)/20);
    assert.equal(result.ma55.at(-1),(Array.from({length:54},(_,i)=>2+i).reduce((a,b)=>a+b,0)+100)/55);
    assert.equal(result.ma144.at(-1),(55*56/2+100)/56);
    const lateDay=dates[143];
    const lateMarket={dates:[`${lateDay} 09:00:00`,`${lateDay} 10:00:00`,`${dates[144]} 09:00:00`],
        ohlc:[[150,150,150,150],[151,160,151,160],[170,170,170,170]]};
    const first=buildReplayDaily(lateMarket,daily,0), next=buildReplayDaily(lateMarket,daily,1);
    assert.equal(first.ma144[142],72);
    assert.equal(first.ma144.at(-1),(143*144/2+150)/144);
    assert.equal(next.ma144.at(-1),(143*144/2+160)/144);
    assert.equal(buildReplayDaily(lateMarket,daily,2).ma144.at(-1),(144*145/2-1+170)/144);
});


test('night dates without a later observed trading day are marked as estimated',()=>{
    const daily={dates:['2026-10-09'],ohlc:[[100,100,100,100]]};
    const market={dates:['2026-10-09 21:00:00'],ohlc:[[100,101,99,102]]};
    const result=buildReplayDaily(market,daily,0);
    assert.equal(result.day,'2026-10-12');
    assert.equal(result.estimated,true);
});

test('Friday night, Saturday after midnight and Monday morning build one daily candle',()=>{
    const daily={dates:['2026-11-20','2026-11-23'],ohlc:[[90,91,89,92],[100,999,80,1000]]};
    const market={dates:['2026-11-20 21:00:00','2026-11-21 00:00:00','2026-11-21 02:00:00','2026-11-23 09:00:00'],
        ohlc:[[100,102,99,103],[102,101,98,105],[101,104,100,106],[104,107,103,108]]};
    for(const [cursor, close, high] of [[1,101,105],[2,104,106],[3,107,108]]){
        const result=buildReplayDaily(market,daily,cursor);
        assert.deepEqual(result.dates,['2026-11-20','2026-11-23']);
        assert.deepEqual(result.ohlc.at(-1),[100,close,98,high]);
        assert.equal(result.currentBars,cursor+1);
    }
    const noCalendar={dates:daily.dates.slice(0,1),ohlc:daily.ohlc.slice(0,1)};
    const estimated=buildReplayDaily(market,noCalendar,2);
    assert.equal(estimated.day,'2026-11-23');
    assert.equal(estimated.estimated,true);
    assert.equal(estimated.currentBars,3);
});


test('daily MACD matches the replay EMA convention and uses only the current visible close',()=>{
    const dates=Array.from({length:60},(_,i)=>new Date(Date.UTC(2026,0,i+1)).toISOString().slice(0,10));
    const daily={dates,ohlc:dates.map((_,i)=>[i+1,i+1,i+1,i+1])};
    const day=dates[55];
    const market={dates:[`${day} 09:00:00`,`${day} 10:00:00`],ohlc:[[100,100,99,101],[100,110,99,111]]};
    const first=buildReplayDaily(market,daily,0), next=buildReplayDaily(market,daily,1);
    assert.equal(first.dif[24],null);
    assert.equal(first.dea[32],null);
    assert.ok(Math.abs(first.dif[25]-5.259225480173228)<1e-10);
    assert.ok(Math.abs(first.dea[33]-5.737527795403894)<1e-10);
    assert.ok(Math.abs(first.macd[33]-0.5971045543844262)<1e-10);
    assert.ok(Math.abs(first.dif.at(-1)-10.329148076023841)<1e-10);
    assert.ok(Math.abs(first.dea.at(-1)-7.438097169799349)<1e-10);
    assert.ok(Math.abs(first.macd.at(-1)-5.782101812448985)<1e-10);
    assert.deepEqual(first.macd.slice(0,-1),next.macd.slice(0,-1));
    assert.notEqual(first.macd.at(-1),next.macd.at(-1));
});

test('DKX uses ascending 20-bar weights and MADKX waits for ten DKX values',()=>{
    const bars=Array.from({length:30},(_,index)=>Array(4).fill(index+1));
    const {dkx,madkx}=calculateDkx(bars);
    assert.ok(dkx.slice(0,19).every(value=>value===null));
    assert.ok(madkx.slice(0,28).every(value=>value===null));
    assert.equal(dkx[19],2870/210);
    assert.ok(Math.abs(madkx[28]-(2870/210+4.5))<1e-10);
    assert.deepEqual(calculateDkx(bars.slice(0,29)).madkx,madkx.slice(0,29));
});

test('daily DKX and MADKX use the revealed OHLC and exclude the official close for the replay day',()=>{
    const dates=Array.from({length:31},(_,index)=>new Date(Date.UTC(2026,0,index+1)).toISOString().slice(0,10));
    const daily={dates,ohlc:dates.map((_,index)=>Array(4).fill(index<29?100:999))};
    const day=dates[29];
    const market={dates:[`${day} 09:00:00`,`${day} 10:00:00`],ohlc:[[100,102,99,104],[102,105,98,107]]};
    const first=buildReplayDaily(market,daily,0), next=buildReplayDaily(market,daily,1);
    const expectedFirst=(100*190+(609/6)*20)/210;
    const expectedNext=(100*190+(620/6)*20)/210;
    assert.ok(Math.abs(first.dkx.at(-1)-expectedFirst)<1e-10);
    assert.ok(Math.abs(next.dkx.at(-1)-expectedNext)<1e-10);
    assert.ok(Math.abs(first.madkx.at(-1)-((900+expectedFirst)/10))<1e-10);
    assert.ok(Math.abs(next.madkx.at(-1)-((900+expectedNext)/10))<1e-10);
    assert.deepEqual(first.dkx.slice(0,-1),next.dkx.slice(0,-1));
});

test('weekly replay includes only completed trading days and the revealed part of the current day',()=>{
    const daily={dates:['2026-11-20','2026-11-23','2026-11-25','2026-11-26'],
        ohlc:[[90,93,88,94],[100,110,95,113],[110,999,70,1000],[999,1000,1,1100]]};
    const market={dates:['2026-11-20 21:00:00','2026-11-25 09:00:00','2026-11-25 10:00:00'],
        ohlc:[[100,106,98,108],[110,113,108,118],[113,116,106,120]]};
    const read=cursor=>buildReplayWeekly(buildReplayDaily(market,daily,cursor));
    const monday=read(0), morning=read(1), next=read(2);
    assert.deepEqual(monday.dates,['2026-11-20','2026-11-27']);
    assert.deepEqual(monday.ohlc,[[90,93,88,94],[100,106,98,108]]);
    assert.equal(monday.tradingDays,1);
    assert.equal(morning.tradingDays,2);
    assert.deepEqual(morning.ohlc.at(-1),[100,113,95,118]);
    assert.deepEqual(next.ohlc.at(-1),[100,116,95,120]);
    assert.equal(next.tradingDays,2);
    assert.equal(next.weekStart,'2026-11-23');
    assert.equal(next.weekEnd,'2026-11-27');
    assert.deepEqual(read(0),monday);
});

test('weekly bars use a Friday label across the year boundary and indicators use weekly closes',()=>{
    const dates=Array.from({length:145},(_,index)=>new Date(Date.UTC(2025,11,15+index*7)).toISOString().slice(0,10));
    const result=buildReplayWeekly({dates,ohlc:dates.map((_,index)=>Array(4).fill(index+1)),estimated:false});
    assert.deepEqual(result.dates.slice(1,4),['2025-12-26','2026-01-02','2026-01-09']);
    assert.equal(result.ma20.at(-1),135.5);
    assert.equal(result.ma55.at(-1),118);
    assert.equal(result.ma144[142],null);
    assert.equal(result.ma144[143],72.5);
    assert.equal(result.ma144[144],73.5);
    assert.equal(result.dkx[18],null);
    assert.ok(Number.isFinite(result.madkx.at(-1)));
    assert.ok(Number.isFinite(result.macd.at(-1)));
    assert.equal(buildReplayWeekly(null),null);
});

test('weighted weeks align by the replay timestamp even when the two markets have different bar indices',()=>{
    const daily={dates:['2026-11-20','2026-11-23','2026-11-24'],
        ohlc:[[190,193,188,194],[200,210,195,213],[210,999,70,1000]]};
    const weighted={dates:['2026-11-20 21:00:00','2026-11-24 09:00:00','2026-11-24 11:00:00'],
        ohlc:[[200,206,198,208],[210,213,208,218],[213,216,206,220]]};
    assert.deepEqual(buildWeightedReplayWeekly(daily,weighted,'2026-11-24 10:00:00').ohlc.at(-1),[200,213,195,218]);
    assert.deepEqual(buildWeightedReplayWeekly(daily,weighted,'2026-11-24 11:00:00').ohlc.at(-1),[200,216,195,220]);

    const waiting=buildWeightedReplayWeekly(daily,null,'2026-11-20 21:00:00');
    assert.equal(waiting.weekEnd,'2026-11-27');
    assert.equal(waiting.tradingDays,0);
    assert.equal(waiting.currentBars,0);
    const dailyOnly=buildWeightedReplayWeekly(daily,null,'2026-11-24 09:00:00');
    assert.deepEqual(dailyOnly.ohlc.at(-1),[200,210,195,213]);
    assert.equal(dailyOnly.tradingDays,1);
    assert.equal(dailyOnly.currentBars,0);
});

test('Sina bar-end replay does not include a weighted bar starting at the same timestamp',()=>{
    const daily={dates:['2026-11-20','2026-11-23'],ohlc:[[190,193,188,194],[200,999,70,1000]]};
    const weighted={dates:['2026-11-23 09:00:00','2026-11-23 10:00:00'],
        ohlc:[[200,206,198,208],[206,213,205,218]]};
    const first=buildWeightedReplayWeekly(daily,weighted,'2026-11-23 10:00:00',true);
    assert.deepEqual(first.ohlc.at(-1),[200,206,198,208]);
    assert.equal(first.currentBars,1);
    const next=buildWeightedReplayWeekly(daily,weighted,'2026-11-23 11:00:00',true);
    assert.deepEqual(next.ohlc.at(-1),[200,213,198,218]);
    assert.equal(next.currentBars,2);
    const fiveMinute={...weighted,dates:['2026-11-23 09:00:00','2026-11-23 09:05:00']};
    const partial=buildWeightedReplayWeekly(daily,fiveMinute,'2026-11-23 09:05:00',true,undefined,5);
    assert.deepEqual(partial.ohlc.at(-1),[200,206,198,208]);
    assert.equal(partial.currentBars,1);
});
