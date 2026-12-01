import React from 'react';
import { Form, Input, Row, Col, Tooltip } from 'antd';
import { contractEstimate } from '../utils/contractEstimate';

const ContractInfo = ({ form, quoteInfo }) => {
  const initialCash = Form.useWatch('initial_cash', form);
  const contractMultiplier = Form.useWatch('contract_multiplier', form);
  const marginRate = Form.useWatch('margin_rate', form);
  const commissionPercent = Form.useWatch('commission_percent', form);
  const commissionPerLot = Form.useWatch('commission_per_lot', form);
  const marketType = Form.useWatch('market_type', form);

  if (!quoteInfo) return null;

  const estimate = contractEstimate({
    price: quoteInfo.price,
    multiplier: contractMultiplier,
    initialCash,
    marginRate,
    marketType, commissionRate: (commissionPercent ?? 0.01) / 100, commissionPerLot: commissionPerLot ?? 0,
  });
  const display = (value, digits = 2) => (value === undefined ? '—' : value.toFixed(digits));
  const dateLabel = quoteInfo.quote_kind === 'daily_close' ? '日线收盘日期' : '行情日期';

  return (
    <div
      style={{
        background: 'var(--bg-surface-2)',
        padding: '12px 14px',
        borderRadius: '12px',
        marginBottom: '18px',
        border: '1px solid var(--border-subtle)',
      }}
    >
      <div style={{ fontSize: '12px', color: 'var(--text-muted)', marginBottom: quoteInfo.price_basis ? '4px' : '10px', fontWeight: 500 }}>
        合约详情参考 {quoteInfo.quote_kind
          ? <span>（{dateLabel} {quoteInfo.date ? <time dateTime={quoteInfo.date}>{quoteInfo.date}</time> : '未提供'}）</span>
          : quoteInfo.date && `(${quoteInfo.date})`}
      </div>
      {quoteInfo.price_basis && (
        <div style={{ fontSize: '11px', color: 'var(--text-faint)', marginBottom: '10px' }}>{quoteInfo.price_basis}</div>
      )}
      <Row gutter={[10, 10]}>
        <Col span={12}>
          <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>一手保证金（参考）</div>
          <Tooltip title="参考价格 × 合约乘数 × 保证金率；股票按全额资金计算。">
            <div className="tabular-nums" style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
              {display(estimate?.collateral)} 元 / 手
            </div>
          </Tooltip>
        </Col>
        <Col span={12}>
          <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>行情价格（参考）</div>
          <Tooltip title="数据源返回的最近行情价，保证金率不改变价格。实际回测按历史信号及开平仓 K 线设置成交。">
            <Input
              size="small"
              value={display(estimate?.price)}
              disabled
              className="tabular-nums"
              style={{ width: '100px', fontWeight: 'bold', cursor: 'not-allowed' }}
            />
          </Tooltip>
        </Col>
        <Col span={12}>
          <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>1 点价值</div>
          <div className="tabular-nums" style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
            {display(estimate?.multiplier, 0)} 元 / 手
          </div>
        </Col>
        <Col span={12}>
          <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>一手合约价值</div>
          <div className="tabular-nums" style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
            {estimate ? `${(estimate.notional / 10000).toFixed(2)} 万` : '—'}
          </div>
        </Col>
        <Col span={24}>
          <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
            {marketType === 'stock'
              ? '理论可买（全额资金）'
              : `理论可开（${estimate ? (estimate.marginRate * 100).toFixed(0) : '—'}% 保证金）`}
          </div>
          <Tooltip title="初始资金 ÷（参考价 × 合约乘数 × 保证金率＋估算开仓手续费），向下取整；股票全额资金。">
            <div className="tabular-nums" style={{ color: 'var(--brand)', fontWeight: 700, fontSize: 15 }}>
              {estimate?.maxHands ?? '—'} 手
            </div>
          </Tooltip>
        </Col>
      </Row>
    </div>
  );
};

export default ContractInfo;
