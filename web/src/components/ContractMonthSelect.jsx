import React, { useEffect, useRef } from 'react';
import { Alert, Button, Form, Select } from 'antd';
import { useBacktest } from '../context/BacktestContext';
import { useContractCatalog } from '../hooks/useContractCatalog';
import { filterContractMonthOptions } from '../utils/contractBacktest';
import ContractMonthLabel from './ContractMonthLabel';

// Shared contract catalog and stale-request protection for analysis pages.
export default function ContractMonthSelect({ form, symbolsField = 'symbol', disabled = false }) {
    const { only159Contracts } = useBacktest();
    const market = Form.useWatch('market_type', form) || 'futures';
    const provider = Form.useWatch('data_provider', form);
    const selection = Form.useWatch(symbolsField, form);
    const products = Array.isArray(selection) ? selection : selection ? [selection] : [];
    const product = market === 'futures' && products.length === 1 ? products[0] : null;
    const months = Form.useWatch('contract_month', form) || [];
    const { options, loading, error, retry } = useContractCatalog(product, provider);
    const previous = useRef(product);

    useEffect(() => {
        if (previous.current !== product) form.setFieldValue('contract_month', []);
        previous.current = product;
    }, [product, form]);

    if (market !== 'futures') return null;
    return <>
        <Form.Item name="contract_month" htmlFor={null} label={<ContractMonthLabel />} initialValue={[]}
            extra={!product ? '先选择一个交易品种，再选择具体合约。' : error ? <span style={{ color: '#ff4d4f' }}>{error}<Button type="link" size="small" onClick={retry}>重试</Button></span> : '清空后恢复品种行情；选中后使用天勤或掘金具体合约数据。'}>
            <Select mode="multiple" showSearch optionFilterProp="label" allowClear maxTagCount="responsive"
                disabled={!product || disabled} loading={loading} options={filterContractMonthOptions(options, only159Contracts)} placeholder="选择具体合约"
                notFoundContent={loading ? '加载合约中…' : error ? '合约加载失败' : '暂无可用合约'}
                onChange={value => { if (value.length) form.setFieldsValue({ data_provider: ['gm', 'tdx'].includes(form.getFieldValue('data_provider')) ? form.getFieldValue('data_provider') : 'tqsdk', data_source: 'main' }); }} />
        </Form.Item>
        {months.length > 0 && product && <Alert type="info" showIcon style={{ marginBottom: 16 }}
            message={`已选择 ${months.length} 个具体合约，按合约分别分析`} />}
    </>;
}
