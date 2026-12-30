import React, { lazy, Suspense, useCallback, useState, useEffect, useRef } from 'react';
import { Card, Form, Input, InputNumber, Select, Button, Row, Col, message, Alert, DatePicker, Tooltip, Divider, Skeleton } from 'antd';
import { 
  SafetyCertificateOutlined, 
  PlayCircleOutlined,
  SaveOutlined,
  ReloadOutlined,
  DashboardOutlined,
  LineChartOutlined
} from '@ant-design/icons';
import axios from '../../utils/api.js';
import dayjs from 'dayjs';
import ContractInfo from '../../components/ContractInfo';
import { useBacktest } from '../../context/BacktestContext';
import DataProviderSelect from '../../components/DataProviderSelect';
import { applyContractBacktest, normalizeContractMonths, buildBacktestTargets } from '../../utils/contractBacktest';
import BacktestLoading from '../../components/BacktestLoading';
import { DEFAULT_INITIAL_CASH, defaultTradingSymbol } from '../../utils/tradingDefaults';
import { STAGE_PLUS, usesStageReentry, STAGE_GUARD, strategyParameterKeys, pickStrategyParameters, configuredStrategyValues, buildStrategyParameters, OPTIMIZABLE_STRATEGIES, requiresFutures60 } from '../../utils/backtestStrategies';

import StrategyConfigFields from './StrategyConfigFields';
import BacktestContractFields from './BacktestContractFields';
import { restoreBacktestContracts, useBacktestContracts } from './useBacktestContracts';

const SingleBacktestResult = lazy(() => import('./SingleBacktestResult'));
const BatchBacktestResult = lazy(() => import('./BatchBacktestResult'));
const { Option } = Select;

