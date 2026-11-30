import React from 'react';
import { Alert, Col, Progress, Row, Tooltip } from 'antd';
import {
  AccountBookOutlined,
  CodeOutlined,
  FallOutlined,
  FileTextOutlined,
  PercentageOutlined,
  RiseOutlined,
  SafetyCertificateOutlined,
  ThunderboltOutlined,
  TransactionOutlined,
  WalletOutlined,
} from '@ant-design/icons';
import { accountReturn } from '../utils/contractEstimate';

const toNumber = (val) => {
  if (val === undefined || val === null || val === '') return null;
  const num = typeof val === 'string' ? parseFloat(val.replace('%', '')) : Number(val);
  return Number.isFinite(num) ? num : null;
};

const fmt = (val, digits = 2) => {
  const num = toNumber(val);
  return num === null ? '—' : new Intl.NumberFormat('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(num);
};

const fmtPct = (val) => {
  const num = toNumber(val);
  return num === null ? '—' : `${num > 0 ? '+' : ''}${num.toFixed(2)}%`;
};

const formatCostRate = value => `${(value * 100).toLocaleString('zh-CN', { maximumFractionDigits: 12 })}%`;

const pnlColor = (val) => {
  const num = toNumber(val);
  if (num === null || num === 0) return 'var(--text-primary)';
  return num > 0 ? 'var(--up)' : 'var(--down)';
};

const MetricsPanel = ({ metrics }) => {
  if (!metrics) return null;

  const verified = metrics.calculation_version >= 2;
  const marginReturn = metrics.one_hand_return_basis === 'entry_margin';
  const stockReturn = metrics.one_hand_return_basis === 'entry_notional';

  const accountRet = accountReturn(metrics);
  const winRate = toNumber(metrics.win_rate);
  const capUsage = toNumber(metrics.max_capital_usage);
  const drawdown = toNumber(metrics.max_drawdown);
  const sharpe = toNumber(metrics.sharpe_ratio);
  const commissionRate = formatCostRate(toNumber(metrics.commission_rate) ?? 0.0001);
  const commissionPerLot = toNumber(metrics.commission_per_lot) ?? 0;

  const heroCards = [
    {
      key: 'return',
      label: '账户收益率',
      value: fmtPct(accountRet),
      color: pnlColor(accountRet),
      accent: (toNumber(accountRet) ?? 0) >= 0 ? 'var(--up)' : 'var(--down)',
      sub: `初始资金 ${fmt(metrics.initial_cash, 0)} 元`,
      icon: <PercentageOutlined />,
      tip: '账户净利润 ÷ 初始资金 × 100%；账户权益包含未平仓浮动盈亏',
    },
    {
      key: 'profit',
      label: '账户净利润',
      value: `${(toNumber(metrics.net_profit) ?? 0) > 0 ? '+' : ''}${fmt(metrics.net_profit)}`,
      color: pnlColor(metrics.net_profit),
      accent: (toNumber(metrics.net_profit) ?? 0) >= 0 ? 'var(--up)' : 'var(--down)',
      sub: `最终权益 ${fmt(metrics.final_value)}`,
      icon: <AccountBookOutlined />,
      tip: '回测期末账户权益减去初始资金',
    },
    {
      key: 'drawdown',
      label: '最大回撤',
      value: drawdown === null ? '—' : `${drawdown.toFixed(2)}%`,
      color: drawdown !== null && drawdown > 20 ? 'var(--warn)' : 'var(--text-primary)',
      accent: 'var(--warn)',
      sub: '按 K 线收盘权益采样',
      icon: <FallOutlined />,
      tip: '账户权益相对历史峰值的最大跌幅，包含初始资金基准；按 K 线收盘采样，不是盘中最大回撤',
      progress: drawdown === null ? null : Math.min(100, Math.max(0, drawdown)),
      progressColor: drawdown !== null && drawdown > 25 ? '#e03e4b' : '#d98218',
    },
    {
      key: 'sharpe',
      label: verified ? '夏普比率（年化）' : '夏普比率（旧口径）',
      value: sharpe === null ? '—' : sharpe.toFixed(3),
      color: sharpe === null ? 'var(--text-muted)' : sharpe >= 1 ? 'var(--up)' : sharpe < 0 ? 'var(--down)' : 'var(--text-primary)',
      accent: 'var(--brand)',
      sub: '无风险利率 0 · 日收益聚合',
      icon: <SafetyCertificateOutlined />,
      tip: '按账户日收益计算，日线及分钟线年化因子 252，周线为 52；无风险收益率为 0，收益波动不足时不计算',
    },
  ];

  const secondaryCards = [
    {
      key: 'trades',
      label: verified ? '已平仓笔数' : '总交易次数',
      value: metrics.total_trades ?? '—',
      icon: <CodeOutlined />,
      tip: '完整持仓从开仓到最终平仓计一笔；部分平仓不是独立的一笔',
    },
    {
      key: 'win_rate',
      label: '交易胜率',
      value: winRate === null ? '—' : `${winRate.toFixed(2)}%`,
      icon: <RiseOutlined />,
      color: winRate !== null && winRate >= 50 ? 'var(--up)' : 'var(--text-primary)',
      bar: winRate,
      tip: '净利润大于 0 的已平仓笔数 ÷ 全部已平仓笔数；持平交易进入分母，未平仓不进入',
    },
    {
      key: 'one_hand_profit',
      label: '单手累计净利',
      value: fmt(metrics.one_hand_net_profit),
      icon: <TransactionOutlined />,
      color: pnlColor(metrics.one_hand_net_profit),
      tip: '每笔已平仓交易净利润 ÷ 该笔累计开仓手数，再求和；扣除开平仓手续费。动态手数时不等于账户净利除以最大持仓',
    },
    {
      key: 'one_hand_pct',
      label: marginReturn ? '单手收益（保证金）' : stockReturn ? '单手收益（全额）' : '单手收益（旧口径）',
      value: fmtPct(metrics.one_hand_profit_pct),
      icon: <PercentageOutlined />,
      color: pnlColor(metrics.one_hand_profit_pct),
      tip: marginReturn ? '每笔单手净利润 ÷ 对应单手开仓保证金 × 100%，再累计。开仓保证金 = 实际开仓价 × 合约乘数 × 配置保证金率；净利润扣除开平仓手续费。' : '股票以全额开仓本金为分母；旧记录可能使用名义金额口径，请重新回测。',
    },
    {
      key: 'max_profit_pts',
      label: '最大净盈利点',
      value: fmt(metrics.max_profit_points),
      icon: <RiseOutlined />,
      color: (toNumber(metrics.max_profit_points) ?? 0) > 0 ? 'var(--up)' : 'var(--text-primary)',
      tip: '每笔净利润 ÷（累计开仓手数 × 合约乘数）的最大正值；没有盈利交易时为 0',
    },
    {
      key: 'max_loss_pts',
      label: '最大净亏损点',
      value: fmt(metrics.max_loss_points),
      icon: <FallOutlined />,
      color: (toNumber(metrics.max_loss_points) ?? 0) < 0 ? 'var(--down)' : 'var(--text-primary)',
      tip: '每笔净利润 ÷（累计开仓手数 × 合约乘数）的最小负值；没有亏损交易时为 0',
    },
    {
      key: 'used_size',
      label: '最大实际持仓',
      value: metrics.used_size !== undefined && metrics.used_size !== null ? `${metrics.used_size} 手` : '—',
      icon: <FileTextOutlined />,
      tip: '回测实际持仓手数的最大绝对值；没有成交时为 0',
    },
    {
      key: 'capital_usage',
      label: '最大资金占用',
      value: capUsage === null ? '—' : `${capUsage.toFixed(2)}%`,
      icon: <ThunderboltOutlined />,
      bar: capUsage,
      barColor: '#5b8cff',
      tip: '期货按开仓均价冻结的保证金 ÷ 当时账户权益；股票按持仓市值 ÷ 权益。按 K 线收盘采样',
    },
    {
      key: 'commission',
      label: '累计手续费',
      value: fmt(metrics.total_commission),
      icon: <WalletOutlined />,
      tip: `所有实际成交的开平仓手续费之和，按名义金额的 ${commissionRate} 加 ${commissionPerLot} 元/手计算（单边）`,
    },
  ];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {verified && metrics.calculation_version < 3 && <Alert type="info" showIcon message="此报告早于成交边界及合约乘数修正；建议重新回测后再比较结果。" />}
      {!verified && <Alert type="warning" showIcon message="此结果使用旧计算口径，请重新运行回测以获得修正后的权益、回撤和单手统计。" />}
      {verified && !marginReturn && !stockReturn && <Alert type="warning" showIcon message="此记录的单手收益率按旧名义金额计算，重新回测后将按开仓保证金计算。" />}

      <Row gutter={[12, 12]}>
        {heroCards.map(item => (
          <Col xs={24} sm={12} xl={6} key={item.key}>
            <Tooltip title={item.tip}>
              <div
                style={{
                  background: 'var(--bg-surface-2)',
                  border: '1px solid var(--border-subtle)',
                  borderTop: `3px solid ${item.accent}`,
                  borderRadius: 12,
                  padding: '14px 16px',
                  height: '100%',
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12, color: 'var(--text-muted)', fontWeight: 500 }}>
                  <span>{item.label}</span>
                  <span style={{ color: item.accent, fontSize: 14 }}>{item.icon}</span>
                </div>
                <div className="tabular-nums" style={{ fontSize: 24, fontWeight: 700, color: item.color, marginTop: 8, letterSpacing: '-0.5px', lineHeight: 1.2 }}>
                  {item.value}
                </div>
                {item.progress !== undefined && item.progress !== null ? (
                  <Progress percent={Number(item.progress.toFixed(1))} showInfo={false} size="small" strokeColor={item.progressColor} trailColor="var(--border-subtle)" style={{ marginTop: 8, marginBottom: 0 }} />
                ) : (
                  <div style={{ fontSize: 11, color: 'var(--text-faint)', marginTop: 8 }}>{item.sub}</div>
                )}
              </div>
            </Tooltip>
          </Col>
        ))}
      </Row>

      <Row gutter={[10, 10]}>
        {secondaryCards.map(item => (
          <Col xs={12} sm={8} md={8} lg={8} xl={4} key={item.key} style={{ flex: '1 1 160px' }}>
            <Tooltip title={item.tip}>
              <div
                style={{
                  background: 'var(--bg-surface)',
                  border: '1px solid var(--border-subtle)',
                  borderRadius: 10,
                  padding: '11px 13px',
                  height: '100%',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 11, color: 'var(--text-muted)', marginBottom: 6 }}>
                  <span>{item.icon}</span>
                  <span>{item.label}</span>
                </div>
                <div className="tabular-nums" style={{ fontSize: 15, fontWeight: 700, color: item.color || 'var(--text-primary)' }}>
                  {item.value}
                </div>
                {item.bar !== undefined && item.bar !== null && (
                  <div style={{ marginTop: 6, height: 4, borderRadius: 4, background: 'var(--border-subtle)', overflow: 'hidden' }}>
                    <div style={{ width: `${Math.min(100, Math.max(0, item.bar))}%`, height: '100%', background: item.barColor || 'var(--brand)', borderRadius: 4 }} />
                  </div>
                )}
              </div>
            </Tooltip>
          </Col>
        ))}
      </Row>

      {verified && (
        <div style={{ color: 'var(--text-faint)', fontSize: 11, lineHeight: 1.6 }}>
          手续费率 {commissionRate} / 边，固定费 {commissionPerLot} 元/手 / 边，滑点率 {formatCostRate(toNumber(metrics.slippage_rate) ?? 0)}。期货按开仓均价冻结保证金并按 K 线盯市，未模拟保证金率调整及强平。成交基于 OHLC 近似撮合，旧记录需重新回测。
        </div>
      )}
    </div>
  );
};

export default MetricsPanel;
