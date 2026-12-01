import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {Alert, Button, Card, Col, Empty, Form, InputNumber, message, Row, Select, Space, Tag, Typography} from 'antd';
import {PlayCircleOutlined, PauseCircleOutlined, StepBackwardOutlined, StepForwardOutlined, ReloadOutlined, FundViewOutlined, SaveOutlined, FormOutlined} from '@ant-design/icons';
import {Link, useSearchParams} from 'react-router-dom';
import RegisteredChart from '../../components/RegisteredChart';
import dayjs from 'dayjs';
import api from '../../utils/api.js';
import {defaultTradingSymbol} from '../../utils/tradingDefaults';
import {useBacktest} from '../../context/BacktestContext';
import {contractWindow} from '../../utils/contractBacktest';
import {accountView, applyStopLoss, MAX_POSITION_LOTS, newAccount, positionAtTime, unrealizedPnl, updatePositionStop} from '../../utils/simulatedTrading';
import {buildReplayDaily,buildReplayHourly,buildWeightedReplayWeekly,movingAverage,replayRangeAverage} from '../../utils/replayDaily';
import {calculateDkx} from '../../utils/dkx';
import {replayCheckpointKey, replayRequestSelection, restoreReplayCheckpoint} from '../../utils/replaySettings';
import {captureNoteChart} from '../../utils/replayNoteCharts';
import {ReplayNoteDrawer} from '../BacktestNotes/ReplayNote';
import {useSimulationSession} from './useSimulationSession';
import {chartOption, defaultReplayLegend} from './candleCharts';
import {color, money} from './replayFormat';
import SimulationSetup from './SimulationSetup';
import SynchronizedCandleCard from './SynchronizedCandleCard';
import {SimulationEntryLedger, SimulationFillLedger} from './SimulationLedger';
import {SimulationActionPopover, SimulationOrderControls, SimulationStopControls, SimulationTradeButtons} from './SimulationOrders';
import './SimulatedMarket.css';

const DEFAULT_ORDER_LOTS = 1;
const qkText = new Intl.NumberFormat('zh-CN',{maximumFractionDigits:6}).format;