const BacktestPage = () => {
  const { results, symbols, setSymbols, savedFormValues, setSavedFormValues, savedStrategyType, setSavedStrategyType, selectedStrategies, setSelectedStrategies, strategyConfigs, setStrategyConfigs,
    loading, activeRun, runError, startBacktest, saveBacktestResults, autoOptimize, setAutoOptimize, currentParams, setCurrentParams,
    only159Contracts } = useBacktest();
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);
  const pageRef = useRef(null);
  const configRef = useRef(null);
  const resultsRef = useRef(null);
  useEffect(() => {
    if (!loading) return;
    pageRef.current?.parentElement?.scrollTo({ top: 0, behavior: 'instant' });
    configRef.current?.scrollTo({ top: 0, behavior: 'instant' });
    resultsRef.current?.scrollTo({ top: 0, behavior: 'instant' });
  }, [loading]);
  const [defaultDateRange] = useState(() => [
    dayjs('2025-01-01'),
    dayjs(new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' })),
  ]);
  const [strategyType, setStrategyType] = useState(savedStrategyType || STAGE_PLUS);
  const [quoteInfo, setQuoteInfo] = useState(null);
  const quoteController = useRef(null);
  const initialDraft = useRef(savedFormValues);
  const [isFullScreen, setIsFullScreen] = useState(false);
  
  // Local cache for lists to avoid repeated API calls if we were to move this to context fully
  // For now, we fetch on mount if symbols is empty or just fetch every time to be safe
  const [futuresList, setFuturesList] = useState([]);
  const [stockList, setStockList] = useState([]);
  const contracts = useBacktestContracts(form);
  const { market: selectedMarket, provider: selectedProvider } = contracts;
  const selectedSource = Form.useWatch('data_source', form) || 'main';
  const contractMode = contracts.months.length > 0;

  const cancelQuote = useCallback(() => quoteController.current?.abort(), []);
  const fetchQuote = useCallback((symbol, overrides = {}) => {
    cancelQuote();
    setQuoteInfo(null);
    let targetSymbol = Array.isArray(symbol) ? (symbol.length === 1 ? symbol[0] : null) : symbol;
    if (!targetSymbol) return;
    const marketType = form.getFieldValue('market_type') || 'futures';
    let dataSource = overrides.data_source || form.getFieldValue('data_source') || 'main';
    let dataProvider = overrides.data_provider || form.getFieldValue('data_provider') || (marketType === 'stock' ? 'akshare' : 'tqsdk');
    const months = normalizeContractMonths(Object.hasOwn(overrides, 'contract_month') ? overrides.contract_month : form.getFieldValue('contract_month'));
    if (months.length > 1) return;
    if (months.length === 1 && marketType === 'futures') {
        const specific = applyContractBacktest({ symbol: targetSymbol, market_type: marketType, data_provider: dataProvider }, months[0]);
        targetSymbol = specific.symbol;
        dataSource = specific.data_source;
        dataProvider = specific.data_provider;
    }
    const controller = new AbortController();
    quoteController.current = controller;
    axios.get('/api/quote/latest', { signal: controller.signal,
        params: { symbol: targetSymbol, market_type: marketType, data_source: dataSource, data_provider: dataProvider } })
      .then(res => {
        if (!controller.signal.aborted) setQuoteInfo(res.data);
      })
      .catch(err => {
        if (!controller.signal.aborted) console.error('Failed to fetch quote', err);
      });
  }, [cancelQuote, form]);

  const switchSymbols = useCallback((marketType, list) => {
    setSymbols(list || []);

    if (list && list.length > 0) {
      const defaultSymbol = defaultTradingSymbol(list, marketType);

      // 默认选中一个，作为数组
      form.setFieldsValue({
        symbol: [defaultSymbol.code],
        contract_multiplier: defaultSymbol.multiplier
      });
      fetchQuote(defaultSymbol.code);
    } else {
      form.setFieldsValue({ symbol: [] });
      fetchQuote(null);
    }
  }, [fetchQuote, form, setSymbols]);

  // Fetch symbols on mount
  useEffect(() => {
    let active = true;
    // Restore the submitted form immediately, even while catalog requests are pending.
    const draft = initialDraft.current;
    if (draft) {
        const marketType = draft.market_type || 'futures';
        const initialValues = { ...draft,
            date_range: draft.date_range === undefined ? defaultDateRange : draft.date_range,
            entry_delay_bars: draft.entry_delay_bars ?? 0,
            exit_delay_bars: draft.exit_delay_bars ?? 0,
            data_provider: draft.data_provider || (marketType === 'stock' ? 'akshare' : 'tqsdk') };
        if (initialValues.symbol && !Array.isArray(initialValues.symbol)) initialValues.symbol = [initialValues.symbol];
        Object.assign(initialValues, restoreBacktestContracts(initialValues, marketType, defaultDateRange));
        form.setFieldsValue(initialValues);
    } else {
        form.setFieldsValue({ ...configuredStrategyValues(STAGE_PLUS, {}, {}),
          market_type: 'futures', period: '60' });
    }
    const fetchData = async () => {
      try {
        const [futuresRes, stockRes] = await Promise.all([
          axios.get('/api/symbols?market_type=futures'),
          axios.get('/api/symbols?market_type=stock')
        ]);
        
        const fList = futuresRes.data.futures || [];
        const sList = stockRes.data.stocks || [];
        if (!active) return;
        
        setFuturesList(fList);
        setStockList(sList);
        
        const currentValues = form.getFieldsValue(true);
        const marketType = currentValues.market_type || 'futures';
        if (draft || currentValues.symbol?.length) {
            const list = marketType === 'stock' ? sList : fList;
            setSymbols(list || []);
            // 强制刷新 multiplier (防止保存的旧值有误)
            if (currentValues.symbol && currentValues.symbol.length === 1) {
                const targetSymbol = list.find(s => s.code === currentValues.symbol[0]);
                if (targetSymbol) {
                    form.setFieldsValue({ contract_multiplier: targetSymbol.multiplier });
                }
            }
            fetchQuote(currentValues.symbol);
        } else {
            // Initialize with futures
            switchSymbols(marketType, marketType === 'stock' ? sList : fList);
        }
      } catch (err) {
        if (!active) return;
        console.error(err);
        message.error('无法连接到后端服务获取品种数据');
      }
    };
    fetchData();
    
    return () => { active = false; cancelQuote(); };
  }, [cancelQuote, defaultDateRange, fetchQuote, form, setSymbols, switchSymbols]);

  const onContractChange = selection => {
    const months = contracts.change(selection);
    setSavedFormValues(form.getFieldsValue(true));
    fetchQuote(form.getFieldValue('symbol'), { contract_month: months });
  };

  const onSymbolChange = (value) => {
    contracts.clear();
    // value 是数组
    if (Array.isArray(value) && value.length > 0) {
        // 取最后一个选中的作为参考来设置乘数
        const lastSelected = value[value.length - 1];
        const selected = symbols.find(s => s.code === lastSelected);
        if (selected) {
            form.setFieldsValue({ contract_multiplier: selected.multiplier });
        }
        // 如果只选了一个，获取行情；否则清空行情面板以免混淆
        if (value.length === 1) {
            fetchQuote(lastSelected);
        } else {
            fetchQuote(null);
        }
    } else {
        fetchQuote(null);
    }
    setSavedFormValues(form.getFieldsValue());
  };

  const activateStrategy = name => {
    const currentValues = form.getFieldsValue(true);
    const configs = { ...strategyConfigs, [strategyType]: pickStrategyParameters(currentValues) };
    setStrategyConfigs(configs);
    setStrategyType(name); setSavedStrategyType(name);
    form.setFieldsValue({ ...Object.fromEntries(strategyParameterKeys.map(key => [key, undefined])),
      ...configuredStrategyValues(name, {}, configs[name]),
      ...(requiresFutures60(name) ? { period: '60' } : {}) });
    setSavedFormValues(form.getFieldsValue(true));
  };

  const onFinish = async (values) => {
    if (loading) return;
    let selectedSymbols = values.symbol;
    // 类型安全检查：确保是数组
    if (selectedSymbols && !Array.isArray(selectedSymbols)) {
        selectedSymbols = [selectedSymbols];
    }

    if (!selectedSymbols || selectedSymbols.length === 0) {
        message.error('请至少选择一个品种');
        return;
    }
    let targets;
    try {
        targets = buildBacktestTargets(selectedSymbols, values.contract_month);
    } catch (error) {
        message.error(error.message);
        return;
    }

    try {
      if (!selectedStrategies.length) throw new Error('请至少选择一个策略');
      if (selectedStrategies.some(s => usesStageReentry(s) || s === STAGE_GUARD) &&
          (Number(values.entry_delay_bars) > 1 || Number(values.exit_delay_bars) > 1)) {
          throw new Error('分阶段保护要求下一根开盘执行，请将开平仓延迟设为0');
      }
      if (selectedStrategies.some(requiresFutures60) && (values.period !== '60' || values.market_type !== 'futures')) {
          throw new Error('所选策略需要使用期货 60 分钟周期');
      }
      const configs = { ...strategyConfigs, [strategyType]: pickStrategyParameters(values) };
      setStrategyConfigs(configs);
      const strategyParameters = selectedStrategies.map(name => {
          const strategyValues = configuredStrategyValues(name, values, configs[name]);
          return {name, params:buildStrategyParameters(name, strategyValues)};
      });
      const tasks = targets.flatMap(target => strategyParameters.map(({name, params}) => {
              const symbolObj = symbols.find(item => item.code === target.base_symbol);
              let payload = {
                  symbol: target.base_symbol, period: values.period, market_type: values.market_type || 'futures',
                  data_source: values.data_source || 'main', synthesize_60: values.synthesize_60 || false,
                  data_provider: values.data_provider || (values.market_type === 'stock' ? 'akshare' : 'tqsdk'),
                  strategy_name: name, strategy_params: { ...params, contract_multiplier: symbolObj?.multiplier || values.contract_multiplier || 1 },
                  initial_cash: Number(values.initial_cash || DEFAULT_INITIAL_CASH), auto_optimize: OPTIMIZABLE_STRATEGIES.has(name) && autoOptimize,
              };
              if (target.contract_month) {
                  const endDate = values.contract_end_dates?.[target.contract_month];
                  payload = applyContractBacktest({ ...payload, contract_end_date: endDate?.format('YYYY-MM-DD') }, target.contract_month);
              } else if (values.date_range?.length === 2) {
                  payload.start_date = values.date_range[0]?.format('YYYY-MM-DD');
                  payload.end_date = values.date_range[1]?.format('YYYY-MM-DD');
              }
              return { payload, symbolName: symbolObj?.name };
      }));
      setCurrentParams(tasks[0].payload.strategy_params);
      setSavedFormValues({ ...values });
      await startBacktest({ tasks, strategy: selectedStrategies.length > 1 ? '多策略回测' : strategyType, period: values.period,
        provider: tasks[0].payload.data_provider,
        unit: selectedStrategies.length > 1 ? '组合' : normalizeContractMonths(values.contract_month).length ? '合约' : '品种' });

    } catch (error) {
      console.error(error);
      message.error('执行出错: ' + error.message);
    }
  };

  const handleSaveBacktest = async () => {
    if (!results) return;
    setSaving(true);
    try {
      const count = await saveBacktestResults(results, {
        symbol: form.getFieldValue('symbol'), period: form.getFieldValue('period'),
        strategy_name: strategyType, strategy_params: currentParams || {},
      });
      if (!count) message.warning('暂无成功的回测结果可保存');
      else message.success(count > 1 ? `已保存 ${count} 项回测结果` : '回测结果已保存');
    } catch (error) {
      message.error('保存未全部完成，重试会跳过已保存项目：' + error.message);
    } finally { setSaving(false); }
  };

  return (
    <div ref={pageRef} className="backtest-page" style={{ height: '100%', minHeight: 0, boxSizing: 'border-box', padding: '20px 24px', overflow: 'hidden' }}>
        <Row gutter={20} style={{ height: '100%', minHeight: 0 }}>
            <Col span={isFullScreen ? 0 : 6} style={{ height: '100%', minHeight: 0, minWidth: 0, display: isFullScreen ? 'none' : 'block' }}>
            <Card ref={configRef} className="analysis-card" title={<span style={{ fontWeight: 700 }}><SafetyCertificateOutlined style={{ color: 'var(--brand)', marginRight: 6 }} />策略配置</span>} variant="borderless" style={{ height: '100%', overflowY: 'auto' }}>
                <div style={{ fontSize: 11, fontWeight: 700, letterSpacing: '1px', color: 'var(--text-muted)', marginBottom: 12 }}>01 · 标的与行情</div>
                <Form form={form} layout="vertical" onFinish={onFinish} 
                    onValuesChange={(changedValues, allValues) => {
                        setSavedFormValues(allValues);
                        setStrategyConfigs(previous => ({...previous,[strategyType]:pickStrategyParameters(allValues)}));
                    }}
                    initialValues={{
                    market_type: 'futures',
                    initial_cash: DEFAULT_INITIAL_CASH,
                    period: '60',
                    date_range: defaultDateRange,
                    entry_delay_bars: 0,
                    exit_delay_bars: 0,
                    fast_period: 20,
                    slow_period: 55,
                    atr_period: 14,
                    atr_multiplier: 2.0,
                    risk_per_trade: 0.02,
                    contract_multiplier: 30,
                    ma_period: 55,
                    macd_fast: 12,
                    macd_slow: 26,
                    macd_signal: 9
                }}>
                <Form.Item name="market_type" label="市场类型">
                    <Select onChange={(val) => {
                        contracts.clear();
                        form.setFieldsValue({ symbol: undefined });
                        if (val === 'stock') {
                            form.setFieldsValue({ data_source: 'main', data_provider: 'akshare' });
                        } else {
                            form.setFieldsValue({ data_provider: 'tqsdk' });
                        }
                        switchSymbols(val, val === 'stock' ? stockList : futuresList);
                        setSavedFormValues(form.getFieldsValue());
                    }}>
                    <Option value="futures">期货</Option>
                    <Option value="stock">股票</Option>
                    </Select>
                </Form.Item>

                <DataProviderSelect form={form} contractOnly={contractMode} onChange={(value) => fetchQuote(form.getFieldValue('symbol'), { data_provider: value })} />

                <Form.Item 
                    name="data_source" 
                    label="合约口径"
                    initialValue="main"
                    tooltip="选择'主力连续'将使用主力合约拼接数据；选择'加权指数'将使用加权指数数据(如可用)"
                    shouldUpdate={(prev, curr) => prev.market_type !== curr.market_type}
                >
                    <Select disabled={selectedMarket === 'stock' || contractMode} onChange={(value) => fetchQuote(form.getFieldValue('symbol'), { data_source: value })}>
                    <Option value="main">{contractMode ? '具体合约' : '主力连续'}</Option>
                    <Option value="weighted" disabled={selectedProvider === 'akshare'}>{selectedProvider === 'tqsdk' ? '加权指数（天勤）' : '加权指数'}</Option>
                    </Select>
                </Form.Item>

                {selectedMarket === 'futures' && selectedProvider === 'akshare' && selectedSource === 'weighted' && !contractMode &&
                    <Alert type="warning" showIcon message="新浪未提供可确认的加权指数；请选择主力连续，或切换天勤 / 掘金。" />}
                {selectedMarket === 'futures' && selectedProvider === 'tqsdk' && selectedSource === 'weighted' && !contractMode &&
                    <Alert type="info" showIcon style={{ marginBottom: 16 }}
                        message="天勤加权指数回测"
                        description="采用各在市合约昨持仓量加权的品种指数。该指数不可直接交易，收益为按指数价格模拟的结果；选择具体合约会切换为该合约行情。" />}


                <Form.Item name="initial_cash" label="初始资金">
                    <Input type="number" step="10000" />
                </Form.Item>

                <Form.Item noStyle shouldUpdate={(prev, curr) => prev.market_type !== curr.market_type}>
                    {() => {
                        return (
                            <Form.Item name="symbol" label={`交易品种 (共${symbols.length}个)`} rules={[{ required: true }]}>
                                    <Select 
                                    onChange={onSymbolChange}
                                    showSearch
                                    mode="multiple"
                                    maxTagCount="responsive"
                                    placeholder="选择或搜索品种 (支持多选)"
                                    filterOption={(input, option) => {
                                        const children = option.children ? option.children.toString().toLowerCase() : '';
                                        const value = option.value ? option.value.toString().toLowerCase() : '';
                                        const inputLower = input.toLowerCase();
                                        return children.includes(inputLower) || value.includes(inputLower);
                                    }}
                                    >
                                    {symbols.map(s => (
                                        <Option key={s.code} value={s.code}>{s.name}</Option>
                                    ))}
                                    </Select>
                            </Form.Item>
                        );
                    }}
                </Form.Item>

                <BacktestContractFields contracts={contracts} disabled={loading} selectedStrategies={selectedStrategies}
                    only159Contracts={only159Contracts} onChange={onContractChange} />

                <ContractInfo 
                    form={form} 
                    quoteInfo={quoteInfo} 
                />

                <Divider style={{ margin: '14px 0' }} />
                <div style={{ fontSize: 11, fontWeight: 700, letterSpacing: '1px', color: 'var(--text-muted)', marginBottom: 12 }}>02 · 策略与执行</div>

                <StrategyConfigFields
                    strategyType={strategyType}
                    selectedStrategies={selectedStrategies}
                    setSelectedStrategies={setSelectedStrategies}
                    activateStrategy={activateStrategy}
                    loading={loading}
                    autoOptimize={autoOptimize}
                    setAutoOptimize={setAutoOptimize}
                >
                    <Form.Item label="回测周期" name="period">
                        <Select>
                        <Option value="daily">日线</Option>
                        <Option value="weekly">周线</Option>
                        <Option value="60">60分钟</Option>
                        <Option value="30">30分钟</Option>
                        <Option value="15">15分钟</Option>
                        <Option value="5">5分钟</Option>
                        </Select>
                    </Form.Item>

                    <Form.Item label="时间范围" name="date_range" hidden={contractMode}>
                        <DatePicker.RangePicker style={{ width: '100%' }} />
                    </Form.Item>

                    <Row gutter={12}>
                        {[['entry_delay_bars', '开仓 K 线'], ['exit_delay_bars', '平仓 K 线']].map(([name, label]) => (
                            <Col span={12} key={name}>
                                <Form.Item name={name} label={label} tooltip="0 为不额外延迟，在下一根开盘成交；1 也沿用下一根开盘，2 = 第二根。" rules={[
                                    { required: true, message: '请输入 K 线根数' },
                                    { validator: (_, value) => value == null || (Number.isInteger(value) && value >= 0) ? Promise.resolve() : Promise.reject(new Error('须为大于等于 0 的整数')) },
                                ]}>
                                    <InputNumber min={0} precision={0} style={{ width: '100%' }} />
                                </Form.Item>
                            </Col>
                        ))}
                    </Row>
                    <div style={{ color: 'var(--text-muted)', fontSize: 12, lineHeight: 1.7, marginTop: -8, marginBottom: 20 }}>
                        默认 0 = 不额外延迟，下一根开盘成交；1 沿用下一根开盘，2 = 第二根开盘。适用于信号市价单；反手取两者较大值，止盈止损挂单保持触价成交。
                    </div>
                </StrategyConfigFields>

                <Form.Item style={{ marginBottom: 10 }}>
                    <Button 
                    type="primary" 
                    htmlType="submit" 
                    loading={loading} 
                    block 
                    size="large"
                    icon={<PlayCircleOutlined />}
                    style={{ 
                        height: '44px', 
                        fontSize: '15px', 
                        fontWeight: 600, 
                        borderRadius: '10px', 
                    }}
                    >
                    开始回测
                    </Button>
                </Form.Item>
                <Row gutter={10}>
                    <Col span={12}>
                        <Tooltip title="保存当前回测配置和结果">
                        <Button icon={<SaveOutlined />} onClick={handleSaveBacktest} loading={saving} block disabled={!results}>
                            保存结果
                        </Button>
                        </Tooltip>
                    </Col>
                    <Col span={12}>
                        <Tooltip title="重新运行回测以刷新图表">
                        <Button icon={<ReloadOutlined />} onClick={form.submit} disabled={loading} block>
                            刷新图表
                        </Button>
                        </Tooltip>
                    </Col>
                </Row>
                </Form>
            </Card>
            </Col>
            
            <Col ref={resultsRef} role="region" aria-label="策略回测结果" tabIndex={0} span={isFullScreen ? 24 : 18} style={{ height: '100%', minHeight: 0, minWidth: 0, overflow: 'auto' }}>
            {loading && activeRun ? <BacktestLoading run={activeRun} /> : runError ? (
                <Alert type="error" showIcon message="回测失败" description={runError} />
            ) : results ? (
                <Suspense fallback={<Skeleton active />}>{results.isBatch ? (
                    <BatchBacktestResult
                        results={results}
                        symbols={symbols}
                        isFullScreen={isFullScreen}
                        onToggleFullScreen={() => setIsFullScreen(!isFullScreen)}
                    />
                ) : (
                    <SingleBacktestResult results={results} />
                )}</Suspense>
            ) : (
                <div style={{ 
                    height: '100%', 
                    display: 'flex', 
                    justifyContent: 'center', 
                    alignItems: 'center',
                    padding: 24,
                }}>
                    <div style={{
                        maxWidth: 520,
                        width: '100%',
                        background: 'var(--bg-hero)',
                        border: '1px solid var(--border-subtle)',
                        borderRadius: 18,
                        padding: '36px 32px',
                        textAlign: 'center',
                        boxShadow: 'var(--shadow-card)',
                    }}>
                        <div style={{ width: 58, height: 58, margin: '0 auto 16px', borderRadius: 16, background: 'var(--brand-soft)', border: '1px solid var(--brand-border)', display: 'grid', placeItems: 'center', fontSize: 26, color: 'var(--brand)' }}>
                            <LineChartOutlined />
                        </div>
                        <div style={{ fontSize: 18, fontWeight: 700, color: 'var(--text-primary)', marginBottom: 8 }}>策略回测可视化工作台</div>
                        <div style={{ fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.7, marginBottom: 20 }}>
                            支持多品种 × 多策略组合回测、具体合约日期设置、水下回撤分析及 K 线信号标注。请在左侧完成配置后点击「开始回测」。
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'center', gap: 16, fontSize: 12, color: 'var(--text-muted)', flexWrap: 'wrap' }}>
                            <span><DashboardOutlined style={{ marginRight: 4, color: 'var(--brand)' }} />多维绩效</span>
                            <span><LineChartOutlined style={{ marginRight: 4, color: 'var(--brand)' }} />权益与回撤联动</span>
                            <span><SafetyCertificateOutlined style={{ marginRight: 4, color: 'var(--brand)' }} />保证金口径</span>
                        </div>
                    </div>
                </div>
            )}
            </Col>
        </Row>
    </div>
  );
};

export default BacktestPage;
