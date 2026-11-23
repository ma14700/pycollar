import React, { useState } from 'react';
import { Alert, Card, Segmented, Space, Tag } from 'antd';
import { AreaChartOutlined, DashboardOutlined, LineChartOutlined, PieChartOutlined } from '@ant-design/icons';
import MetricsPanel from '../../components/MetricsPanel';
import ChartPanel from '../../components/ChartPanel';
import DataSourceInfo from '../../components/DataSourceInfo';
import RiskRewardDetails from '../../components/RiskRewardDetails';
import { strategyOptions } from '../../utils/backtestStrategies';
import { periodMap } from '../../constants';
import { formatPercent, valueColor } from '../../utils/backtestAnalytics';

const SingleBacktestResult = ({ results }) => {
  const [chartType, setChartType] = useState('line');

  if (!results) return null;

  const strategyCode = results.strategy_info?.name || results.backtest_request?.strategy_name;
  const strategyLabel = strategyOptions.find(item => item.value === strategyCode)?.label || strategyCode;
  const info = results.data_info || {};
  const metrics = results.metrics || {};
  const returnRate = metrics.return_rate;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
      <div
        style={{
          background: 'var(--bg-hero)',
          border: '1px solid var(--border-subtle)',
          borderRadius: 14,
          padding: '16px 20px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 12,
          boxShadow: 'var(--shadow-card)',
        }}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 18, fontWeight: 700, color: 'var(--text-primary)' }}>
              {info.symbol || results.contract_info?.symbol || '回测结果'}
            </span>
            {strategyLabel && <Tag color="blue">{strategyLabel}</Tag>}
            {info.period && <Tag>{periodMap[info.period] || info.period}</Tag>}
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            {info.start && info.end ? `${info.start} ～ ${info.end}` : '回测区间'}
            {info.bars ? ` · ${info.bars} 根 K 线` : ''}
            {info.provider_name ? ` · ${info.provider_name}` : ''}
          </div>
        </div>
        <Space size={12}>
          <div style={{ textAlign: 'right' }}>
            <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>区间账户收益</div>
            <div className="tabular-nums" style={{ fontSize: 22, fontWeight: 700, color: valueColor(returnRate) }}>
              {formatPercent(returnRate)}
            </div>
          </div>
        </Space>
      </div>

      <DataSourceInfo info={results.data_info} />
      {results.contract_info && (
        <Alert
          type="info"
          showIcon
          message={`具体合约回测：${results.contract_info.symbol}`}
          description={`自动时间范围：${results.contract_info.start_date} 至 ${results.contract_info.end_date}；实际结果仅包含该合约已产生的行情。`}
        />
      )}
      {results.optimization_info?.triggered && (
        <Alert
          message="策略已自动优化"
          description={
            <div>
              <p>{results.optimization_info.message}</p>
              <div>
                <Tag color="orange">原始收益: {results.optimization_info.original_return.toFixed(2)}%</Tag>
                <Tag color="green">优化后收益: {results.optimization_info.optimized_return.toFixed(2)}%</Tag>
              </div>
            </div>
          }
          type="success"
          showIcon
        />
      )}

      <Card
        title={<span><DashboardOutlined /> 绩效指标概览</span>}
        variant="borderless"
        className="analysis-card"
      >
        <MetricsPanel metrics={results.metrics} />
      </Card>

      <Card
        title={
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <LineChartOutlined style={{ color: 'var(--brand)' }} />
            <span>
              {chartType === 'line'
                ? '账户权益与动态回撤'
                : chartType === 'kline'
                  ? 'K线图 & 交易信号'
                  : '盈亏分布分析'}
            </span>
          </div>
        }
        variant="borderless"
        className="analysis-card"
        extra={
          <Segmented
            value={chartType}
            onChange={setChartType}
            options={[
              { label: '权益/回撤', value: 'line', icon: <AreaChartOutlined /> },
              { label: 'K线信号', value: 'kline', icon: <LineChartOutlined /> },
              { label: '盈亏分布', value: 'pie', icon: <PieChartOutlined /> },
            ]}
          />
        }
      >
        <ChartPanel
          chartType={chartType}
          results={results}
          onChartClick={(params) => console.log('Chart clicked:', params)}
        />
      </Card>
      <RiskRewardDetails results={results} />
    </div>
  );
};

export default SingleBacktestResult;
