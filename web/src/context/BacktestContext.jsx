import { STAGE_PLUS } from '../utils/stageNames.js';
import React, { createContext, useState, useContext, useEffect, useSyncExternalStore } from 'react';
import axios from '../utils/api.js';
import { message } from 'antd';
import { createBacktestTask } from '../utils/backtestTask';
import { streamBacktests } from '../utils/backtestStream';
import { createBacktestCheckpoint } from '../utils/backtestCheckpoint';
import { createBacktestSaver } from '../utils/backtestSave';

const BacktestContext = createContext();

export const BacktestProvider = ({ children }) => {
  const [saveBacktestResults] = useState(() => createBacktestSaver(payload => axios.post('/api/backtest/save', payload)));
  const [task] = useState(() => createBacktestTask((payload, batchId) =>
    axios.post('/api/backtest', payload, {params: batchId ? {batch_id: batchId} : {}}).then(response => response.data),
    Date.now, createBacktestCheckpoint(),
    (batchId, tasks) => axios.post('/api/backtest/batch-market', { batch_id: batchId, tasks }), streamBacktests));
  useEffect(() => {
    const close = event => { if (!event.persisted) task.closePage(); };
    window.addEventListener('pagehide', close);
    void task.resume();
    return () => window.removeEventListener('pagehide', close);
  }, [task]);
  const taskState = useSyncExternalStore(task.subscribe, task.getSnapshot);
  const [symbols, setSymbols] = useState([]);
  const [savedFormValues, setSavedFormValues] = useState(null);
  const [savedStrategyType, setSavedStrategyType] = useState(STAGE_PLUS);
  const [selectedStrategies, setSelectedStrategies] = useState([STAGE_PLUS]);
  const [strategyConfigs, setStrategyConfigs] = useState({});
  const [autoOptimize, setAutoOptimize] = useState(false);
  const [currentParams, setCurrentParams] = useState(null);
  const [only159Contracts, setOnly159Contracts] = useState(true);

  useEffect(() => {
    const run = taskState.activeRun;
    if (!run || run.restored || run.status === 'running') return;
    if (run.status === 'failed') message.error(taskState.runError || '本次回测全部失败，请返回策略回测查看详情');
    else if (run.failed) message.warning(`回测完成：成功 ${run.total - run.failed}/${run.total}，请查看失败项`);
    else message.success(run.total > 1 ? `批量回测完成：成功 ${run.total}/${run.total}` : '回测完成');
  }, [taskState.activeRun, taskState.runError]);
  
  return (
    <BacktestContext.Provider value={{ 
      ...taskState, startBacktest: task.start, saveBacktestResults,
      symbols, setSymbols,
      savedFormValues, setSavedFormValues,
      savedStrategyType, setSavedStrategyType,
      selectedStrategies, setSelectedStrategies, strategyConfigs, setStrategyConfigs,
      autoOptimize, setAutoOptimize, currentParams, setCurrentParams,
      only159Contracts, setOnly159Contracts
    }}>
      {children}
    </BacktestContext.Provider>
  );
};

export const useBacktest = () => useContext(BacktestContext);
