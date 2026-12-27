import { usesStageReentry } from '../../utils/backtestStrategies';
import React from 'react';
import { Button, DatePicker, Form, Select } from 'antd';
import ContractMonthLabel from '../../components/ContractMonthLabel';
import { dual90Start, contractWindow, filterContractMonthOptions } from '../../utils/contractBacktest';

export default function BacktestContractFields({ contracts, only159Contracts, disabled, onChange, selectedStrategies = [] }) {
    if (contracts.market !== 'futures') return null;

    const { product, months, catalog } = contracts;
    const extra = !product ? '先选择一个交易品种，再选择具体合约。' : catalog.error
        ? <span style={{ color: '#ff4d4f' }}>{catalog.error} <Button type="link" size="small" onClick={catalog.retry}>重试</Button></span>
        : '具体合约使用天勤或掘金行情；清空后恢复原有品种回测。';
    return <>
        <Form.Item name="contract_month" htmlFor={null} label={<ContractMonthLabel />} extra={extra}>
            <Select mode="multiple" maxTagCount="responsive" allowClear showSearch optionFilterProp="label"
                placeholder="可选择多个合约，如 2605、2701" disabled={!product || disabled}
                loading={catalog.loading} options={filterContractMonthOptions(catalog.options, only159Contracts)}
                notFoundContent={catalog.loading ? '加载合约中…' : catalog.error ? '合约加载失败' : '暂无可用合约'}
                onChange={onChange} />
        </Form.Item>
        {months.map(month => {
            const startDate = contractWindow(month).start_date;
            const dual = selectedStrategies.some(usesStageReentry);
            const staged = dual || selectedStrategies.includes('MA20MA55StageGuardStrategy') &&
                /^JM0?$/i.test(product) && /(?:01|05|09)$/.test(month);
            const stagedStart = dual ? dual90Start(product, month) : startDate.slice(0, 8) + '24';
            const earliest = staged && selectedStrategies.length === 1 ? stagedStart : startDate;
            const contract = `${product?.replace(/0$/, '') ?? ''}${month}`;
            return <Form.Item key={month} name={['contract_end_dates', month]} label={`${contract} 结束日期`}
                extra={staged ? `分阶段保护从 ${stagedStart} 开始，前段仅预热${selectedStrategies.length > 1 ? '，其他策略从 ' + startDate + ' 开始' : ''}` : `开始日期 ${startDate}（固定）`} rules={[{ required: true, message: '请选择结束日期' }]}>
                <DatePicker allowClear={false} format="YYYY-MM-DD" disabled={disabled} style={{ width: '100%' }}
                    onKeyDown={event => { if (event.key === 'Enter') event.preventDefault(); }}
                    disabledDate={date => date.isBefore(earliest, 'day')} />
            </Form.Item>;
        })}
    </>;
}
