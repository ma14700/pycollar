import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  DatePicker,
  Empty,
  Form,
  Input,
  InputNumber,
  Segmented,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  message,
} from 'antd';
import {
  CheckCircleFilled,
  CloseCircleFilled,
  DownOutlined,
  LeftOutlined,
  PlayCircleOutlined,
  RightOutlined,
  TrophyOutlined,
  ZoomOutOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import axios from '../../utils/api.js';
import { backtestErrorMessage } from '../../utils/backtestTask.js';
import { contractWindow, filterContractMonthOptions } from '../../utils/contractBacktest';
import { useContractCatalog } from '../../hooks/useContractCatalog';
import { DEFAULT_FIXED_LOTS, DEFAULT_INITIAL_CASH } from '../../utils/tradingDefaults';
import { useBacktest } from '../../context/BacktestContext';
import { useTheme } from '../../context/ThemeContext';
import { getChartPalette } from '../../utils/chartTheme';
import ThemedChart from '../../components/ThemedChart';
import ContractMonthLabel from '../../components/ContractMonthLabel';
import { dailyCandleOption, hourlyCandleOption } from './candleCharts';
import DecisionAudit, { RedLines, ScenarioPaths } from './DecisionAudit';
import './AGradeBacktest.css';

const { RangePicker } = DatePicker;

const QUICK_PRESETS = [
  { label: '焦煤', product: 'JM0' },
  { label: '纯碱', product: 'SA0' },
  { label: '玻璃', product: 'FG0' },
  { label: '燃油', product: 'FU0' },
  { label: '甲醇', product: 'MA0' },
  { label: '棕榈油', product: 'P0' },
  { label: '沪银', product: 'AG0' },
  { label: '原油', product: 'SC0' },
];
const FINANCIAL_PRODUCTS = new Set(['IF0', 'IH0', 'IC0', 'IM0', 'T0', 'TF0', 'TS0', 'TL0']);

const REASON_META = {
  STOP: { text: '触及止损', color: 'green' },
  BE: { text: '保本出场', color: 'default' },
  'PARTIAL+BE': { text: '减半锁盈+保本', color: 'gold' },
  MA20_2_CLOSES: { text: '连续两根破 MA20', color: 'blue' },
  SESSION_EXIT: { text: '闭市风控出场', color: 'default' },
  OPEN: { text: '持仓中', color: 'processing' },
};
const PROVIDERS = [
  { value: 'tqsdk', label: '天勤 TqSdk' },
  { value: 'tdx', label: '通达信直连' },
  { value: 'gm', label: '掘金量化' },
];

function formatValue(value, digits = 2) {
  return Number.isFinite(value) ? value.toLocaleString('zh-CN', { maximumFractionDigits: digits }) : '—';
}

function signedValue(value, unit, digits = 2) {
  return Number.isFinite(value) ? `${value > 0 ? '+' : ''}${formatValue(value, digits)}${unit}` : '—';
}

function tradeDirection(direction) {
  return direction === 'LONG' ? '做多' : '做空';
}

function tradeReason(reason) {
  if (reason?.startsWith('TP_')) return { text: `止盈 ${reason.slice(3)}`, color: 'gold' };
  return REASON_META[reason] || { text: reason || '—', color: 'default' };
}

function returnTone(value) {
  return value > 0 ? 'ag-positive' : value < 0 ? 'ag-negative' : undefined;
}

function OpenTradeValuation({ trade }) {
  if (!trade?.valuation) return null;
  const { remaining_fraction, partial_realized, remaining_unrealized, marked_total } = trade.valuation;
  const rows = [
    ...(remaining_fraction < 1 ? [['已减仓收益', partial_realized]] : []),
    ['剩余仓位浮盈亏', remaining_unrealized],
    ['整笔期末估值', marked_total],
  ];
  return <div className="ag-open-valuation">
    <h3>期末持仓 · #{trade.id} {tradeDirection(trade.direction)} · 剩余 {formatValue(remaining_fraction * 100, 0)}%</h3>
    <dl>
      {rows.map(([label, value]) => <div key={label}>
        <dt>{label}</dt>
        <dd className={returnTone(value.r)}>{signedValue(value.r, 'R')} · {signedValue(value.points, ' 点')}</dd>
      </div>)}
    </dl>
    <p>剩仓按最后一根 K 线收盘价估值，完整平仓后计入上方统计。</p>
  </div>;
}

function TradeTags({ trade }) {
  return <Space size={4}>
    <Tag color={trade.direction === 'LONG' ? 'red' : 'green'}>{tradeDirection(trade.direction)}</Tag>
    <Tag color={trade.grade === 'A' ? 'gold' : 'blue'}>{trade.grade} · {trade.score}/6</Tag>
  </Space>;
}

function TradeInspector({ trade, checks, redLineLabels }) {
  if (!trade) return null;
  const details = [
    ['进场', formatValue(trade.entry_price)],
    ['硬止损', formatValue(trade.init_stop)],
    ['保本触发', formatValue(trade.be_price)],
    ['减半触发', formatValue(trade.partial_price)],
    ['1R 风险', `${formatValue(trade.risk_pts)} 点`],
    ['初始仓位', `${trade.lots} 手 · ${formatValue(100 * trade.position_weight)}%`],
    ['计划资金风险', `${formatValue(trade.risk_cash)} 元 · ${formatValue(trade.risk_pct)}%`],
    ['参考日线', trade.daily_date],
    ['加权 MA144', formatValue(trade.weighted_ma144)],
    ['加权总持仓单日变化', signedValue(trade.weighted_oi_pct, '%')],
  ];
  return <aside className="ag-trade-inspector" aria-label="当前交易详情">
    <div className="ag-inspector-heading">
      <h3>交易 #{trade.id}</h3>
      <TradeTags trade={trade} />
    </div>
    <div className="ag-trade-outcome">
      <strong className={returnTone(trade.r_mult)}>{signedValue(trade.r_mult, 'R')}</strong>
      <span>{trade.reason === 'OPEN' ? '期末估值' : tradeReason(trade.reason).text} · 最高 {signedValue(trade.max_r, 'R')}</span>
    </div>
    <dl className="ag-trade-times">
      <div><dt>进场时间</dt><dd>{trade.entry_time}</dd></div>
      <div><dt>{trade.reason === 'OPEN' ? '估值时间' : '出场时间'}</dt><dd>{trade.exit_time?.replace(' (持仓中)', '') || '—'}</dd></div>
      <div><dt>{trade.reason === 'OPEN' ? '估值价格' : '出场价'}</dt><dd>{formatValue(trade.exit_price)}</dd></div>
    </dl>
    <dl className="ag-trade-levels">
      {details.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>
    {trade.add && <p>加仓 {trade.add.lots} 手 · {trade.add.time} · 成交 {formatValue(trade.add.price)} · 新止损 {formatValue(trade.add.stop)}</p>}
    {trade.fills?.some(fill => fill.reason === 'PARTIAL') && trade.fills.filter(fill => fill.reason === 'PARTIAL').map(fill =>
      <p key={fill.time}>减仓 {fill.lots} 手 · {fill.time} · 成交 {formatValue(fill.price)}</p>)}
    <details className="ag-trade-checks">
      <summary>六项评分 <span>{trade.score}/6 <DownOutlined /></span></summary>
      <ul>{['c1', 'c2', 'c3', 'c4', 'c5', 'c6'].map(key => (
        <li key={key}>
          {trade.checks?.[key] ? <CheckCircleFilled className="ag-check-pass" /> : <CloseCircleFilled className="ag-check-fail" />}
          <span>{checks[key] || key.toUpperCase()}</span>
          <small>{trade.checks?.[key] ? '通过' : '未达标'}</small>
        </li>
      ))}</ul>
    </details>
    <RedLines decision={trade.audit} labels={redLineLabels}/>
    <ScenarioPaths decision={trade.audit}/>
  </aside>;
}

export default function AGradeBacktestPage() {
  const { isDark } = useTheme();
  const palette = useMemo(() => getChartPalette(isDark), [isDark]);
  const [form] = Form.useForm();
  const { only159Contracts } = useBacktest();
  const product = Form.useWatch('product', form);
  const provider = Form.useWatch('data_provider', form) || 'tqsdk';
  const catalog = useContractCatalog(product, provider);

  const [futuresList, setFuturesList] = useState([]);
  const [loading, setLoading] = useState(false);
  const activeRequest = useRef(null);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [activeTab, setActiveTab] = useState('chart');
  const workspaceRef = useRef(null);
  const [selectedTradeId, setSelectedTradeId] = useState(null);
  const [dailyTrack, setDailyTrack] = useState('contract');

  useEffect(() => {
    const controller = new AbortController();
    axios
      .get('/api/symbols?market_type=futures', { signal: controller.signal })
      .then(({ data }) => {
        if (controller.signal.aborted) return;
        setFuturesList((data?.futures || []).filter((item) => !FINANCIAL_PRODUCTS.has(item.code)));
      })
      .catch(() => {});
    return () => { controller.abort(); activeRequest.current?.abort(); };
  }, []);

  const runBacktest = async (values) => {
    if (activeRequest.current) return;
    const range = values.date_range || [dayjs().startOf('year'), dayjs()];
    const [start_date, end_date] = range.map((date) => date.format('YYYY-MM-DD'));
    let macroCalendar = null;
    if (values.macro_calendar?.trim()) {
      try {
        macroCalendar = JSON.parse(values.macro_calendar);
      } catch {
        setError('宏观日历须填写有效的 JSON。');
        return;
      }
    }

    const controller = new AbortController();
    activeRequest.current = controller;
    setLoading(true);
    setError('');
    try {
      const payload = {
        symbol: values.product,
        contract_month: values.contract_month,
        start_date,
        end_date,
        data_provider: values.data_provider,
        initial_cash: values.initial_cash,
        planned_lots: values.planned_lots,
        scale_in: values.scale_in === true,
        macro_calendar: macroCalendar,
      };
      const { data } = await axios.post('/api/a-grade/keep-simple-v2', payload, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setResult(data);
      setDailyTrack('contract');
      setSelectedTradeId(data?.trades?.length ? data.trades[0].id : null);
      message.success(`回测完成，${data.symbol} 已平仓 ${data.summary.trades} 笔`);
    } catch (err) {
      if (controller.signal.aborted) return;
      const detail = err.response?.data?.detail;
      setError(typeof detail === 'string' || Array.isArray(detail) ? backtestErrorMessage(err) : 'Keep Simple v2.0 回测失败，请检查回测配置后重试。');
    } finally {
      if (activeRequest.current === controller) activeRequest.current = null;
      if (!controller.signal.aborted) setLoading(false);
    }
  };

  const applyPreset = (preset) => {
    if (form.getFieldValue('product') !== preset.product) {
      form.setFieldsValue({ product: preset.product, contract_month: undefined });
    }
  };

  const chooseContract = month => {
    const { start_date, end_date } = contractWindow(month);
    const today = dayjs().format('YYYY-MM-DD');
    form.setFieldValue('date_range', [dayjs(start_date), dayjs(today < end_date && today >= start_date ? today : end_date)]);
  };

  const selectedTrade = useMemo(() => {
    if (!result?.trades?.length || selectedTradeId == null) return null;
    return result.trades.find((t) => t.id === selectedTradeId) || null;
  }, [result, selectedTradeId]);

  const stepSelectedTrade = (delta) => {
    if (!result?.trades?.length) return;
    if (!selectedTrade) {
      setSelectedTradeId(result.trades[0].id);
      return;
    }
    const idx = result.trades.findIndex((t) => t.id === selectedTrade.id);
    const nextIdx = (idx + delta + result.trades.length) % result.trades.length;
    setSelectedTradeId(result.trades[nextIdx].id);
  };

  const dailySeries = dailyTrack === 'weighted' ? result?.weighted_daily_kline : result?.daily_kline;
  const dailyOption = useMemo(() => dailyCandleOption(dailySeries, result?.kline, selectedTrade, palette),
    [dailySeries, result, selectedTrade, palette]);
  const hourlyOption = useMemo(() => hourlyCandleOption(result?.kline, result?.trades || [], selectedTrade, palette),
    [result, selectedTrade, palette]);

  const equityOption = useMemo(() => {
    const eq = result?.equity_curve || [];
    if (!eq.length) {
      return { title: { text: '暂无交易曲线', left: 'center', top: 'center' } };
    }
    return {
      animation: false,
      legend: { top: 4 },
      tooltip: { trigger: 'axis' },
      grid: { left: 48, right: 20, top: 34, bottom: 26 },
      xAxis: { type: 'category', data: eq.map((x) => `#${x.id} ${x.date.slice(5, 10)}`), axisLabel: { fontSize: 10 } },
      yAxis: { type: 'value', axisLabel: { formatter: '{value}R', fontSize: 10 } },
      series: [
        {
          name: '单笔 R',
          type: 'bar',
          barMaxWidth: 24,
          data: eq.map((x) => ({
            value: x.r_mult,
            itemStyle: {
              color: x.r_mult > 0 ? palette.up : x.r_mult < 0 ? palette.down : '#94a3b8',
              opacity: x.score >= 5 ? 0.55 : 0.25,
            },
          })),
        },
        {
          name: '等权累计 R',
          type: 'line',
          step: 'end',
          data: eq.map((x) => x.cum_r),
          lineStyle: { width: 2, color: '#38bdf8', type: 'dashed' },
          itemStyle: { color: '#38bdf8' },
        },
        {
          name: '仓位加权 R',
          type: 'line',
          step: 'end',
          data: eq.map((x) => x.weighted_cum_r),
          lineStyle: { width: 2.5, color: '#f59e0b' },
          itemStyle: { color: '#f59e0b' },
        },
      ],
    };
  }, [result, palette]);

  const openTrade = (id) => {
    setSelectedTradeId(id);
    setActiveTab('chart');
    workspaceRef.current?.scrollIntoView({ block: 'start' });
  };

  const columns = [
    {
      title: '交易',
      dataIndex: 'id',
      width: 75,
      fixed: 'left',
      rowScope: 'row',
      render: (id) => <Button className="ag-row-link" type="link" size="small" aria-label={`在 K 线图中查看交易 ${id}`}
        onClick={(event) => { event.stopPropagation(); openTrade(id); }}>#{id}</Button>,
    },
    { title: '进场时间', dataIndex: 'entry_time', width: 155 },
    { title: '方向 / 评级', key: 'direction', width: 106, render: (_, trade) => <TradeTags trade={trade} /> },
    {
      title: '出场或估值',
      key: 'exit',
      width: 190,
      render: (_, trade) => <>
        {trade.exit_time?.replace(' (持仓中)', '') || '—'} <strong>{formatValue(trade.exit_price)}</strong>
      </>,
    },
    {
      title: '结果',
      dataIndex: 'reason',
      width: 120,
      render: (reason) => {
        const meta = tradeReason(reason);
        return <Tag color={meta.color}>{meta.text}</Tag>;
      },
    },
    {
      title: '已平仓收益 / 期末估值',
      key: 'pnl',
      width: 170,
      render: (_, trade) => <div className="ag-row-return">
        <strong className={returnTone(trade.r_mult)}>{signedValue(trade.r_mult, 'R')}</strong>
        <small>{trade.reason === 'OPEN' && '估值 · '}{signedValue(trade.pnl_pts, ' 点')} · {formatValue(trade.position_weight)}x 仓位</small>
      </div>,
    },
  ];

  const summary = result?.summary;
  const openTradeAtEnd = result?.trades?.find((trade) => trade.reason === 'OPEN');
  const hasClosedTrades = Boolean(summary?.trades);
  const metrics = summary ? [
    ['平仓笔数', formatValue(summary.trades, 0), `A ${summary.a_count} 笔 · B ${summary.b_count} 笔`],
    ['分仓加权收益', signedValue(summary.active_weighted_r, 'R'),
      '以初始手数占计划手数计权',
      returnTone(summary.active_weighted_r)],
    ['等权累计收益', signedValue(summary.equal_r, 'R'),
      `A ${signedValue(summary.a_r, 'R')} · B ${signedValue(summary.b_r, 'R')}`, returnTone(summary.equal_r)],
    ['等权累计点数', signedValue(summary.points, ' 点'),
      `Profit Factor ${summary.profit_factor === 'inf' ? '∞' : formatValue(summary.profit_factor)}`, returnTone(summary.points)],
    ['已平仓盈亏', signedValue(summary.pnl_cash, ' 元'), `已实现后资金 ${formatValue(summary.final_equity)} 元`, returnTone(summary.pnl_cash)],
    ['已平仓胜率', hasClosedTrades ? `${formatValue(summary.win_rate_pct, 2)}%` : '—',
      `${summary.wins} 盈 · ${summary.breakevens} 平 · ${summary.losses} 亏${hasClosedTrades ? ` · 非亏率 ${formatValue(summary.non_loss_rate_pct, 2)}%` : ''}`],
  ] : [];
  const dates = result?.params;
  const hasTrades = Boolean(result?.trades?.length);
  const replayChartKey = `${result?.symbol}-${dates?.start_date}-${dates?.end_date}-${selectedTradeId ?? 'all'}`;
  const resultTabs = result ? [
    {
      key: 'chart',
      label: 'K 线复盘',
      children: <>
        <div className="ag-chart-toolbar">
          <div>
            <h3>K 线与交易信号</h3>
            <span>{result.data_info.contract_provider_symbol} · 加权 {result.data_info.provider_symbol}</span>
          </div>
          {hasTrades && <Space size={6} wrap>
            <Button size="small" icon={<LeftOutlined />} onClick={() => stepSelectedTrade(-1)}>上一笔</Button>
            <Button size="small" icon={<RightOutlined />} onClick={() => stepSelectedTrade(1)}>下一笔</Button>
            <Button size="small" icon={<ZoomOutOutlined />} disabled={!selectedTrade} onClick={() => setSelectedTradeId(null)}>看全景</Button>
          </Space>}
        </div>
        <div className={`ag-chart-layout${selectedTrade ? ' ag-chart-layout-focused' : ''}`}>
          <div className="ag-chart-stack">
            <section className="ag-chart-plot ag-candle-panel" aria-labelledby="ag-daily-chart-title">
              <div className="ag-candle-heading">
                <div>
                  <h4 id="ag-daily-chart-title">{dailyTrack === 'weighted' ? result.weighted_symbol : result.symbol} 日线</h4>
                  <p>日线双轨核对 · MA144、DKX / MADKX</p>
                </div>
                <Segmented aria-label="日线行情" value={dailyTrack} onChange={setDailyTrack}
                  options={[{ label: '合约', value: 'contract' }, { label: '加权', value: 'weighted' }]}/>
              </div>
              {dailyOption ? <ThemedChart option={dailyOption} height="clamp(280px, 38vh, 380px)" chartKey={`day-${dailyTrack}-${replayChartKey}`}/> :
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该区间暂无可展示的日线"/>}
            </section>
            <section className="ag-chart-plot ag-candle-panel" aria-labelledby="ag-hourly-chart-title">
              <div className="ag-candle-heading">
                <div>
                  <h4 id="ag-hourly-chart-title">{result.symbol} 60 分钟 K 线</h4>
                  <p>按交易时段聚合 15m · MA20、MA55 与 MACD</p>
                </div>
                {hourlyOption && <span>{result.kline.dates.length} 根</span>}
              </div>
              {hourlyOption ? <ThemedChart option={hourlyOption} height="clamp(380px, 51vh, 500px)" chartKey={`hour-${replayChartKey}`}/> :
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该区间暂无可展示的 60 分钟线"/>}
            </section>
          </div>
          <TradeInspector trade={selectedTrade} checks={result.check_labels || {}} redLineLabels={result.red_line_labels}/>
        </div>
      </>,
    },
    {
      key: 'returns',
      label: '收益对比',
      children: <div className="ag-result-pane">
        <h3 id="ag-returns-title">已平仓累计 R</h3>
        {hasClosedTrades ? <figure className="ag-returns-figure">
          <figcaption id="ag-returns-caption">
            等权最大回撤 {formatValue(summary.equal_max_dd_r, 3)}R · 仓位加权最大回撤 {formatValue(summary.weighted_max_dd_r, 3)}R
          </figcaption>
          <div className="ag-chart-plot" role="img" aria-labelledby="ag-returns-title" aria-describedby="ag-returns-caption">
            <ThemedChart option={equityOption} height={360} chartKey={`eq-${result.symbol}-${summary.trades}`}/>
          </div>
        </figure> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该区间暂无完整平仓，未生成累计曲线"/>}
      </div>,
    },
    {
      key: 'trades',
      label: `交易明细${hasTrades ? `（${result.trades.length}）` : ''}`,
      children: <div className="ag-result-pane ag-trade-table">
        <p>点选一笔交易，在 K 线图中查看进出场、止损止盈和六项评分。</p>
        <Table size="small" sticky rowKey="id" columns={columns} dataSource={result.trades || []}
          locale={{ emptyText: '该区间暂无符合条件的交易' }}
          pagination={{ pageSize: 10, hideOnSinglePage: true, showSizeChanger: false }}
          scroll={{ x: 760 }}
          rowClassName={(trade) => trade.id === selectedTradeId ? 'ant-table-row-selected' : ''}
          onRow={(trade) => ({ onClick: () => openTrade(trade.id) })}/>
      </div>,
    },
  ] : [];

  return (
    <div className="ag-backtest">
      <header className="ag-page-header">
        <div className="ag-page-icon" aria-hidden="true"><TrophyOutlined /></div>
        <div>
          <h1>A 级回测报告</h1>
          <p>Keep Simple v2.0 · 加权判方向 · 具体合约撮合</p>
        </div>
      </header>

      <Card className="ag-config-card">
        <Form form={form} layout="vertical" disabled={loading} onFinish={runBacktest}
          initialValues={{
            product: 'JM0',
            data_provider: 'tqsdk',
            date_range: [dayjs().startOf('year'), dayjs()],
            initial_cash: DEFAULT_INITIAL_CASH,
            planned_lots: DEFAULT_FIXED_LOTS,
            scale_in: false,
          }}>
          <div className="ag-config-heading">
            <h2>回测设置</h2>
            <Button type="primary" htmlType="submit" icon={<PlayCircleOutlined aria-hidden="true" />} loading={loading}>
              运行回测
            </Button>
          </div>
          <div className="ag-config-grid">
            <Form.Item name="product" label="加权品种" rules={[{ required: true, message: '请选择加权品种' }]}>
              <Select showSearch optionFilterProp="label" onChange={() => form.setFieldValue('contract_month', undefined)} options={futuresList.length ?
                futuresList.map((item) => ({ value: item.code, label: item.name })) :
                QUICK_PRESETS.map((preset) => ({ value: preset.product, label: preset.label }))}/>
            </Form.Item>
            <Form.Item name="data_provider" label="行情源"><Select options={PROVIDERS}/></Form.Item>
            <Form.Item name="contract_month" htmlFor={null} label={<ContractMonthLabel label="具体交易合约" />}
              rules={[{ required: true, message: '请选择具体合约' }]}
              extra={catalog.error && <span>{catalog.error}<Button type="link" onClick={catalog.retry}>重试</Button></span>}>
              <Select aria-label="具体交易合约" showSearch optionFilterProp="label"
                options={filterContractMonthOptions(catalog.options, only159Contracts)} loading={catalog.loading}
                onChange={chooseContract} placeholder="选择历史合约" />
            </Form.Item>
            <Form.Item className="ag-date-field" name="date_range" label="回测区间"
              rules={[{ required: true, message: '请选择回测区间' }]}><RangePicker allowClear={false}/></Form.Item>
            <Form.Item name="initial_cash" label="初始资金（元）" rules={[{ required: true }]}><InputNumber min={1} style={{ width: '100%' }}/></Form.Item>
            <Form.Item name="planned_lots" label="满计划手数" rules={[{ required: true }]}><InputNumber min={1} max={100000} precision={0} style={{ width: '100%' }}/></Form.Item>
            <Form.Item name="scale_in" label="A 级半仓先行" valuePropName="checked"
              tooltip="A 级可先开半计划仓。只有回踩确认且移动止损后总账不亏时，才允许加一次仓。">
              <Switch/>
            </Form.Item>
          </div>
          <details>
            <summary>宏观日历（可选）</summary>
            <Form.Item name="macro_calendar" label="历史宏观日历 JSON" extra="时间使用北京时间。提供起止时间和覆盖区间内的事件。缺失覆盖时环境项记 0 分。">
              <Input.TextArea rows={4} placeholder={'{"covered_from":"2026-08-01T00:00:00","covered_to":"2026-12-01T23:59:00","events":[{"time":"2026-09-01T22:00:00","title":"某宏观数据","importance":4,"known_at":"2026-08-20T09:00:00"}]}'} />
            </Form.Item>
          </details>
          <div className="ag-preset-row">
            <span>快速选品种</span>
            {QUICK_PRESETS.map((preset) => <Button key={preset.label} htmlType="button" size="small" disabled={loading} onClick={() => applyPreset(preset)}>
              {preset.label}
            </Button>)}
          </div>
          {error && <Alert className="ag-run-alert" type="error" showIcon message={error}/>}
        </Form>
      </Card>

      {result ? <section className="ag-results" aria-label="回测结果" aria-busy={loading}>
        <div className="ag-results-heading">
          <h2>回测结果 <b>{result.symbol}</b> <small>加权 {result.weighted_symbol}</small></h2>
          <div>
            {dates?.start_date && <span>{dates.start_date} ～ {dates.end_date}</span>}
            <span>模拟保证金率 10% · 未计手续费</span>
            <span>C 级信号 {result.audit_counts?.C || 0} 根</span>
            {loading && <Tag color="processing">新一轮回测进行中</Tag>}
          </div>
        </div>
        <dl className="ag-metrics">
          {metrics.map(([label, value, detail, tone]) => <div key={label} className="ag-metric">
            <dt>{label}</dt><dd className={tone}>{value}</dd><small>{detail}</small>
          </div>)}
        </dl>
        <DecisionAudit result={result} openTrade={openTradeAtEnd}/>
        <OpenTradeValuation trade={openTradeAtEnd}/>
        <div className="ag-workspace" ref={workspaceRef}>
          <Tabs activeKey={activeTab} onChange={setActiveTab} items={resultTabs}/>
        </div>
      </section> : <Card className="ag-empty-card">
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={loading ? '正在加载双轨行情并计算信号…' : '选择品种、具体合约和区间，运行后查看审核与交易明细。'}/>
      </Card>}
    </div>
  );
}
