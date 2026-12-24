import React from 'react';
import { Card, Table, Tag, Space, Typography } from 'antd';
import { FIXED_CROSS_STRATEGY } from '../utils/backtestStrategies';

const reasons = { take_profit: '止盈', stop_loss: '止损', opposite_cross: '反向交叉', end_of_backtest: '结束强平' };
const fixedReasons = { take_profit: '止盈', stop_loss: '止损', breakeven: '保本', breakeven_gap: '跳空穿过保本位', opposite_cross: '反向交叉', end_of_backtest: '结束强平' };
const number = value => Number(value).toFixed(2);

export default function RiskRewardDetails({ results }) {
    const isFixedCross = results.strategy_info?.name === FIXED_CROSS_STRATEGY;
    if (!isFixedCross && results.strategy_info?.name !== 'MA20MA55RR3Strategy') return null;
    const exitReasons = isFixedCross ? fixedReasons : reasons;
    const trades = results.risk_reward_trades || [];
    const params = results.strategy_info.params;
    const entryTriggers = { cross: '首单', fast_touch: `MA${params.fast_period ?? 20} 回补`,
        slow_touch: `MA${params.slow_period ?? 55} 回补` };
    const averageR = trades.length ? trades.reduce((sum, row) => sum + row.net_r, 0) / trades.length : null;
    const columns = [
        ...(isFixedCross ? [
            { title: '入场方式', dataIndex: 'entry_trigger', width: 110, render: value => entryTriggers[value] || '首单' },
            { title: '交叉收盘价', dataIndex: 'cross_price', width: 110, render: number },
        ] : []),
        { title: '开仓时间', dataIndex: 'entry_date', width: 170 },
        { title: '方向', dataIndex: 'direction', width: 75, render: value => value > 0 ? '做多' : '做空' },
        { title: '开仓价', dataIndex: 'entry_price', width: 100, render: number },
        { title: '1R（点）', dataIndex: 'risk_points', width: 100, render: number },
        { title: '止损价', dataIndex: 'stop_price', width: 100, render: number },
        { title: '止盈价', dataIndex: 'target_price', width: 100, render: number },
        { title: '平仓时间', dataIndex: 'exit_date', width: 170 },
        { title: '平仓价', dataIndex: 'exit_price', width: 100, render: number },
        { title: '离场原因', dataIndex: 'exit_reason', width: 110, render: value => exitReasons[value] || value },
        { title: '净收益（元）', dataIndex: 'net_profit', width: 120, render: number },
        { title: '净收益 R', dataIndex: 'net_r', width: 110,
            render: value => <Tag color={value >= 0 ? 'green' : 'red'}>{number(value)}R</Tag> },
    ];
    return <Card title="收益风险明细" variant="borderless" style={{ minWidth: 0 }}>
        <Space wrap style={{ marginBottom: 12 }}>
            <Tag color="blue">目标 {params.risk_reward_ratio ?? 3}R</Tag>
            <Tag>平均净收益 {averageR === null ? '—' : `${number(averageR)}R`}</Tag>
            {isFixedCross && Number.isFinite(results.risk_reward_drawdown_points) &&
                <Tag>15 分钟最大回撤 {number(results.risk_reward_drawdown_points)} 点</Tag>}
            {Object.entries(exitReasons).map(([key, label]) => <Tag key={key}>{label} {trades.filter(row => row.exit_reason === key).length} 笔</Tag>)}
        </Space>
        <Typography.Paragraph type="secondary">
            1R = 入场时固定的止损点数 × 手数 × 合约乘数；净收益 R 已扣手续费。
            跳空、提前离场和结束强平会使实际收益偏离目标比例。仅统计已平仓交易。
        </Typography.Paragraph>
        <Table size="small" columns={columns} dataSource={trades} rowKey={(_, index) => index}
            scroll={{ x: isFixedCross ? 1475 : 1255 }} pagination={{ pageSize: 10, showSizeChanger: false }} />
    </Card>;
}
