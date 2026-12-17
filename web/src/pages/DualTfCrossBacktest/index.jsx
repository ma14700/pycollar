import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  DatePicker,
  Empty,
  Form,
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
  BranchesOutlined,
  LeftOutlined,
  PlayCircleOutlined,
  RightOutlined,
  ZoomOutOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import axios from '../../utils/api.js';
import { backtestErrorMessage } from '../../utils/backtestTask.js';
import { useTheme } from '../../context/ThemeContext';
import { getChartPalette } from '../../utils/chartTheme';
import { buildCrossKlineOption } from './klineOptions.js';
import ThemedChart from '../../components/ThemedChart';
import './DualTfCrossBacktest.css';

const { RangePicker } = DatePicker;
const REQUIRED_NUMBER = [{ required: true, message: '请输入数值' }];

const QUICK_PRESETS = [
  { label: '焦煤', symbol: 'JM0', sl: 10 },
  { label: '燃油', symbol: 'FU0', sl: 35 },
  { label: '甲醇', symbol: 'MA0', sl: 25 },
  { label: '纯碱', symbol: 'SA0', sl: 15 },
  { label: '烧碱', symbol: 'SH0', sl: 15 },
  { label: '沪银', symbol: 'AG0', sl: 80 },
  { label: '棕榈油', symbol: 'P0', sl: 50 },
  { label: '玻璃', symbol: 'FG0', sl: 15 },
];

const FINANCIAL_PRODUCTS = new Set(['IF0', 'IH0', 'IC0', 'IM0', 'T0', 'TF0', 'TS0', 'TL0']);

const PROVIDERS = [
  { value: 'tdx', label: '通达信直连（推荐）' },
  { value: 'tqsdk', label: '天勤 TqSdk' },
  { value: 'gm', label: '掘金量化' },
];

const EXIT_MODES = [
  { value: 'swing_60m', label: '标签 B · 共振趋势（移交60m）' },
  { value: 'intraday', label: '标签 A · 纯日内脉冲（0%隔夜）' },
];

const REASON_META = {
  SL: { text: '硬止损', color: 'green' },
  BE: { text: '保本出场', color: 'default' },
  BE_GAP: { text: '跳空穿过保本价', color: 'green' },
  H60_FLIP: { text: '60m 反叉清仓', color: 'blue' },
  EOD_FLAT: { text: '尾盘日内清平', color: 'cyan' },
  OPEN: { text: '期末未平仓', color: 'blue' },
};

function fmtNum(val, digits = 1) {
  return Number.isFinite(val) ? val.toLocaleString('zh-CN', { maximumFractionDigits: digits }) : '—';
}

function signed(val, unit = '', digits = 1) {
  if (!Number.isFinite(val)) return '—';
  return `${val > 0 ? '+' : ''}${fmtNum(val, digits)}${unit}`;
}

function profitFactor({ pf, wins, losses }) {
  return wins > 0 && losses === 0 ? '∞' : fmtNum(pf, 2);
}

function tone(val) {
  return val > 0 ? 'dtf-pos' : val < 0 ? 'dtf-neg' : undefined;
}

function reasonTag(reason) {
  if (reason?.startsWith('TP_')) return { text: `止盈 ${reason.slice(3)}`, color: 'gold' };
  return REASON_META[reason] || { text: reason || '—', color: 'default' };
}

