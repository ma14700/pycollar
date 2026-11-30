import { loadArchivePage } from '../../utils/historyRecords';
import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Button, Card, Empty, Select, Skeleton, Tag } from 'antd';
import { FileTextOutlined, ReloadOutlined, ArrowRightOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import axios from '../../utils/api.js';
import { useBacktest } from '../../context/BacktestContext';
import { AnalysisHero } from '../../components/AnalyticsUi';
import TradeLogDashboard from '../../components/TradeLogDashboard';
import { getSymbolLabel } from '../../utils';
import { periodMap, strategyNameMap } from '../../constants';

export default function LogsPage() {
    const { results } = useBacktest();
    const navigate = useNavigate();
    const [selection, setSelection] = useState(results ? 'current' : undefined);
    const [selectedSummary, setSelectedSummary] = useState(null);
    const [records, setRecords] = useState([]);
    const [detail, setDetail] = useState(null);
    const [listLoading, setListLoading] = useState(true);
    const [loading, setLoading] = useState(false);
    const [listError, setListError] = useState('');
    const [detailError, setDetailError] = useState('');
    const [refresh, setRefresh] = useState(0);
    const [search, setSearch] = useState('');
    const [matchCount, setMatchCount] = useState(0);

    useEffect(() => {
        const controller = new AbortController();
        setListLoading(true);
        const timer = setTimeout(() => loadArchivePage(axios.get, {query: search, limit: 30, charts: false}, controller.signal)
            .then(data => {
                if (controller.signal.aborted) return;
                const items = data.items;
                setRecords(items);
                setMatchCount(data.total);
                setSelection(previous => previous ?? (results ? 'current' : items.length ? `history:${items[0].id}` : undefined));
                setListError('');
            })
            .catch(failure => { if (!controller.signal.aborted && !axios.isCancel(failure)) setListError('历史回测记录读取失败，请检查后端连接后刷新。'); })
            .finally(() => { if (!controller.signal.aborted) setListLoading(false); }), search ? 200 : 0);
        return () => { clearTimeout(timer); controller.abort(); };
    }, [refresh, search, Boolean(results)]);

    useEffect(() => {
        if (!selection || selection === 'current') { setDetail(null); setLoading(false); setDetailError(''); return; }
        const controller = new AbortController();
        setLoading(true); setDetail(null); setDetailError('');
        axios.get(`/api/backtest/${selection.split(':')[1]}`, { signal: controller.signal })
            .then(({ data }) => { if (!controller.signal.aborted) setDetail(data); })
            .catch(failure => { if (!controller.signal.aborted && !axios.isCancel(failure)) setDetailError('这条回测的日志读取失败，请刷新或选择其他记录。'); })
            .finally(() => { if (!controller.signal.aborted) setLoading(false); });
        return () => controller.abort();
    }, [selection, refresh]);

    const activeResults = useMemo(() => selection === 'current' ? results : detail?.detail_data ? {
        ...detail.detail_data, data_info: { ...detail.detail_data.data_info, symbol: detail.detail_data.data_info?.symbol || detail.symbol },
        backtest_request: { strategy_name:detail.strategy_name, ...detail.detail_data.backtest_request },
    } : null, [selection, results, detail]);
    const currentSymbols = results?.isBatch ? [...new Set((results.items || []).map(item => item.data?.data_info?.symbol || item.data?.backtest_request?.symbol || item.symbol).filter(Boolean))]
        : [results?.data_info?.symbol || results?.backtest_request?.symbol].filter(Boolean);
    const currentLabel = currentSymbols.map(getSymbolLabel).join(' / ');
    const selectedRecord = [detail, selectedSummary].find(record => record && selection === `history:${record.id}`);
    const shownRecords = selectedRecord && !records.some(record => record.id === selectedRecord.id)
        ? [selectedRecord, ...records] : records;
    const options = [
        ...(results ? [{ value: 'current', label: results.isBatch ? `当前批量回测 · ${currentLabel} · ${results.items?.length || 0} 项结果` : `当前回测${currentLabel ? ` · ${currentLabel}` : ''}` }] : []),
        ...shownRecords.map(record => ({ value: `history:${record.id}`, label: `#${record.id} · ${getSymbolLabel(record.symbol)} · ${strategyNameMap[record.strategy_name] || record.strategy_name} · ${periodMap[record.period] || record.period}` })),
    ];
    const error = detailError || listError;

    return <div className="analysis-page">
        <AnalysisHero icon={<FileTextOutlined />} eyebrow="策略研究 / 交易复盘" title="交易日志"
            description="从信号到成交，再到结算，回看每一个交易决策。"
            extra={<><Select aria-label="选择日志来源" showSearch filterOption={false} searchValue={search}
                onSearch={value => setSearch(value.slice(0, 100))} placeholder="搜索合约代码、策略或回测编号"
                value={selection} options={options} onBlur={() => setSearch('')} onOpenChange={open => { if (!open) setSearch(''); }}
                labelRender={({value, label}) => label ?? (String(value).startsWith('history:') ? `回测 #${value.slice(8)}` : '当前回测')}
                onChange={value => { setSelectedSummary(shownRecords.find(record => value === `history:${record.id}`)); setSelection(value); setSearch(''); }}
                popupRender={menu => <>{menu}{matchCount > 30 && <div className="analysis-note" style={{padding: 8}}>显示前 30 条，请输入更具体的关键词</div>}</>}
                loading={listLoading} style={{ width: 440, maxWidth: '100%' }} /><Button icon={<ReloadOutlined />} loading={listLoading || loading} onClick={() => setRefresh(value => value + 1)}>刷新</Button></>} />
        {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 20 }} />}
        {activeResults && <div className="analysis-toolbar">
            <div><Tag color={selection === 'current' ? 'blue' : 'purple'}>{selection === 'current' ? '当前回测' : `历史记录 #${detail.id}`}</Tag>
                {detail && <><Tag>{getSymbolLabel(detail.symbol)}</Tag><span className="analysis-muted">{strategyNameMap[detail.strategy_name] || detail.strategy_name} · {periodMap[detail.period] || detail.period}</span></>}
            </div><span className="analysis-muted">统计随合约、策略、事件与日期筛选同步更新</span>
        </div>}
        {loading || (!activeResults && listLoading) ? <Card className="analysis-card"><Skeleton active paragraph={{ rows: 8 }} /></Card>
            : activeResults ? <TradeLogDashboard key={selection} results={activeResults} filename={`logs-${detail?.id || 'current'}.csv`} />
                : !error && <Card variant="borderless" className="analysis-card"><Empty description="暂无可查看的回测日志"><Button type="primary" icon={<ArrowRightOutlined />} onClick={() => navigate('/backtest')}>开始一次回测</Button></Empty></Card>}
    </div>;
}