export default function SimulatedMarketPage({active=true}) {
    const [form]=Form.useForm();
    const [search,setSearch]=useSearchParams();
    const explicitRecord=active ? search.get('resume') : null;
    const activeRef=useRef(active);
    useEffect(()=>{activeRef.current=active;},[active]);
    const previousRecord=useRef(explicitRecord);
    const savedInPath=useRef(null);
    const resumeRequest=useRef(null);
    const [resumeId,setResumeId]=useState(()=>{
        if (explicitRecord) return explicitRecord;
        try { return sessionStorage.getItem(replayCheckpointKey); } catch { return null; }
    });
    const [resumeAttempt,setResumeAttempt]=useState(0);
    const [resumeError,setResumeError]=useState('');
    const [symbols,setSymbols]=useState([]), [contracts,setContracts]=useState([]), [catalogError,setCatalogError]=useState('');
    const [contractError,setContractError]=useState(''), [contractsLoading,setContractsLoading]=useState(false);
    const [contractReload,setContractReload]=useState(0);
    const {only159Contracts}=useBacktest();
    const [loading,setLoading]=useState(false), [market,setMarket]=useState(null);
    const [mainLegend,setMainLegend]=useState(defaultReplayLegend);
    const [replay,setReplay]=useState({cursor:0,account:null});
    const replayRef=useRef(replay);
    const updateReplay=useCallback(update=>{
        const next=update(replayRef.current);
        replayRef.current=next;
        setReplay(next);
    },[]);
    const {cursor,account}=replay;
    const [quickPanel,setQuickPanel]=useState(null);
    const [reviewCursor,setReviewCursor]=useState(null);
    const [noteSnapshot,setNoteSnapshot]=useState(null);
    const [daily,setDaily]=useState(null), [dailyLoading,setDailyLoading]=useState(false), [dailyError,setDailyError]=useState('');
    const [weeklyReference,setWeeklyReference]=useState(null);
    const weeklyRequest=useRef(null);
    const [playing,setPlaying]=useState(false), [lots,setLots]=useState(DEFAULT_ORDER_LOTS), [speed,setSpeed]=useState(1500);
    const [stopDraft,setStopDraft]=useState(null);
    const [stopLotsDraft,setStopLotsDraft]=useState(null);
    const product=Form.useWatch('symbol',form), contract=Form.useWatch('contract_month',form), provider=Form.useWatch('data_provider',form), mode=Form.useWatch('data_source_mode',form)||'contract', controller=useRef(null);
    const replayPeriod=Form.useWatch('period',form) || '60';
    const previousProduct=useRef(), previousStart=useRef(null);
    const {session,savedSnapshot,saving,saveError,saveConflict,startSession,restoreSession,saveSession,invalidateSave}=useSimulationSession();
    const contractRange=useMemo(()=>mode==='contract' && contract ? contractWindow(contract) : null,[mode,contract]);
    const contractProvider = ['gm', 'tdx'].includes(provider) ? provider : 'tqsdk';
    const changeContract = useCallback(value => {
        if(value && !contract) previousStart.current=form.getFieldValue('start_date');
        if(value && form.getFieldValue('data_provider')==='akshare') {
            form.setFieldValue('data_provider','tqsdk');
            message.info('具体合约已切换为天勤行情，也可选择掘金');
        }
        form.setFieldValue('start_date',value ? dayjs(contractWindow(value).start_date) : previousStart.current || form.getFieldValue('start_date'));
        if(!value) previousStart.current=null;
    },[contract,form]);
    const changeMode = useCallback(value => {
        if(value!=='contract' && contract){form.setFieldsValue({contract_month:undefined,start_date:previousStart.current || form.getFieldValue('start_date')});previousStart.current=null;}
    },[contract,form]);
    useEffect(()=>{const cancel=new AbortController(); api.get('/api/symbols',{params:{market_type:'futures'},signal:cancel.signal}).then(({data})=>{
        const list=data.futures||[];setSymbols(list);if(!form.getFieldValue('symbol')) form.setFieldValue('symbol',defaultTradingSymbol(list)?.code);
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
        updateReplay(current=>{
            const next=current.cursor+1;
            if (next>=market.dates.length) return current;
            const account=applyStopLoss(current.account,market.ohlc[next],{
                multiplier:market.multiplier,fee:session.fee,date:market.dates[next],
            });
            return {cursor:next,account};
        });
    },[market,session,updateReplay]);
    useEffect(()=>{
        if (!playing || !market) return;
        if (atEnd) {
            setPlaying(false);
            return;
        }
        const scheduledReplay=replayRef.current;
        const timer=setTimeout(()=>{
            if (replayRef.current===scheduledReplay) advanceReplay();
        },speed);
        return ()=>clearTimeout(timer);
    },[playing,market,atEnd,cursor,advanceReplay,speed]);
    const position=account?.position;
    const hasPosition=!!position;
    const latestOrder=account?.orders[0];
    const stopFilled=latestOrder?.stopPrice!=null ? latestOrder : null;
    useEffect(()=>{
        setStopDraft(position?.stopPrice ?? null);
        setStopLotsDraft(position?.stopLots ?? null);
        if (!hasPosition) {
            setLots(DEFAULT_ORDER_LOTS);
            setQuickPanel(current=>current==='stop'?null:current);
        }
    },[hasPosition,position?.stopPrice,position?.stopLots]);
    const loadDaily = useCallback((symbol, startDate, dataProvider, dataSource, cancel) => {
        setDaily(null);setDailyError('');setDailyLoading(true);
        api.post('/api/simulated-market/daily',{symbol,start_date:startDate,data_provider:dataProvider,data_source:dataSource},{signal:cancel.signal})
            .then(({data})=>{if(controller.current===cancel && !cancel.signal.aborted)setDaily(data);})
            .catch(error=>{if(controller.current===cancel && !api.isCancel(error))setDailyError(error.response?.data?.detail || '日线加载失败，请重试');})
            .finally(()=>{if(controller.current===cancel)setDailyLoading(false);});
    },[]);
    const loadWeeklyReference = useCallback((settings,startDate,cancel) => {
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
        api.post('/api/simulated-market',{...params,period:settings.period,synthesize_60:settings.synthesize_60},{signal:cancel.signal})
            .then(({data})=>update({market:data,intradayLoading:false}))
            .catch(error=>update({intradayLoading:false,intradayError:error.response?.data?.detail || '加权分时行情加载失败，请重试'}));
    },[]);
    const loadReferences = useCallback((settings,startDate,cancel) => {
        loadDaily(settings.symbol,startDate,settings.data_provider,settings.data_source,cancel);
        if (settings.data_source==='weighted') setWeeklyReference(null);
        else loadWeeklyReference(settings,startDate,cancel);
    },[loadDaily,loadWeeklyReference]);
    const resetControls=useCallback(()=>{
        setPlaying(false);setQuickPanel(null);setReviewCursor(null);setNoteSnapshot(null);
        setStopDraft(null);setStopLotsDraft(null);setLots(DEFAULT_ORDER_LOTS);
    },[]);
    useEffect(()=>{
        if (!active || previousRecord.current===explicitRecord) return;
        previousRecord.current=explicitRecord;
        if (savedInPath.current && savedInPath.current===explicitRecord) {
            savedInPath.current=null;
            return;
        }
        savedInPath.current=null;
        if (!explicitRecord || (resumeId===explicitRecord && resumeRequest.current)) return;
        if (resumeRequest.current) {
            resumeRequest.current.abort();
            if (controller.current===resumeRequest.current) setLoading(false);
        }
        setResumeError('');
        setResumeId(explicitRecord===session?.id?null:explicitRecord);
    },[active,explicitRecord,resumeId,session?.id]);
    useEffect(()=>{
        if (!resumeId) return;
        const cancel=new AbortController();
        controller.current?.abort();controller.current=cancel;
        resumeRequest.current=cancel;
        invalidateSave();
        setPlaying(false);setLoading(true);setResumeError('');
        (async()=>{
            try {
                const {data:record}=await api.get(`/api/simulation-records/${encodeURIComponent(resumeId)}`,{signal:cancel.signal});
                const saved=record.snapshot;
                const period=saved.period ?? '60';
                const data_source=saved.data_source ?? 'main';
                const synthesize_60=period==='60' && Boolean(saved.synthesize_60);
                const {data}=await api.post('/api/simulated-market',{
                    symbol:saved.symbol,start_date:saved.start_date.slice(0,10),
                    data_provider:saved.data_provider,data_source,period,synthesize_60,
                },{signal:cancel.signal});
                if(cancel.signal.aborted) return;
                const restored=restoreReplayCheckpoint(data,saved);
                const month=saved.symbol.match(/([0-9]{4})$/)?.[1];
                const baseSymbol=month ? saved.symbol.slice(0,-4)+'0' : saved.symbol;
                previousProduct.current=baseSymbol;
                form.setFieldsValue({symbol:baseSymbol,contract_month:month,data_source_mode:month?'contract':data_source,
                    data_provider:saved.data_provider,start_date:dayjs(saved.start_date),initial_cash:saved.initial_cash,
                    fee:saved.fee,margin_rate:saved.margin_rate*100,period,synthesize_60});
                const settings={id:record.id,product:baseSymbol,symbol:saved.symbol,data_provider:saved.data_provider,
                    data_source,period,synthesize_60,initial_cash:saved.initial_cash,
                    margin_rate:saved.margin_rate,fee:saved.fee};
                restoreSession(settings,saved.revision,restored);
                resetControls();
                setMarket(data);updateReplay(()=>restored);
                loadReferences(settings,saved.start_date.slice(0,10),cancel);
            } catch (error) {
                if (!cancel.signal.aborted) {
                    if (error.response?.status===404 && !previousRecord.current) {
                        try { sessionStorage.removeItem(replayCheckpointKey); } catch { /* Optional shortcut. */ }
                    }
                    const detail=error.response?.data?.detail;
                    setResumeError(typeof detail==='string'?detail:error.message||'恢复模拟失败');
                }
            } finally {
                if (resumeRequest.current===cancel) resumeRequest.current=null;
                if (controller.current===cancel && !cancel.signal.aborted) setLoading(false);
            }
        })();
        return ()=>cancel.abort();
    },[form,loadReferences,resumeId,resumeAttempt,restoreSession,invalidateSave,resetControls,updateReplay]);
    const resetReplay = useCallback((source, settings) => {
        resetControls();
        updateReplay(()=>({cursor:source.start_index,account:newAccount(settings.initial_cash)}));
        setResumeId(null);setResumeError('');
        if (activeRef.current && explicitRecord) setSearch(current=>{
            const params=new URLSearchParams(current);
            params.delete('resume');
            return params;
        },{replace:true});
        startSession(settings);
    },[resetControls,updateReplay,explicitRecord,setSearch,startSession]);
    const restartReplay = () => {
        controller.current?.abort();
        const cancel=new AbortController();controller.current=cancel;
        resetReplay(market,session);
        loadReferences(session,market.dates[market.start_index].slice(0,10),cancel);
    };
    const start = useCallback(async values => {
        if (saving) return;
        setPlaying(false);setLoading(true);controller.current?.abort();
        if(dailyLoading){setDailyLoading(false);setDailyError('日线加载已中断，请重试');}
        if(weeklyReference?.loading || weeklyReference?.intradayLoading) {
            setWeeklyReference(current=>({...current,loading:false,intradayLoading:false,
                error:current.loading?'加权日线加载已中断，请重试':current.error,
                intradayError:current.intradayLoading?'加权分时行情加载已中断，请重试':current.intradayError}));
        }
        const cancel=new AbortController();controller.current=cancel;
        try {const {symbol,data_source}=replayRequestSelection(values);
            const period=values.period || '60';
            const synthesize_60=period==='60' && Boolean(values.synthesize_60);
            const {data}=await api.post('/api/simulated-market',{symbol,start_date:values.start_date?.format('YYYY-MM-DD'),data_provider:values.data_provider||'tqsdk',data_source,period,synthesize_60},{signal:cancel.signal});
            if (cancel.signal.aborted) return;
            const settings={initial_cash:values.initial_cash,margin_rate:values.margin_rate/100,fee:values.fee,
                product:values.symbol,symbol,data_source,data_provider:data.data_info.provider || values.data_provider || 'tqsdk',
                period:data.data_info.period || period,synthesize_60};
            const startDate=data.dates[data.start_index].slice(0,10);
            setMarket(data);
            resetReplay(data,settings);
            loadReferences(settings,startDate,cancel);
        } catch(error){if(!api.isCancel(error)) message.error(error.response?.data?.detail || error.message || '行情加载失败');}
        finally{if(controller.current===cancel)setLoading(false);}
    },[saving,dailyLoading,weeklyReference,resetReplay,loadReferences]);
    const price=market?.ohlc[cursor]?.[1], view=account&&session?accountView(account,price,market.multiplier,session.margin_rate):null;
    const visibleCursor=reviewCursor ?? cursor;
    const reviewing=reviewCursor!==null;
    const replayTime=market?.dates[visibleCursor], visiblePrice=market?.ohlc[visibleCursor]?.[1];
    const qk=replayRangeAverage(market?.ohlc,visibleCursor);
    const orderHistory=account?.orders;
    const reviewPosition=useMemo(()=>reviewing && orderHistory ? positionAtTime(orderHistory,replayTime) : null,
        [reviewing,orderHistory,replayTime]);
    const floating=reviewing ? (reviewPosition ? unrealizedPnl(reviewPosition,visiblePrice,market.multiplier) : null) : view?.unrealized;
    const visibleStop=reviewing ? null : position?.stopPrice;
    const alreadyRecorded=savedSnapshot?.cursor===cursor && savedSnapshot.account===account;
    const recordSimulation = async (saveCopy = false) => {
        if (saving || loading || reviewing || (alreadyRecorded && !saveCopy)) return;
        setPlaying(false);
        const savedId=await saveSession(market,replayRef.current,saveCopy);
        if (saveCopy && savedId && explicitRecord && activeRef.current) {
            savedInPath.current=savedId;
            setSearch(current=>{
                const params=new URLSearchParams(current);
                params.set('resume',savedId);
                return params;
            },{replace:true});
        }
    };
    const mainDkx=useMemo(()=>market ? calculateDkx(market.ohlc) : null,[market]);
    const mainMa144=useMemo(()=>market ? (market.ma144 ?? movingAverage(market.ohlc,144)) : null,[market]);
    const missingMainAverages=[market?.ma55[visibleCursor]==null && 'MA55',mainMa144?.[visibleCursor]==null && 'MA144'].filter(Boolean);
    const option=useMemo(()=>market&&orderHistory ? chartOption(market,visibleCursor,orderHistory,visibleStop,mainDkx,mainMa144,mainLegend) : null,
        [market,visibleCursor,orderHistory,visibleStop,mainDkx,mainMa144,mainLegend]);
    const dailyView=useMemo(()=>buildReplayDaily(market,daily,visibleCursor),[market,daily,visibleCursor]);
    const isFiveMinuteReplay=session?.period==='5';
    const hourlyView=useMemo(()=>isFiveMinuteReplay ? buildReplayHourly(market,visibleCursor) : null,
        [isFiveMinuteReplay,market,visibleCursor]);
    const replayIsWeighted=session?.data_source==='weighted';
    const weeklyDaily=replayIsWeighted?daily:weeklyReference?.daily;
    const weeklyMarket=replayIsWeighted?market:weeklyReference?.market;
    const clockAtBarEnd=session?.data_provider==='akshare' && !session.synthesize_60;
    const replayAvailableAt=market?.bar_end_ms?.[visibleCursor];
    const weeklyView=useMemo(()=>buildWeightedReplayWeekly(weeklyDaily,weeklyMarket,replayTime,clockAtBarEnd,replayAvailableAt,Number(session?.period ?? 60)),
        [weeklyDaily,weeklyMarket,replayTime,clockAtBarEnd,replayAvailableAt,session?.period]);
    const readyNote=useMemo(()=>{
        if (!noteSnapshot || noteSnapshot.candles.at(-1).date!==replayTime) return noteSnapshot;
        const dailyChart=captureNoteChart(dailyView);
        const weeklyChart=weeklyMarket ? captureNoteChart(weeklyView) : null;
        return {...noteSnapshot,charts:{...noteSnapshot.charts,
            ...(dailyChart?{daily:dailyChart}:{}),...(weeklyChart?{weekly:weeklyChart}:{})}};
    },[noteSnapshot,replayTime,dailyView,weeklyMarket,weeklyView]);
    const mainChartEvents=useMemo(()=>({legendselectchanged:event=>setMainLegend(event.selected)}),[]);
    const retryDaily=useCallback(()=>loadDaily(session.symbol,market.dates[market.start_index].slice(0,10),
        session.data_provider,session.data_source,controller.current),[loadDaily,market,session]);
    const retryWeekly=useCallback(()=>replayIsWeighted?retryDaily():loadWeeklyReference(session,market.dates[market.start_index].slice(0,10),controller.current),
        [replayIsWeighted,retryDaily,loadWeeklyReference,market,session]);
    const canStepBackward=Boolean(market && !loading && visibleCursor>market.start_index);
    const canStepForward=Boolean(market && !loading && (!atEnd || reviewing));
    const canToggleReplay=Boolean(market && !loading && !reviewing && !atEnd);
    const toggleReplay=useCallback(()=>{
        if (canToggleReplay) setPlaying(current=>!current);
    },[canToggleReplay]);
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
        if (!active || !market || loading || noteSnapshot) return;
        const onKeyDown=event=>{
            if (event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
            const space=event.code==='Space' || event.key===' ';
            if (!space && event.key!=='ArrowLeft' && event.key!=='ArrowRight') return;
            if (event.target instanceof Element && event.target.closest(
                'input,textarea,select,[contenteditable],[role="combobox"],[role="slider"],[role="menu"],[role="listbox"],[role="dialog"],[role="tablist"],[role="radiogroup"]',
            )) return;
            if (space && quickPanel) return;
            event.preventDefault();
            if (space) {
                if (!event.repeat) toggleReplay();
            } else if (event.key==='ArrowLeft') stepBackward();
            else stepForward();
        };
        window.addEventListener('keydown',onKeyDown);
        return ()=>window.removeEventListener('keydown',onKeyDown);
    },[active,market,loading,noteSnapshot,quickPanel,stepBackward,stepForward,toggleReplay]);
    const executeOrder = useCallback((execute, details = {}) => {
        if (reviewing) return;
        setPlaying(false);
        try {
            updateReplay(current=>{
                const next=execute(current.account,{
                    price:market.ohlc[current.cursor][1], multiplier:market.multiplier, marginRate:session.margin_rate,
                    fee:session.fee, date:market.dates[current.cursor], ...details,
                });
                if (!current.account.position || !next.position) setLots(DEFAULT_ORDER_LOTS);
                return {...current,account:next};
            });
        } catch(error) {
            message.error(error.message);
        }
    },[reviewing,updateReplay,market,session]);
    const changeStop = useCallback((stopPrice,stopLots = null) => {
        if (!replayRef.current.account?.position || reviewing) return false;
        setPlaying(false);
        try {
            updateReplay(current=>({...current,account:updatePositionStop(current.account,stopPrice,market.ohlc[current.cursor][1],stopLots)}));
            setStopDraft(stopPrice);
            setStopLotsDraft(stopLots);
            return true;
        } catch (error) {
            message.error(error.message);
            return false;
        }
    },[reviewing,updateReplay,market]);
    const canSetFullStop=Boolean(position && !reviewing && stopDraft!=null &&
        (stopDraft!==position.stopPrice || position.stopLots!=null));
    const setFullStop=()=>{
        if (canSetFullStop && changeStop(stopDraft)) message.success('全仓止损已设置');
    };
    const openReplayNote=()=>{
        setPlaying(false);
        const first=visibleCursor-qk.count+1;
        const notePosition=reviewing?reviewPosition:position;
        setNoteSnapshot({
            symbol:session.symbol,period:session.period,data_provider:session.data_provider,
            data_source:session.data_source,synthesize_60:session.synthesize_60,
            candle_end_ms:replayAvailableAt,
            candles:market.ohlc.slice(first,visibleCursor+1).map((ohlc,index)=>({date:market.dates[first+index],ohlc})),
            charts:{main:captureNoteChart({...market,ma144:mainMa144},visibleCursor+1)},
            indicators:{
                ma20:market.ma20[visibleCursor],ma55:market.ma55[visibleCursor],ma144:mainMa144[visibleCursor],
                dkx:mainDkx.dkx[visibleCursor],madkx:mainDkx.madkx[visibleCursor],dif:market.dif[visibleCursor],
                dea:market.dea[visibleCursor],macd:market.macd[visibleCursor],qk:qk.points,qk_count:qk.count,
            },
            position:notePosition ? {direction:notePosition.direction,size:notePosition.size,price:notePosition.price,
                stop_price:visibleStop ?? null,unrealized:floating} : null,
        });
    };
    const changeQuickPanel = (panel,open) => setQuickPanel(current=>open?panel:current===panel?null:current);
    const stopControlProps=useMemo(()=>({position,reviewing,stopDraft,setStopDraft,stopLotsDraft,setStopLotsDraft,changeStop}),
        [position,reviewing,stopDraft,stopLotsDraft,changeStop]);
    const orderControls=view && <SimulationOrderControls price={price} date={market.dates[cursor]}
        multiplier={market.multiplier} marginRate={session.margin_rate} available={view.available}
        reviewing={reviewing} position={position} stopFilled={stopFilled}
        lots={lots} setLots={setLots} executeOrder={executeOrder} stopControlProps={stopControlProps}/>;
    return <div className="sim-market">
        <div className="sim-hero"><div><div className="sim-eyebrow"><FundViewOutlined/> HISTORICAL REPLAY</div><h1>模拟交易盘面</h1><p>回到历史行情，逐根观察走势，练习开仓和平仓。</p></div><span>{session?.period || replayPeriod} MIN / REPLAY</span></div>
        {resumeError&&<Alert type="error" showIcon message={resumeError} action={<Button size="small" disabled={saving || loading} onClick={()=>setResumeAttempt(n=>n+1)}>重试恢复</Button>}/>}
        {catalogError&&<Alert type="error" showIcon message={catalogError}/>}
        <SimulationSetup form={form} start={start} changeMode={changeMode} changeContract={changeContract}
            symbols={symbols} contracts={contracts} mode={mode} only159Contracts={only159Contracts}
            contractsLoading={contractsLoading} contractError={contractError} setContractReload={setContractReload}
            contractRange={contractRange} sessionPeriod={session?.period} replayPeriod={replayPeriod}
            loading={loading} saving={saving} provider={provider}/>
        {!market ? <Card className="sim-card sim-empty"><Empty description="选择品种和日期，加载历史行情后开始模拟"/></Card> : <>
            {market.analysis_window && <Alert type="info" showIcon message={`合约回放窗口：${market.analysis_window.start} ～ ${market.analysis_window.end}`} description="仅回放窗口内的行情；更早数据用于均线和 MACD 预热。"/>}
            <div className="sim-save-bar">
                <Typography.Text type="secondary" role="status">
                    {saving?'正在记录本次模拟…':reviewing?'回到最新回放位置后可记录':alreadyRecorded?'本次进度已记录':savedSnapshot?'有未记录的变更':'点击「记录模拟」保存当前进度与成交'}
                </Typography.Text>
                <Space wrap>
                    {savedSnapshot && <Link to={`/simulation-history/${session.id}`}>查看已保存记录</Link>}
                    <Button icon={<ReloadOutlined/>} disabled={saving || loading} onClick={restartReplay}>重新模拟</Button>
                    <Button type="primary" icon={<SaveOutlined/>} loading={saving} disabled={loading || reviewing || alreadyRecorded || saveConflict} onClick={()=>recordSimulation()}>记录模拟</Button>
                </Space>
            </div>
            {saveError && <Alert type={saveConflict ? 'warning' : 'error'} showIcon message="模拟记录保存失败" description={saveError}
                action={saveConflict && <Button loading={saving} disabled={loading || reviewing} onClick={()=>recordSimulation(true)}>另存为新记录</Button>}/>}
            <div className="sim-stats">
                <div><span>{reviewing?'最新交易权益':'账户权益'}</span><strong>{money(view.equity)}</strong><small>初始 {money(session.initial_cash)}</small></div>
                <div><span>{reviewing?'最新可用资金':'可用资金'}</span><strong>{money(view.available)}</strong><small>占用保证金 {money(view.margin)}</small></div>
                <div><span>{reviewing?'回看浮动盈亏':'浮动盈亏'}</span><strong style={{color:color(floating)}}>{money(floating)}</strong>
                    <small>{reviewing ? (reviewPosition ? `当时持${reviewPosition.direction===1?'多':'空'} ${reviewPosition.size} 手 · 均价 ${money(reviewPosition.price)}` : '当时空仓') : '按当前收盘价计算'}</small></div>
                <div><span>{reviewing?'回看收盘价':'当前价格'}</span><strong>{money(visiblePrice)}</strong><small>{session.symbol} · {replayTime}</small></div>
            </div>
            <Row gutter={[16,16]}><Col xs={24} xl={17} xxl={18}><Card className="sim-card sim-chart" title={<Space wrap><span>行情回放</span><Tag color="blue">{session.symbol}</Tag><Tag>{session.period}分钟</Tag><Tag>{market.data_info.provider_name}</Tag><Tag>{session.data_source==='weighted'?'加权指数':market.analysis_window?'具体合约':'主力连续'}</Tag></Space>} extra={<div className="sim-chart-meta">
                <span className="sim-progress">{visibleCursor-market.start_index+1} / {market.dates.length-market.start_index} 根</span>
                {qk.points!==null && <span className="sim-qk" title={`最近 ${qk.count} 根 K 线的平均振幅（含当前）`}><strong>QK</strong> {qkText(qk.points)} 点</span>}
                <Button size="small" icon={<FormOutlined/>} disabled={loading} onClick={openReplayNote}>回测想法</Button>
            </div>}>
                {missingMainAverages.length>0 && <Alert type="warning" showIcon style={{marginBottom:12}} message="均线预热数据不足"
                    description={`${missingMainAverages.join('、')}将在累积足够的 ${session.period} 分钟 K 线后显示。`}/>}
                <div className="sim-controls"><Space wrap>
                    <Button icon={<StepBackwardOutlined/>} disabled={!canStepBackward} onClick={stepBackward} title="快捷键 ←" aria-keyshortcuts="ArrowLeft">上一根</Button>
                    <Button icon={<StepForwardOutlined/>} disabled={!canStepForward} onClick={stepForward} title="快捷键 →" aria-keyshortcuts="ArrowRight">下一根</Button>
                    {reviewing && <Button onClick={()=>setReviewCursor(null)}>回到最新</Button>}
                    <Button type="primary" ghost disabled={!canToggleReplay} icon={playing?<PauseCircleOutlined/>:<PlayCircleOutlined/>}
                        onClick={toggleReplay} title="快捷键 空格" aria-keyshortcuts="Space">{playing?'暂停':'自动播放'}</Button>
                    <Select value={speed} onChange={setSpeed} style={{width:110}} options={[{value:1500,label:'慢速'},{value:800,label:'正常'},{value:300,label:'快速'}]}/>
                    <SimulationActionPopover label="模拟下单" title="快捷模拟下单" type="primary"
                        open={active && quickPanel==='order'} onOpenChange={open=>changeQuickPanel('order',open)}>
                        {orderControls}
                    </SimulationActionPopover>
                    <div className="sim-trade-shortcuts" role="group" aria-label="下单快捷按钮">
                        <label htmlFor="sim-shortcut-lots">手数</label>
                        <InputNumber id="sim-shortcut-lots" min={1} max={MAX_POSITION_LOTS} precision={0} value={lots}
                            onChange={setLots} disabled={reviewing} style={{width:76}}/>
                        <SimulationTradeButtons compact position={position} lots={lots} reviewing={reviewing} executeOrder={executeOrder}/>
                        {position && <div className="sim-quick-stop">
                            <SimulationActionPopover label="止损" title="快捷止损" disabled={reviewing}
                                open={active && quickPanel==='stop'} onOpenChange={open=>changeQuickPanel('stop',open)}>
                                <SimulationStopControls compact {...stopControlProps}/>
                            </SimulationActionPopover>
                            <Space.Compact title="输入价格后按回车，止损触发时平掉全部持仓">
                                <InputNumber className="sim-quick-stop-price" aria-label="全仓止损价" placeholder="止损价"
                                    controls={false} value={stopDraft} onChange={setStopDraft} disabled={reviewing}
                                    onFocus={()=>setPlaying(false)} onPressEnter={setFullStop}/>
                                <Button aria-label="设置全仓止损" disabled={!canSetFullStop} onClick={setFullStop}>设全仓</Button>
                            </Space.Compact>
                        </div>}
                    </div>
                </Space>
                    <span role="status">{reviewing ? (reviewPosition ? <>回看浮动盈亏 <b style={{color:color(floating)}}>{money(floating)} 元</b></> : '回看中 · 当时空仓')
                        : atEnd?'已到最后一根行情':'未来行情尚未显示'}</span></div>
                <RegisteredChart option={option} notMerge onEvents={mainChartEvents} style={{height:'var(--sim-main-chart-height)'}}/>
                <SimulationEntryLedger orders={orderHistory}/>
            </Card></Col><Col xs={24} xl={7} xxl={6}><div className="sim-side-stack">
                {isFiveMinuteReplay && <SynchronizedCandleCard key={`hourly-${session.id}`} period="hourly" sourceMinutes="5" data={hourlyView}/>}
                <SynchronizedCandleCard key={`daily-${session.id}`} data={dailyView} sourceMinutes={session.period}
                    loading={dailyLoading} error={dailyError} onRetry={retryDaily}/>
                {!isFiveMinuteReplay && <SynchronizedCandleCard period="weekly" data={weeklyView} loading={replayIsWeighted?dailyLoading:weeklyReference?.loading}
                    error={replayIsWeighted?dailyError:weeklyReference?.error} onRetry={retryWeekly} referenceProvider={session.data_provider}
                    intradayLoading={weeklyReference?.intradayLoading} intradayError={weeklyReference?.intradayError}/>}
                <Card className="sim-card sim-order" title="模拟下单" extra={<Tag color="processing">模拟</Tag>}>
                {orderControls}
            </Card></div></Col></Row>
            <SimulationFillLedger orders={orderHistory}/>
            <Alert type="info" showIcon message="模拟口径" description="按所选来源的 K 线时间回放，手动下单按收盘价成交，止损单按触发价或跳空开盘价成交。净盈亏包含开平仓手续费，保证金按当前价格估算，不另计滑点、不自动强平。点「记录模拟」保存当前进度、持仓和成交，同一次模拟再次记录会更新原条目。刷新页面可恢复本标签页最后一次保存，也可以从模拟记录继续。"/>
        </>}
        {readyNote && <ReplayNoteDrawer open={active} snapshot={readyNote} onClose={()=>setNoteSnapshot(null)}/>}
    </div>;
}
