import {useCallback, useEffect, useRef, useState} from 'react';
import api from '../../utils/api.js';
import {replayCheckpointKey} from '../../utils/replaySettings.js';
import {randomId} from '../../utils/randomId.js';

function remember(id) {
    try {
        if (id) sessionStorage.setItem(replayCheckpointKey,id);
        else sessionStorage.removeItem(replayCheckpointKey);
    } catch { /* The record is available from its server history. */ }
}

export function useSimulationSession() {
    const [session,setSession]=useState(null);
    const [savedSnapshot,setSavedSnapshot]=useState(null);
    const [saving,setSaving]=useState(false);
    const [saveError,setSaveError]=useState('');
    const [saveConflict,setSaveConflict]=useState(false);
    const revision=useRef(0);
    const savingRef=useRef(false);
    const generation=useRef(0);
    const copyId=useRef(null);

    const replace = useCallback((current,version,snapshot)=>{
        revision.current=version;
        copyId.current=null;
        setSession(current);
        setSavedSnapshot(snapshot);
        setSaveError('');setSaveConflict(false);
        remember(snapshot ? current.id : null);
    },[]);
    const invalidateSave = useCallback(()=>{
        generation.current++;
        savingRef.current=false;
        setSaving(false);
        setSaveError('');setSaveConflict(false);
    },[]);
    useEffect(()=>()=>{generation.current++;savingRef.current=false;},[]);
    const startSession = useCallback(settings=>{
        invalidateSave();
        replace({...settings,id:randomId()},0,null);
    },[replace,invalidateSave]);
    const restoreSession = useCallback((settings,version,snapshot)=>{
        invalidateSave();
        replace(settings,version,snapshot);
    },[replace,invalidateSave]);

    const saveSession=async (market,{cursor,account},saveCopy=false)=>{
        if (!session || !market || !account || savingRef.current) return;
        const owner=generation.current;
        savingRef.current=true;
        setSaving(true);setSaveError('');
        try {
            const id=saveCopy ? (copyId.current ??= randomId()) : session.id;
            const version=saveCopy ? 1 : revision.current+1;
            const payload={revision:version,symbol:session.symbol,data_provider:market.data_info.provider || 'tqsdk',
                data_source:market.data_info.data_source || session.data_source,period:session.period,synthesize_60:session.synthesize_60,
                start_date:market.dates[market.start_index],current_time:market.dates[cursor],current_price:market.ohlc[cursor][1],
                initial_cash:session.initial_cash,balance:account.balance,multiplier:market.multiplier,
                margin_rate:session.margin_rate,fee:session.fee,position:account.position,orders:account.orders};
            await api.put(`/api/simulation-records/${id}`,payload);
            if (owner !== generation.current) return;
            replace({...session,id},version,{cursor,account});
            return id;
        } catch (error) {
            if (owner !== generation.current) return;
            if (saveCopy && error.response?.status===409) copyId.current=null;
            setSaveConflict(saveCopy || error.response?.status===409);
            const detail=error.response?.data?.detail;
            setSaveError(typeof detail==='string'?detail:'保存失败，本次模拟仍在当前页面，请重试。');
        } finally {
            if (owner === generation.current) {
                savingRef.current=false;
                setSaving(false);
            }
        }
    };
    return {session,savedSnapshot,saving,saveError,saveConflict,startSession,restoreSession,saveSession,invalidateSave};
}
