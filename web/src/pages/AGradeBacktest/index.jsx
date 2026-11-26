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
import { useTheme } from '../../context/ThemeContext';
import { getChartPalette } from '../../utils/chartTheme';
import ThemedChart from '../../components/ThemedChart';
import { dailyCandleOption, hourlyCandleOption } from './candleCharts';
import './AGradeBacktest.css';

const { RangePicker } = DatePicker;

const QUICK_PRESETS = [
  { label: '焦煤 JM2701', product: 'JM0', contract: '2701' },
  { label: '燃油 FU2701', product: 'FU0', contract: '2701' },
  { label: '原油 SC2701', product: 'SC0', contract: '2701' },
  { label: '甲醇 MA701', product: 'MA0', contract: '2701' },
  { label: '棕榈油 P2701', product: 'P0', contract: '2701' },
];

const REASON_META = {
  STOP: { text: '触及止损', color: 'green' },
  BE: { text: '保本出场', color: 'default' },
  'PARTIAL+BE': { text: '减半锁盈+保本', color: 'gold' },
  OPEN: { text: '持仓中', color: 'processing' },
};
const PROVIDERS = [
  { value: 'gm', label: '掘金量化' },
  { value: 'tqsdk', label: '天勤 TqSdk' },
  { value: 'akshare', label: '新浪 / 原有' },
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

function TradeTags({ trade }) {
  return <Space size={4}>
    <Tag color={trade.direction === 'LONG' ? 'red' : 'green'}>{tradeDirection(trade.direction)}</Tag>
    <Tag color={trade.score === 6 ? 'gold' : 'blue'}>{trade.score}/6</Tag>
  </Space>;
}

function TradeInspector({ trade, checks }) {
  if (!trade) return null;
  const details = [
    ['进场', formatValue(trade.entry_price)],
    ['硬止损', formatValue(trade.init_stop)],
    ['保本触发', formatValue(trade.be_price)],
    ['止盈目标', formatValue(trade.target_price)],
    ...(trade.partial_price != null ? [['减半价', formatValue(trade.partial_price)]] : []),
    ['1R 风险', `${formatValue(trade.risk_pts)} 点 · ¥${formatValue(trade.risk_per_lot, 0)}`],
    ['合约 / 加权 MA144', `${formatValue(trade.daily_ma144)} / ${formatValue(trade.weighted_ma144)}`],
    ['前日加权增仓', signedValue(trade.weighted_oi_1d, ' 手', 0)],
  ];
  return <aside className="ag-trade-inspector" aria-label="当前交易详情">
    <div className="ag-inspector-heading">
      <h3>交易 #{trade.id}</h3>
      <TradeTags trade={trade} />
    </div>
    <div className="ag-trade-outcome">
      <strong className={returnTone(trade.r_mult)}>{signedValue(trade.r_mult, 'R')}</strong>
      <span>{tradeReason(trade.reason).text} · 最高 {signedValue(trade.max_r, 'R')}</span>
    </div>
    <dl className="ag-trade-times">
      <div><dt>进场时间</dt><dd>{trade.entry_time}</dd></div>
      <div><dt>{trade.reason === 'OPEN' ? '估值时间' : '出场时间'}</dt><dd>{trade.exit_time?.replace(' (持仓中)', '') || '—'}</dd></div>
      <div><dt>{trade.reason === 'OPEN' ? '估值价格' : '出场价'}</dt><dd>{formatValue(trade.exit_price)}</dd></div>
    </dl>
    <dl className="ag-trade-levels">
      {details.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>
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
  </aside>;
}

function resolveSymbolCode(product, contractMonth) {
  const cleanProd = (product || 'JM0').trim().toUpperCase();
  const cleanMonth = (contractMonth || '').trim();
  if (!cleanMonth) return cleanProd;
  const root = cleanProd.replace(/\d+$/, '');
  return `${root}${cleanMonth}`;
}

export default function AGradeBacktestPage() {
  const { isDark } = useTheme();
  const palette = useMemo(() => getChartPalette(isDark), [isDark]);
  const [form] = Form.useForm();

  const [futuresList, setFuturesList] = useState([]);
  const [loading, setLoading] = useState(false);
  const runInProgress = useRef(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [activeTab, setActiveTab] = useState('chart');
  const workspaceRef = useRef(null);
  const [selectedTradeId, setSelectedTradeId] = useState(null);
  const [gradeMode, setGradeMode] = useState('all'); // 'all' (5-6) | 'pure6' (6/6)
  const [tpMode, setTpMode] = useState('fixed3'); // 'fixed3' | 'ladder'

  useEffect(() => {
    axios
      .get('/api/symbols?market_type=futures')
      .then(({ data }) => {
        setFuturesList(data?.futures || []);
      })
      .catch(() => {});
  }, []);

  const runBacktest = async (overrideValues = null) => {
    if (runInProgress.current) return;
    const values = overrideValues || form.getFieldsValue();
    const symbol = resolveSymbolCode(values.product, values.contract_month);
    const range = values.date_range || [dayjs('2026-08-23'), dayjs()];
    const start_date = range[0]?.format('YYYY-MM-DD') || '2026-08-23';
    const end_date = range[1]?.format('YYYY-MM-DD') || dayjs().format('YYYY-MM-DD');

    const activeGrade = values._gradeMode ?? gradeMode;
    const activeTp = values._tpMode ?? tpMode;

    runInProgress.current = true;
    setLoading(true);
    setError('');
    try {
      const payload = {
        symbol,
        start_date,
        end_date,
        data_provider: values.data_provider || 'gm',
        min_score: activeGrade === 'pure6' ? 6 : 5,
        require_oi_inflow: activeGrade === 'pure6' ? true : Boolean(values.require_oi_inflow),
        stop_multiplier: Number(values.stop_multiplier ?? 1.2),
        wick_buffer: Number(values.wick_buffer ?? 4.0),
        be_r: Number(values.be_r ?? 1.0),
        tp_r: Number(values.tp_r ?? 3.0),
        partial_tp_r: activeTp === 'ladder' ? 2.0 : null,
        synthesize_60: Boolean(values.synthesize_60),
        require_risk_checks: values.require_risk_checks !== false,
        round_trip_cost: Number(values.round_trip_cost ?? 0),
      };
      const { data } = await axios.post('/api/a-grade/backtest', payload);
      setResult(data);
      setSelectedTradeId(data?.trades?.length ? data.trades[0].id : null);
      message.success(`回测完成：${data.symbol} 共识别 ${data.summary?.total_trades ?? 0} 笔 A 级单`);
    } catch (err) {
      const detail = err.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : 'A 级单回测失败，请检查回测配置后重试。');
    } finally {
      runInProgress.current = false;
      setLoading(false);
    }
  };

  const applyPreset = (preset) => {
    form.setFieldsValue({
      product: preset.product,
      contract_month: preset.contract,
    });
    runBacktest({ ...form.getFieldsValue(), product: preset.product, contract_month: preset.contract });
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

  const dailyOption = useMemo(() => dailyCandleOption(result?.daily_kline, result?.kline, selectedTrade, palette),
    [result, selectedTrade, palette]);
  const hourlyOption = useMemo(() => hourlyCandleOption(result?.kline, result?.trades || [], selectedTrade, palette),
    [result, selectedTrade, palette]);

  const equityOption = useMemo(() => {
    const eq = result?.equity_curve || [];
    if (!eq.length) {
      return { title: { text: '暂无交易曲线', left: 'center', top: 'center' } };
    }
    return {
      animation: false,
      legend: { top: 4, data: ['全部 A 级', '6/6 满分', '单笔 R'] },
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
              color: x.r_mult > 0.2 ? palette.up : x.r_mult < -0.2 ? palette.down : '#94a3b8',
              opacity: x.score === 6 ? 0.55 : 0.25,
            },
          })),
        },
        {
          name: '全部 A 级',
          type: 'line',
          data: eq.map((x) => x.cum_r),
          lineStyle: { width: 2, color: '#38bdf8', type: 'dashed' },
          itemStyle: { color: '#38bdf8' },
        },
        {
          name: '6/6 满分',
          type: 'line',
          data: eq.map((x) => x.cum_r_6of6),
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
      title: '收益',
      key: 'pnl',
      width: 146,
      render: (_, trade) => <div className="ag-row-return">
        <strong className={returnTone(trade.r_mult)}>{signedValue(trade.r_mult, 'R')}</strong>
        <small>{signedValue(trade.pnl_pts, ' 点')} · {signedValue(trade.pnl_per_lot, ' 元', 0)}</small>
      </div>,
    },
  ];

  const summary = result?.summary;
  const metrics = summary ? [
    ['交易笔数', formatValue(summary.total_trades, 0), `${summary.count_6of6} 笔满分 · ${summary.count_5of6} 笔 5 分`],
    ['累计净收益', signedValue(summary.net_r, 'R'), `平均 1R 为 ${formatValue(summary.avg_1r_pts)} 点`, returnTone(summary.net_r)],
    ['满分单累计收益', signedValue(summary.net_r_6of6, 'R'), '6/6 含加权增仓', 'ag-full-score'],
    ['单手估算盈亏', signedValue(summary.net_pnl_per_lot, ' 元', 0), signedValue(summary.net_pts, ' 点'), returnTone(summary.net_pnl_per_lot)],
    ['胜率', formatValue(summary.win_rate_pct, 1) + '%', `${summary.wins} 盈 · ${summary.breakevens} 平 · ${summary.losses} 亏`],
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
            <span>{result.symbol} · 加权校验 {result.weighted_symbol}</span>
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
                  <h4 id="ag-daily-chart-title">日线</h4>
                  <p>策略使用已收盘日线判断方向</p>
                </div>
                {dailyOption && <span>{result.daily_kline.dates.length} 根</span>}
              </div>
              {dailyOption ? <ThemedChart option={dailyOption} height="clamp(280px, 38vh, 380px)" chartKey={`day-${replayChartKey}`}/> :
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该区间暂无可展示的日线"/>}
            </section>
            <section className="ag-chart-plot ag-candle-panel" aria-labelledby="ag-hourly-chart-title">
              <div className="ag-candle-heading">
                <div>
                  <h4 id="ag-hourly-chart-title">60 分钟 K 线</h4>
                  <p>查看进出场与止损止盈</p>
                </div>
                {hourlyOption && <span>{result.kline.dates.length} 根</span>}
              </div>
              {hourlyOption ? <ThemedChart option={hourlyOption} height="clamp(380px, 51vh, 500px)" chartKey={`hour-${replayChartKey}`}/> :
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该区间暂无可展示的 60 分钟线"/>}
            </section>
          </div>
          <TradeInspector trade={selectedTrade} checks={result.check_labels || {}}/>
        </div>
      </>,
    },
    {
      key: 'returns',
      label: '收益对比',
      children: <div className="ag-result-pane">
        <h3>累计 R 收益</h3>
        {hasTrades ? <div className="ag-chart-plot" role="img" aria-label="累计 R 收益对比">
          <ThemedChart option={equityOption} height={360} chartKey={`eq-${result.symbol}-${result.trades.length}`}/>
        </div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该区间暂无交易收益"/>}
      </div>,
    },
    {
      key: 'trades',
      label: `交易明细${hasTrades ? `（${result.trades.length}）` : ''}`,
      children: <div className="ag-result-pane ag-trade-table">
        <p>点选一笔交易，在 K 线图中查看进出场、止损止盈和六项评分。</p>
        <Table size="small" rowKey="id" columns={columns} dataSource={result.trades || []}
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
          <h1>A 级单子 K 线回测台</h1>
          <p>日线 MA144 / DKX 判断方向，60 分钟定位进出场，合约与加权双轨交叉验证。</p>
        </div>
      </header>

      <Card className="ag-config-card">
        <Form form={form} layout="vertical" disabled={loading} onFinish={runBacktest}
          initialValues={{
            product: 'JM0',
            contract_month: '2701',
            data_provider: 'gm',
            date_range: [dayjs('2026-08-23'), dayjs()],
            stop_multiplier: 1.2,
            wick_buffer: 4,
            be_r: 1.0,
            tp_r: 3.0,
            synthesize_60: false,
            require_risk_checks: true,
            round_trip_cost: 0,
          }}>
          <div className="ag-config-heading">
            <h2>回测设置</h2>
            <Button type="primary" htmlType="submit" icon={<PlayCircleOutlined />} loading={loading}>
              运行回测
            </Button>
          </div>
          <div className="ag-config-grid">
            <Form.Item name="product" label="交易品种">
              <Select showSearch optionFilterProp="label" options={futuresList.length ?
                futuresList.map((item) => ({ value: item.code, label: item.name })) :
                QUICK_PRESETS.map((preset) => ({ value: preset.product, label: preset.label.split(' ')[0] }))}/>
            </Form.Item>
            <Form.Item name="contract_month" label="合约月份" tooltip="留空使用主力连续，例如 JM0。">
              <Input placeholder="主力连续" allowClear/>
            </Form.Item>
            <Form.Item name="data_provider" label="行情源"><Select options={PROVIDERS}/></Form.Item>
            <Form.Item className="ag-date-field" name="date_range" label="回测区间"><RangePicker allowClear={false}/></Form.Item>
          </div>
          <div className="ag-preset-row">
            <span>快速回测</span>
            {QUICK_PRESETS.map((preset) => <Button key={preset.label} size="small" disabled={loading} onClick={() => applyPreset(preset)}>
              {preset.label}
            </Button>)}
          </div>
          <div className="ag-strategy-grid">
            <Form.Item label="筛选门槛">
              <Segmented value={gradeMode} disabled={loading} onChange={(value) => {
                setGradeMode(value);
                if (result) runBacktest({ ...form.getFieldsValue(), _gradeMode: value });
              }}
                options={[{ label: '全部 A 级（5–6 分）', value: 'all' }, { label: '仅满分（含增仓）', value: 'pure6' }]}/>
            </Form.Item>
            <Form.Item label="止盈模式">
              <Segmented value={tpMode} disabled={loading} onChange={(value) => {
                setTpMode(value);
                if (result) runBacktest({ ...form.getFieldsValue(), _tpMode: value });
              }}
                options={[{ label: '固定止盈', value: 'fixed3' }, { label: '2R 减半，再到目标', value: 'ladder' }]}/>
            </Form.Item>
          </div>
          <details className="ag-advanced">
            <summary>风险与数据设置 <DownOutlined /></summary>
            <div className="ag-advanced-grid">
              <Form.Item name="stop_multiplier" label="止损地板（倍）"><InputNumber min={0.6} max={2.5} step={0.1}/></Form.Item>
              <Form.Item name="be_r" label="保本触发（R）"><InputNumber min={0.5} max={2.5} step={0.1}/></Form.Item>
              <Form.Item name="tp_r" label="止盈目标（R）"><InputNumber min={1.5} max={6.0} step={0.5}/></Form.Item>
              <Form.Item name="synthesize_60" label="合成 60 分钟线" valuePropName="checked"><Switch size="small"/></Form.Item>
              <Form.Item name="require_risk_checks" label="严格风控" valuePropName="checked"
                tooltip="要求止损与止盈空间合规，并过滤异常跳空和大振幅 K 线。"><Switch size="small"/></Form.Item>
              <Form.Item name="round_trip_cost" label="往返成本（元/手）"
                tooltip="填写每手开平合计的手续费与常规滑点估算。"><InputNumber min={0} precision={2} step={1}/></Form.Item>
            </div>
          </details>
          {error && <Alert className="ag-run-alert" type="error" showIcon message={error}/>}
        </Form>
      </Card>

      {result ? <section className="ag-results" aria-label="回测结果">
        <div className="ag-results-heading">
          <h2>回测结果 <b>{result.symbol}</b></h2>
          <div>
            {dates?.start_date && <span>{dates.start_date} ～ {dates.end_date}</span>}
            <span>{dates?.min_score === 6 ? '仅满分' : '全部 A 级'}</span>
            <span>{dates?.partial_tp_r ? '分段止盈' : '固定止盈'}</span>
            {dates?.require_risk_checks && <span>严格风控</span>}
            {dates?.round_trip_cost > 0 && <span>往返成本 {formatValue(dates.round_trip_cost)} 元/手</span>}
            {loading && <Tag color="processing">新一轮回测进行中</Tag>}
          </div>
        </div>
        <dl className="ag-metrics">
          {metrics.map(([label, value, detail, tone]) => <div key={label} className="ag-metric">
            <dt>{label}</dt><dd className={tone}>{value}</dd><small>{detail}</small>
          </div>)}
        </dl>
        <div className="ag-workspace" ref={workspaceRef}>
          <Tabs activeKey={activeTab} onChange={setActiveTab} items={resultTabs}/>
        </div>
      </section> : <Card className="ag-empty-card">
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={loading ? '正在加载行情并计算信号…' : '选择品种和区间，运行后查看 K 线、收益和交易明细。'}/>
      </Card>}
    </div>
  );
}
