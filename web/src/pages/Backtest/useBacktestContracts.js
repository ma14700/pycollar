import { Form } from 'antd';
import dayjs from 'dayjs';
import { useContractCatalog } from '../../hooks/useContractCatalog';
import { contractWindow, normalizeContractMonths } from '../../utils/contractBacktest';

function contractEndDates(months, dates) {
    return Object.fromEntries(months.map(month => [month, dayjs(dates?.[month] ?? contractWindow(month).end_date)]));
}

function contractSource(provider) {
    return { data_provider: provider === 'gm' ? 'gm' : 'tqsdk', data_source: 'main' };
}

export function restoreBacktestContracts(values, marketType, defaultDateRange) {
    const months = marketType === 'futures' ? normalizeContractMonths(values.contract_month) : [];
    if (!months.length) return { contract_month: [] };
    return {
        contract_month: months,
        contract_end_dates: contractEndDates(months, values.contract_end_dates),
        ...(!values.contract_end_dates ? { date_range: defaultDateRange } : {}),
        ...contractSource(values.data_provider),
    };
}

export function useBacktestContracts(form) {
    const selection = Form.useWatch('symbol', form);
    const market = Form.useWatch('market_type', form) || 'futures';
    const provider = Form.useWatch('data_provider', form) || (market === 'stock' ? 'akshare' : 'tqsdk');
    const selectedMonths = Form.useWatch('contract_month', form);
    const months = market === 'futures' ? normalizeContractMonths(selectedMonths) : [];
    const product = market === 'futures' && Array.isArray(selection) && selection.length === 1 ? selection[0] : null;
    const catalog = useContractCatalog(product, provider);

    return {
        market, provider, months, product, catalog,
        clear: () => {
            if (normalizeContractMonths(form.getFieldValue('contract_month')).length) {
                form.setFieldsValue({ contract_month: [], contract_end_dates: {} });
            }
        },
        change: selection => {
            const months = normalizeContractMonths(selection);
            form.setFieldsValue({
                contract_end_dates: contractEndDates(months, form.getFieldValue('contract_end_dates')),
                ...(months.length ? contractSource(form.getFieldValue('data_provider')) : {}),
            });
            return months;
        },
    };
}