export default function DualTfCrossBacktestPage() {
  const { isDark } = useTheme();
  const palette = useMemo(() => getChartPalette(isDark), [isDark]);
  const [form] = Form.useForm();
  const autoSize = Form.useWatch('auto_size', form);
  const exitMode = Form.useWatch('exit_mode', form) || 'swing_60m';

  const [futuresList, setFuturesList] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [activeTab, setActiveTab] = useState('overview');
  const [selectedTradeId, setSelectedTradeId] = useState(null);
  const [tradeFocus, setTradeFocus] = useState('entry');
  const [showCrossMarkers, setShowCrossMarkers] = useState(true);
  const activeReq = useRef(null);
  const workspaceRef = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    axios
      .get('/api/symbols?market_type=futures', { signal: controller.signal })
      .then(({ data }) => {
        if (controller.signal.aborted) return;
        setFuturesList((data?.futures || []).filter(item => !FINANCIAL_PRODUCTS.has(item.code)));
      })
      .catch(() => {});
    return () => {
      controller.abort();
      activeReq.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (result) workspaceRef.current?.scrollIntoView({ block: 'start' });
  }, [result]);

  const runBacktest = async (values) => {
    if (activeReq.current) return;
    const range = values.date_range || [dayjs().startOf('year'), dayjs()];
    const [start_date, end_date] = range.map(d => d.format('YYYY-MM-DD'));
    const controller = new AbortController();
    activeReq.current = controller;
    setLoading(true);
    setError('');
    try {
      const payload = {
        symbol: values.symbol,
        start_date,
        end_date,
        data_provider: values.data_provider,
        fast_ma: values.fast_ma,
        slow_ma: values.slow_ma,
        trend_ma: values.trend_ma,
        exit_mode: values.exit_mode,
        initial_cash: values.initial_cash,
        lots: values.lots,
        auto_size: Boolean(values.auto_size),
        risk_pct: values.risk_pct,
        stop_loss_pts: values.stop_loss_pts,
        be_r: values.be_r,
        rr_target: values.rr_target,
        require_60m_macd: Boolean(values.require_60m_macd),
        require_15m_macd: Boolean(values.require_15m_macd),
        include_pullback: Boolean(values.include_pullback),
        max_dist_ma20_mult: values.max_dist_ma20_mult,
        cooldown_bars: values.cooldown_bars,
        max_entries_per_day: values.max_entries_per_day,
        daily_loss_limit_pct: values.daily_loss_limit_pct,
        avoid_tail_minutes: Boolean(values.avoid_tail_minutes),
      };
      const { data } = await axios.post('/api/strategy/dual-tf-cross-backtest', payload, {
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setResult(data);
      setSelectedTradeId(data.open_trade?.id ?? data.trades.at(-1)?.id ?? null);
      setTradeFocus('entry');
      setActiveTab('kline');
      message.success(
        `${data.name}(${data.symbol}) 回测完成：60m 交叉 ${data.cross_counts.h60_total} 次，15m 交叉 ${data.cross_counts.m15_total} 次`
      );
    } catch (err) {
      if (controller.signal.aborted) return;
      const detail = err.response?.data?.detail;
      setError(
        typeof detail === 'string' || Array.isArray(detail)
          ? backtestErrorMessage(err)
          : '60m+15m 交叉回测失败，请检查行情源或参数后重试。'
      );
    } finally {
      if (activeReq.current === controller) activeReq.current = null;
      if (!controller.signal.aborted) setLoading(false);
    }
  };

  const applyPreset = (preset) => {
    form.setFieldsValue({ symbol: preset.symbol, stop_loss_pts: preset.sl });
  };

  const chartTrades = useMemo(() => {
    if (!result) return [];
    return result.open_trade ? [...result.trades, result.open_trade] : result.trades;
  }, [result]);
  const selectedTrade = chartTrades.find(trade => trade.id === selectedTradeId);

  const stepTrade = (delta) => {
    const count = chartTrades.length;
    if (!count) return;
    const index = chartTrades.findIndex(trade => trade.id === selectedTradeId);
    const next = index < 0 ? (delta < 0 ? count - 1 : 0) : (index + delta + count) % count;
    openTradeOnChart(chartTrades[next].id);
  };

  const openTradeOnChart = (id) => {
    setSelectedTradeId(id);
    setTradeFocus('entry');
    setActiveTab('kline');
    workspaceRef.current?.scrollIntoView({ block: 'start' });
  };

  const monthlyChartOption = useMemo(() => {
    const rows = result?.monthly_crosses || [];
    if (!rows.length) return null;
    return {
      animation: false,
      legend: { top: 4 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      grid: { left: 42, right: 18, top: 36, bottom: 28 },
      xAxis: { type: 'category', data: rows.map(r => r.month), axisLabel: { fontSize: 11 } },
      yAxis: { type: 'value', minInterval: 1 },
      series: [
        { name: '60m 金叉', type: 'bar', stack: 'h60', barMaxWidth: 16, data: rows.map(r => r.h60_gold), itemStyle: { color: '#ef4444' } },
        { name: '60m 死叉', type: 'bar', stack: 'h60', barMaxWidth: 16, data: rows.map(r => r.h60_dead), itemStyle: { color: '#10b981' } },
        { name: '15m 金叉', type: 'bar', stack: 'm15', barMaxWidth: 16, data: rows.map(r => r.m15_gold), itemStyle: { color: '#f59e0b', opacity: 0.78 } },
        { name: '15m 死叉', type: 'bar', stack: 'm15', barMaxWidth: 16, data: rows.map(r => r.m15_dead), itemStyle: { color: '#38bdf8', opacity: 0.78 } },
      ],
    };
  }, [result]);

  const equityOption = useMemo(() => {
    const eq = result?.equity_curve || [];
    if (!eq.length) return null;
    return {
      animation: false,
      legend: { top: 4 },
      tooltip: { trigger: 'axis' },
      grid: { left: 64, right: 54, top: 36, bottom: 28 },
      xAxis: { type: 'category', data: ['起点', ...eq.map(x => `#${x.id} ${x.date.slice(5, 10)}`)], axisLabel: { fontSize: 10 } },
      yAxis: [
        { type: 'value', name: '累计盈亏(元)', axisLabel: { fontSize: 10 } },
        { type: 'value', name: '单笔 R', axisLabel: { formatter: '{value}R', fontSize: 10 }, splitLine: { show: false } },
      ],
      series: [
        {
          name: '单笔 R',
          type: 'bar',
          yAxisIndex: 1,
          barMaxWidth: 22,
          data: [null, ...eq.map(x => ({
            value: x.r,
            itemStyle: { color: x.r > 0 ? palette.up : x.r < 0 ? palette.down : '#94a3b8', opacity: 0.45 },
          }))],
        },
        {
          name: '累计盈亏(元)',
          type: 'line',
          step: 'end',
          data: [0, ...eq.map(x => x.cum_rmb)],
          lineStyle: { width: 2.5, color: '#f59e0b' },
          itemStyle: { color: '#f59e0b' },
        },
      ],
    };
  }, [result, palette]);

  const klineCharts = useMemo(() => {
    if (!result) return [];
    return [60, 15].map(minutes => ({
      minutes,
      option: buildCrossKlineOption(result[`kline_${minutes}m`], result.params, {
        minutes, selectedTrade, focus: tradeFocus, trades: chartTrades, palette,
        crossEvents: minutes === 60 && showCrossMarkers ? result.cross_events : [],
      }),
    }));
  }, [result, chartTrades, selectedTrade, tradeFocus, showCrossMarkers, palette]);

  const benchmarkColumns = [
    {
      title: '对比模式',
      dataIndex: 'label',
      width: 170,
      render: (text, row) => (
        <Space size={6}>
          <strong>{text}</strong>
          {row.key === result?.params?.exit_mode && <Tag color="blue">当前选中</Tag>}
        </Space>
      ),
    },
    { title: '平仓笔数', dataIndex: 'trades', width: 88, align: 'right' },
    {
      title: '胜率 / 非亏率',
      key: 'wr',
      width: 130,
      render: (_, r) => `${fmtNum(r.win_rate_pct)}% / ${fmtNum(r.non_loss_pct)}%`,
    },
    {
      title: '盈亏比 PF',
      dataIndex: 'pf',
      width: 95,
      align: 'right',
      render: (_, row) => profitFactor(row),
    },
    {
      title: '净点数',
      dataIndex: 'net_pts',
      width: 100,
      align: 'right',
      render: v => <span className={tone(v)}>{signed(v, ' 点')}</span>,
    },
    {
      title: '已平仓盈亏 (元)',
      dataIndex: 'net_rmb',
      width: 115,
      align: 'right',
      render: v => <strong className={tone(v)}>{signed(v, ' 元', 2)}</strong>,
    },
    {
      title: '本金收益率',
      dataIndex: 'roi_pct',
      width: 105,
      align: 'right',
      render: v => <span className={tone(v)}>{signed(v, '%')}</span>,
    },
    {
      title: '已平仓最大回撤',
      key: 'dd',
      width: 140,
      align: 'right',
      render: (_, r) => `${fmtNum(r.max_dd_rmb, 2)} 元 (${fmtNum(r.max_dd_pct)}%)`,
    },
  ];

  const monthlyColumns = [
    { title: '月份', dataIndex: 'month', width: 95 },
    { title: '60m 金叉', dataIndex: 'h60_gold', width: 90, align: 'right', render: v => <span className="dtf-pos">{v}</span> },
    { title: '60m 死叉', dataIndex: 'h60_dead', width: 90, align: 'right', render: v => <span className="dtf-neg">{v}</span> },
    { title: '15m 金叉', dataIndex: 'm15_gold', width: 90, align: 'right' },
    { title: '15m 死叉', dataIndex: 'm15_dead', width: 90, align: 'right' },
    { title: '顺 60m 金叉', dataIndex: 'm15_aligned_gold', width: 105, align: 'right' },
    { title: '顺 60m 死叉', dataIndex: 'm15_aligned_dead', width: 105, align: 'right' },
  ];

  const tradeColumns = [
    {
      title: '交易',
      dataIndex: 'id',
      width: 72,
      render: id => (
        <Button type="link" size="small" onClick={e => { e.stopPropagation(); openTradeOnChart(id); }}>
          #{id}
        </Button>
      ),
    },
    { title: '进场时间', dataIndex: 'entry_time', width: 145 },
    {
      title: '方向 / 起爆类型',
      key: 'dir',
      width: 155,
      render: (_, r) => (
        <Space size={4}>
          <Tag color={r.direction === 'LONG' ? 'red' : 'green'}>{r.direction === 'LONG' ? '做多' : '做空'}</Tag>
          <Tag>{r.trigger}</Tag>
        </Space>
      ),
    },
    { title: '进场 / 止损', key: 'px', width: 135, render: (_, r) => `${r.entry_price} / ${r.stop_price}` },
    { title: '出场时间与价格', key: 'exit', width: 185, render: (_, r) => `${r.exit_time} · ${r.exit_price}` },
    { title: '手数', dataIndex: 'lots', width: 65, align: 'right' },
    {
      title: '出场原因',
      dataIndex: 'reason',
      width: 115,
      render: r => {
        const meta = reasonTag(r);
        return <Tag color={meta.color}>{meta.text}</Tag>;
      },
    },
    {
      title: '盈亏',
      key: 'pnl',
      width: 165,
      align: 'right',
      render: (_, r) => (
        <div>
          <strong className={tone(r.pnl_rmb)}>{signed(r.pnl_rmb, ' 元', 2)}</strong>{' '}
          <small>({signed(r.r, 'R', 2)} · {signed(r.pts, '点')})</small>
        </div>
      ),
    },
  ];

  const crossEventColumns = [
    { title: '#', dataIndex: 'id', width: 55 },
    { title: '60m 交叉时间', dataIndex: 'time', width: 150 },
    {
      title: '类型',
      dataIndex: 'type',
      width: 86,
      render: t => <Tag color={t === 'GOLDEN' ? 'red' : 'green'}>{t === 'GOLDEN' ? '金叉' : '死叉'}</Tag>,
    },
    { title: '交叉收盘价', dataIndex: 'price', width: 100, align: 'right' },
    { title: '快 / 慢均线', key: 'ma', width: 145, align: 'right', render: (_, r) => `${fmtNum(r.ma_fast)} / ${fmtNum(r.ma_slow)}` },
    { title: `MA${result?.params.trend_ma ?? 144}`, dataIndex: 'ma_trend', width: 95, align: 'right', render: v => fmtNum(v) },
    { title: '60m HIST', dataIndex: 'hist', width: 95, align: 'right', render: v => <span className={tone(v)}>{signed(v, '', 2)}</span> },
    { title: '至下次反叉波段', dataIndex: 'swing_pts', width: 125, align: 'right', render: v => v == null
      ? '未反叉'
      : <span className={tone(v)}>{signed(v, ' 点')}</span> },
  ];

  const summary = result?.summary;
  const cc = result?.cross_counts;
  const metrics = result ? [
    ['60m 金叉 / 死叉', `${cc.h60_total} 次`, `金叉 ${cc.h60_golden_cross} · 死叉 ${cc.h60_death_cross}`],
    ['15m 金叉 / 死叉', `${cc.m15_total} 次`, `顺60m ${cc.m15_aligned_60m_total} 次 · 顺畅 ${cc.m15_smooth_60m_total} 次`],
    ['闭环平仓笔数', `${summary.trades} 笔`, `胜率 ${fmtNum(summary.win_rate_pct)}% · 非亏率 ${fmtNum(summary.non_loss_pct)}%`],
    ['已平仓盈亏 / 收益率', signed(summary.net_rmb, ' 元', 2), `本金 ${signed(summary.roi_pct, '%')} · 平仓权益 ${fmtNum(summary.final_equity, 2)} 元`, tone(summary.net_rmb)],
    ['盈亏比 PF / 累计 R', profitFactor(summary), `累计 ${signed(summary.net_r, 'R', 2)} · ${signed(summary.net_pts, ' 点')}`, tone(summary.net_r)],
    ['已平仓最大回撤', `${fmtNum(summary.max_dd_rmb, 2)} 元`, `占本金 ${fmtNum(summary.max_dd_pct)}% · 乘数 ${result.multiplier} 元/点/手`, summary.max_dd_rmb > 0 ? 'dtf-neg' : undefined],
  ] : [];

  const tabs = result ? [
    {
      key: 'overview',
      label: '策略对比与月度交叉',
      children: (
        <div className="dtf-pane-stack">
          <div>
            <h3>四种口径横向回测对比</h3>
            <p className="dtf-section-note">
              同一区间加权指数（{result.symbol}）下对比：无过滤纯 15m 反手 vs 纯 60m 反手 vs 60m+15m 闭环（标签 A 日内 / 标签 B 共振趋势）。
            </p>
            <Table size="small" rowKey="key" columns={benchmarkColumns} dataSource={result.benchmarks} pagination={false} scroll={{ x: 860 }} />
          </div>
          <div>
            <h3>月度 60m / 15m 金叉与死叉分布</h3>
            <div className="dtf-chart-box">
              {monthlyChartOption ? (
                <ThemedChart option={monthlyChartOption} height={280} chartKey={`mc-${result.symbol}-${result.params.start_date}-${result.params.end_date}`} />
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无月度统计" />
              )}
            </div>
          </div>
          <Table size="small" rowKey="month" columns={monthlyColumns} dataSource={result.monthly_crosses} pagination={false} scroll={{ x: 640 }} />
        </div>
      ),
    },
    {
      key: 'kline',
      label: '60m / 15m K 线与成交点位',
      children: (
        <div className="dtf-pane-stack">
          <div className="dtf-chart-toolbar">
            <div>
              <h3>{result.name} ({result.symbol}) 成交点位</h3>
              <span className="dtf-section-note">
                两张图联动定位所选成交 · K 线以收盘时间标记
              </span>
            </div>
            <Space size={8} wrap>
              <Segmented
                size="small"
                value={showCrossMarkers ? 'show' : 'hide'}
                onChange={v => setShowCrossMarkers(v === 'show')}
                options={[{ label: '显示60m金死叉', value: 'show' }, { label: '仅看交易信号', value: 'hide' }]}
              />
              {chartTrades.length > 0 && (
                <>
                  <Button size="small" icon={<LeftOutlined />} onClick={() => stepTrade(-1)}>上一笔</Button>
                  <Button size="small" icon={<RightOutlined />} onClick={() => stepTrade(1)}>下一笔</Button>
                  <Button size="small" icon={<ZoomOutOutlined />} disabled={!selectedTrade} onClick={() => setSelectedTradeId(null)}>全部成交</Button>
                </>
              )}
            </Space>
          </div>
          {selectedTrade && (
              <aside className="dtf-inspector">
                <div className="dtf-chart-toolbar">
                  <Space size={8} wrap>
                    <h3>交易 #{selectedTrade.id}</h3>
                    <Tag color={selectedTrade.direction === 'LONG' ? 'red' : 'green'}>
                      {selectedTrade.direction === 'LONG' ? '做多' : '做空'} · {selectedTrade.trigger}
                    </Tag>
                    <strong className={tone(selectedTrade.pnl_rmb)}>{signed(selectedTrade.pnl_rmb, ' 元', 2)}</strong>
                    <span className="dtf-section-note">{signed(selectedTrade.r, 'R', 2)} · {reasonTag(selectedTrade.reason).text}</span>
                  </Space>
                  <Segmented
                    size="small"
                    aria-label="双图定位"
                    value={tradeFocus}
                    onChange={setTradeFocus}
                    options={[
                      { label: '定位进场', value: 'entry' },
                      { label: '定位出场', value: 'exit', disabled: !selectedTrade.exit_time },
                    ]}
                  />
                </div>
                <dl>
                  <div><dt>进场时间</dt><dd>{selectedTrade.entry_time}</dd></div>
                  <div><dt>出场时间</dt><dd>{selectedTrade.exit_time ?? '未平仓'}</dd></div>
                  <div><dt>进场价</dt><dd>{selectedTrade.entry_price}</dd></div>
                  <div><dt>出场价</dt><dd>{selectedTrade.exit_price ?? '—'}</dd></div>
                  <div><dt>初始止损</dt><dd>{selectedTrade.stop_price}</dd></div>
                  <div><dt>单笔风险 / 手数</dt><dd>{selectedTrade.risk_pts} 点 · {selectedTrade.lots} 手</dd></div>
                </dl>
              </aside>
          )}
          <div className="dtf-kline-grid">
            {klineCharts.map(({ minutes, option }) => (
              <section className="dtf-chart-box" key={minutes} aria-label={`${minutes} 分钟 K 线`}>
                <h4 className="dtf-kline-title">{minutes} 分钟 K 线</h4>
                {minutes === 60 && selectedTrade && selectedTrade[`${tradeFocus}_h60_idx`] == null && (
                  <div className="dtf-kline-note">该成交所在的 60 分钟 K 线尚未收盘，成交标记见 15 分钟图。</div>
                )}
                {option ? (
                  <ThemedChart
                    option={option}
                    height="clamp(350px, 48vh, 480px)"
                    chartKey={`k-${minutes}-${result.symbol}-${selectedTradeId ?? 'all'}-${tradeFocus}`}
                  />
                ) : (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`暂无 ${minutes} 分钟 K 线`} />
                )}
              </section>
            ))}
          </div>
        </div>
      ),
    },
    {
      key: 'equity',
      label: '资金权益曲线',
      children: (
        <div className="dtf-pane-stack">
          <h3>{summary.label} · 逐笔累计盈亏与单笔 R</h3>
          <div className="dtf-chart-box">
            {equityOption ? (
              <ThemedChart option={equityOption} height={360} chartKey={`eq-${result.symbol}-${summary.key}-${summary.trades}`} />
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前配置下区间内暂无完整平仓交易" />
            )}
          </div>
        </div>
      ),
    },
    {
      key: 'details',
      label: `交易明细（${result.trades.length}）与 60m 交叉（${result.cross_events.length}）`,
      children: (
        <div className="dtf-dual-tables">
          <div>
            <h3>闭环策略交易明细（点选行可在双图定位）</h3>
            <Table
              size="small"
              rowKey="id"
              columns={tradeColumns}
              dataSource={result.trades}
              pagination={{ pageSize: 10, hideOnSinglePage: true }}
              scroll={{ x: 920 }}
              onRow={record => ({ onClick: () => openTradeOnChart(record.id), style: { cursor: 'pointer' } })}
            />
          </div>
          <div>
            <h3>60m 真实交易小时全部金叉 / 死叉清单</h3>
            <Table
              size="small"
              rowKey="id"
              columns={crossEventColumns}
              dataSource={result.cross_events}
              pagination={{ pageSize: 12, hideOnSinglePage: true }}
              scroll={{ x: 760 }}
            />
          </div>
        </div>
      ),
    },
  ] : [];

  return (
    <div className="dtf-page">
      <header className="dtf-header">
        <div className="dtf-header-icon" aria-hidden="true">
          <BranchesOutlined />
        </div>
        <div>
          <h1>60m + 15m 交叉统计与闭环回测</h1>
          <p>加权指数（ROOT99）零未来函数 · 15m 合成真实交易小时 60m 定势 · 15m 同源起爆点窄损验证</p>
        </div>
      </header>

      <Card className="dtf-config-card">
        <Form
          form={form}
          layout="vertical"
          disabled={loading}
          onFinish={runBacktest}
          initialValues={{
            symbol: 'JM0',
            data_provider: 'tdx',
            date_range: [dayjs().startOf('year'), dayjs()],
            exit_mode: 'swing_60m',
            initial_cash: 50000,
            lots: 1,
            auto_size: false,
            risk_pct: 1.2,
            fast_ma: 20,
            slow_ma: 55,
            trend_ma: 144,
            stop_loss_pts: 10,
            be_r: 1.0,
            rr_target: 2.5,
            max_dist_ma20_mult: 1.5,
            cooldown_bars: 2,
            max_entries_per_day: 2,
            daily_loss_limit_pct: 3.0,
            require_60m_macd: true,
            require_15m_macd: true,
            include_pullback: false,
            avoid_tail_minutes: true,
          }}
        >
          <div className="dtf-config-head">
            <h2>回测参数配置</h2>
            <Button type="primary" htmlType="submit" icon={<PlayCircleOutlined />} loading={loading}>
              运行加权回测
            </Button>
          </div>

          <div className="dtf-grid-main">
            <Form.Item name="symbol" label="加权品种" rules={[{ required: true, message: '请选择品种' }]}>
              <Select
                showSearch
                optionFilterProp="label"
                options={
                  futuresList.length
                    ? futuresList.map(item => ({ value: item.code, label: `${item.name} (${item.code})` }))
                    : QUICK_PRESETS.map(p => ({ value: p.symbol, label: `${p.label} (${p.symbol})` }))
                }
              />
            </Form.Item>
            <Form.Item name="data_provider" label="行情源">
              <Select options={PROVIDERS} />
            </Form.Item>
            <Form.Item className="dtf-date-field" name="date_range" label="回测区间" rules={[{ required: true }]}>
              <RangePicker allowClear={false} />
            </Form.Item>
            <Form.Item name="exit_mode" label="持仓标签模式">
              <Select options={EXIT_MODES} />
            </Form.Item>
            <Form.Item name="initial_cash" label="账户本金 (元)" rules={[{ required: true }]}>
              <InputNumber min={1000} step={10000} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="stop_loss_pts" label="15m 硬止损 (点数)" rules={[{ required: true }]}>
              <InputNumber min={0.5} max={2000} step={1} style={{ width: '100%' }} />
            </Form.Item>
            {autoSize ? (
              <Form.Item name="risk_pct" label="单笔风险比例 (%)" rules={REQUIRED_NUMBER} tooltip="按本金 × 风控% ÷ (止损点数 × 合约乘数) 自动倒推手数，最多 1000 手">
                <InputNumber min={0.2} max={10} step={0.1} style={{ width: '100%' }} />
              </Form.Item>
            ) : (
              <Form.Item name="lots" label="固定手数" rules={REQUIRED_NUMBER}>
                <InputNumber min={1} max={1000} precision={0} style={{ width: '100%' }} />
              </Form.Item>
            )}
          </div>

          <details className="dtf-advanced" open>
            <summary>均线周期、止盈与频次风控细项（可随时微调）</summary>
            <div className="dtf-grid-params">
              <Form.Item name="fast_ma" label="快均线周期" rules={REQUIRED_NUMBER}>
                <InputNumber min={3} max={100} precision={0} style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="slow_ma" label="慢均线周期" dependencies={['fast_ma']} rules={[
                ...REQUIRED_NUMBER,
                ({ getFieldValue }) => ({
                  validator: (_, value) => value == null || value > getFieldValue('fast_ma')
                    ? Promise.resolve()
                    : Promise.reject(new Error('慢均线周期须大于快均线周期')),
                }),
              ]}>
                <InputNumber min={10} max={240} precision={0} style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="trend_ma" label="趋势参考线周期" rules={REQUIRED_NUMBER}>
                <InputNumber min={30} max={300} precision={0} style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="be_r" label="推保本触发 (R)" rules={REQUIRED_NUMBER}>
                <InputNumber min={0} max={5} step={0.1} style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="rr_target" label="标签A止盈目标 (R)" rules={REQUIRED_NUMBER} tooltip={exitMode === 'swing_60m' ? '仅在标签 A 日内模式及对比表中生效' : undefined}>
                <InputNumber min={1} max={10} step={0.5} style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="max_dist_ma20_mult" label="距快线的上限 (×15m波幅)" rules={REQUIRED_NUMBER}>
                <InputNumber min={0.3} max={5} step={0.1} style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="cooldown_bars" label="开仓冷却 (15m根数)" rules={REQUIRED_NUMBER}>
                <InputNumber min={0} max={20} precision={0} style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="max_entries_per_day" label="单交易日开仓上限 (笔)" rules={REQUIRED_NUMBER}>
                <InputNumber min={1} max={20} precision={0} style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="daily_loss_limit_pct" label="当日平仓亏损熔断 (%)" rules={REQUIRED_NUMBER}>
                <InputNumber min={0} max={50} step={0.5} style={{ width: '100%' }} />
              </Form.Item>
            </div>
            <div className="dtf-switch-row">
              <Form.Item name="auto_size" label="以钱倒推手数" valuePropName="checked" layout="horizontal">
                <Switch size="small" />
              </Form.Item>
              <Form.Item name="require_60m_macd" label="60m MACD 顺畅校验" valuePropName="checked" layout="horizontal">
                <Switch size="small" />
              </Form.Item>
              <Form.Item name="require_15m_macd" label="15m MACD 同向配合" valuePropName="checked" layout="horizontal">
                <Switch size="small" />
              </Form.Item>
              <Form.Item name="include_pullback" label="纳入 15m 回踩快线或趋势线" valuePropName="checked" layout="horizontal">
                <Switch size="small" />
              </Form.Item>
              <Form.Item name="avoid_tail_minutes" label="尾盘30m禁开日内单" valuePropName="checked" layout="horizontal">
                <Switch size="small" />
              </Form.Item>
            </div>
          </details>

          <div className="dtf-preset-row">
            <span>常用主战/备选品种</span>
            {QUICK_PRESETS.map(p => (
              <Button key={p.symbol} htmlType="button" size="small" disabled={loading} onClick={() => applyPreset(p)}>
                {p.label}
              </Button>
            ))}
          </div>

          {error && <Alert className="dtf-run-alert" type="error" showIcon message={error} />}
        </Form>
      </Card>

      {result ? (
        <section className="dtf-results" aria-label="60m+15m 交叉回测结果" aria-busy={loading}>
          <div className="dtf-results-head">
            <h2>
              回测报告 <b>{result.name} · {result.symbol}</b>
            </h2>
            <div className="dtf-results-meta">
              <span>{result.data_info.first_bar} ～ {result.data_info.last_bar}</span>
              <span>{result.data_info.trading_days} 个交易日 · {result.data_info.h60_bars} 根 60m · {result.data_info.m15_bars} 根 15m</span>
              <span>区间价格 {result.data_info.start_price} → {result.data_info.end_price}</span>
              <span>盈亏按价格变动计算，未计手续费</span>
              {summary.open_lots > 0 && (
                <span>期末未平 {summary.open_lots} 手 · 浮动 {signed(summary.open_unrealized_rmb, ' 元', 2)}</span>
              )}
              <Tag color="blue">{summary.label}</Tag>
            </div>
          </div>

          <dl className="dtf-metrics">
            {metrics.map(([label, val, sub, cls]) => (
              <div key={label} className="dtf-metric">
                <dt>{label}</dt>
                <dd className={cls}>{val}</dd>
                <small>{sub}</small>
              </div>
            ))}
          </dl>

          <div className="dtf-workspace" ref={workspaceRef}>
            <Tabs activeKey={activeTab} onChange={setActiveTab} items={tabs} />
          </div>
        </section>
      ) : (
        <Card className="dtf-empty-card">
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={loading ? '正在拉取加权 15m 行情、合成真实 60m 并统计金死叉…' : '选择加权品种与参数，点击「运行加权回测」查看 60m/15m 交叉统计与闭环收益对比。'}
          />
        </Card>
      )}
    </div>
  );
}
