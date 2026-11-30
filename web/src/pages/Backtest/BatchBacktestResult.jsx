import React, { useMemo, useState } from 'react';
import { Button, Drawer, Empty, Grid, Input, Select, Tag, Tooltip } from 'antd';
import { BarChartOutlined, CheckCircleOutlined, CloseCircleOutlined, FullscreenOutlined, FullscreenExitOutlined, LineChartOutlined, SearchOutlined } from '@ant-design/icons';
import SingleBacktestResult from './SingleBacktestResult';
import BatchBacktestAnalysis from '../../components/BatchBacktestAnalysis';
import ThemedChart from '../../components/ThemedChart';
import { batchReportRows, equitySparkline } from '../../utils/batchReport';
import { formatNumber, formatPercent, valueColor } from '../../utils/backtestAnalytics';
import { strategyOptions } from '../../utils/backtestStrategies';
import { periodMap } from '../../constants';
import './BatchBacktestResult.css';

const strategyName = value => strategyOptions.find(option => option.value === value)?.label || value;
const tooltip = { renderMode: 'richText', confine: true, textStyle: { fontSize: 11 } };

export default function BatchBacktestResult({ results, symbols = [], isFullScreen, onToggleFullScreen }) {
    const screens = Grid.useBreakpoint();
    const rows = useMemo(() => batchReportRows(results?.items || []), [results?.items]);
    const [analysisOpen, setAnalysisOpen] = useState(false);
    const [detailKey, setDetailKey] = useState(null);
    const [query, setQuery] = useState('');
    const [filter, setFilter] = useState('all');
    const [sort, setSort] = useState('original');
    const [selectedStrategy, setSelectedStrategy] = useState('all');
    if (!results?.isBatch) return null;
    const successes = rows.filter(row => row.success);
    const profits = successes.filter(row => row.profit > 0).length;
    const losses = successes.filter(row => row.profit < 0).length;
    const neutral = successes.length - profits - losses;
    const ranked = successes.filter(row => row.returnPct !== null && row.trades > 0).slice().sort((a, b) => b.returnPct - a.returnPct);
    const best = ranked[0];
    const bestPerHand = successes.filter(row => row.perHandProfit !== null && row.trades > 0).slice().sort((a, b) => b.perHandProfit - a.perHandProfit)[0];
    const detail = rows.find(row => row.key === detailKey);
    const shown = rows.filter(row => (selectedStrategy === 'all' || row.strategy === selectedStrategy)
        && `${row.symbol} ${strategyName(row.strategy)}`.toLowerCase().includes(query.trim().toLowerCase())
        && (filter === 'all' || (filter === 'failed' && !row.success) || (filter === 'profit' && row.success && row.profit > 0) || (filter === 'loss' && row.success && row.profit < 0)));
    if (sort !== 'original') shown.sort((a, b) => sort === 'return' ? (b.returnPct ?? -Infinity) - (a.returnPct ?? -Infinity) : (a.drawdown ?? Infinity) - (b.drawdown ?? Infinity));
    const rankOption = {
        animation: false,
        grid: { left: 86, right: 58, top: 8, bottom: 26 },
        tooltip: { ...tooltip, formatter: p => `${ranked[p.dataIndex].symbol}\n${strategyName(ranked[p.dataIndex].strategy)}\n账户收益 ${formatPercent(p.value)}` },
        xAxis: { type: 'value', axisLabel: { formatter: '{value}%', fontSize: 10 }, splitLine: { lineStyle: { type: 'dashed' } } },
        yAxis: { type: 'category', inverse: true, data: ranked.map(row => `${row.symbol} #${Number(row.key) + 1}`), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { interval: 0, fontSize: 10 } },
        series: [{ type: 'bar', barMaxWidth: 15, label: { show: true, position: 'right', fontSize: 10, formatter: p => formatPercent(p.value) }, data: ranked.map(row => ({ value: row.returnPct, rowKey: row.key, itemStyle: { color: row.returnPct >= 0 ? '#5b8cff' : '#18a999', borderRadius: 4 } })) }],
    };
    const distribution = [
        { name: '盈利', value: profits, itemStyle: { color: '#5b8cff' } },
        { name: '亏损', value: losses, itemStyle: { color: '#18a999' } },
        { name: '持平 / 指标未知', value: neutral, itemStyle: { color: '#94a3b8' } },
        { name: '失败', value: rows.length - successes.length, itemStyle: { color: '#e05d7a' } },
    ].filter(item => item.value > 0);
    const distributionOption = {
        animation: false,
        tooltip: { ...tooltip, trigger: 'item', formatter: '{b}：{c} 条（{d}%）' },
        legend: { bottom: 0, textStyle: { fontSize: 10 } },
        title: { text: String(rows.length), subtext: '回测任务', left: 'center', top: '33%', textStyle: { fontSize: 25 }, subtextStyle: { fontSize: 10 } },
        series: [{ type: 'pie', radius: ['52%', '72%'], center: ['50%', '43%'], label: { show: false }, itemStyle: { borderColor: '#fff', borderWidth: 4, borderRadius: 6 }, data: distribution }],
    };
    const onRankClick = p => { if (p.data?.rowKey !== undefined) setDetailKey(p.data.rowKey); };
    return (
        <section className="batch-report" aria-label="批量回测报告">
            <header className="batch-report-hero">
                <div>
                    <div className="batch-report-eyebrow"><BarChartOutlined /> BATCH BACKTEST</div>
                    <h2>批量回测报告</h2>
                    <p>按合约和策略查看每一次回测，点击卡片查看完整结果。</p>
                </div>
                <div className="batch-report-actions">
                    <Button type="primary" icon={<LineChartOutlined />} onClick={() => setAnalysisOpen(true)}>回测分析</Button>
                    {onToggleFullScreen && <Button icon={isFullScreen ? <FullscreenExitOutlined /> : <FullscreenOutlined />} onClick={onToggleFullScreen}>{isFullScreen ? '退出全屏' : '全屏查看'}</Button>}
                </div>
            </header>
            <div className="batch-report-stats">
                <div className="batch-report-stat"><span>成功任务</span><strong>{successes.length} / {rows.length}</strong><small>{rows.length - successes.length ? `${rows.length - successes.length} 个失败` : '全部执行成功'}</small></div>
                <div className="batch-report-stat"><span>盈利 / 亏损</span><strong>{profits} / {losses}</strong><small>{neutral ? `另有 ${neutral} 个持平或未知` : '按账户净利润统计'}</small></div>
                <div className="batch-report-stat"><span>最佳账户收益</span><strong style={{ color: valueColor(best?.returnPct) }}>{formatPercent(best?.returnPct)}</strong><small>{best ? `${best.symbol} · ${strategyName(best.strategy)}` : '暂无已平仓样本'}</small></div>
                <div className="batch-report-stat"><span>最佳单手净利</span><strong style={{ color: valueColor(bestPerHand?.perHandProfit) }}>{bestPerHand ? formatNumber(bestPerHand.perHandProfit) : '—'}</strong><small>{bestPerHand ? `${bestPerHand.symbol} · ${strategyName(bestPerHand.strategy)} · 收益 ${formatPercent(bestPerHand.perHandReturn)}` : '暂无已平仓样本'}</small></div>
            </div>
            <div className="batch-report-plots">
                <div className="batch-report-plot">
                    <h3>账户收益率排名</h3>
                    <p>仅展示已平仓结果，点击柱状条打开详情</p>
                    {ranked.length ? (
                        <div className="batch-report-ranking-scroll" tabIndex={0} role="region" aria-label="账户收益率排名图表区域">
                            <ThemedChart option={rankOption} height={Math.max(230, ranked.length * 24 + 34)} renderer="svg" onEvents={{ click: onRankClick }} />
                        </div>
                    ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无已平仓样本" />}
                </div>
                <div className="batch-report-plot">
                    <h3>结果分布</h3>
                    <p>区分盈利、亏损与失败任务</p>
                    <ThemedChart option={distributionOption} height={230} renderer="svg" />
                </div>
            </div>
            <div className="batch-report-toolbar">
                <strong>逐项回测卡片（{shown.length} / {rows.length}）</strong>
                <div className="batch-report-tools">
                    <Input allowClear prefix={<SearchOutlined />} placeholder="搜索合约或策略" value={query} onChange={e => setQuery(e.target.value)} style={{ width: 175 }} />
                    <Select aria-label="筛选策略" value={selectedStrategy} onChange={setSelectedStrategy} style={{ width: 175 }} options={[{ value: 'all', label: '全部策略' }, ...[...new Set(rows.map(row => row.strategy))].map(value => ({ value, label: strategyName(value) }))]} />
                    <Select aria-label="筛选结果" value={filter} onChange={setFilter} style={{ width: 115 }} options={[{ value: 'all', label: '全部结果' }, { value: 'profit', label: '仅看盈利' }, { value: 'loss', label: '仅看亏损' }, { value: 'failed', label: '仅看失败' }]} />
                    <Select aria-label="排序方式" value={sort} onChange={setSort} style={{ width: 135 }} options={[{ value: 'original', label: '默认顺序' }, { value: 'return', label: '按收益降序' }, { value: 'drawdown', label: '按回撤升序' }]} />
                </div>
            </div>
            {shown.length ? (
                <div className="batch-report-grid">
                    {shown.map(row => {
                        const meta = symbols.find(item => item.code === row.symbol) || symbols.find(item => item.code === `${row.symbol.match(/^[A-Za-z]+/)?.[0]}0`);
                        const paths = row.success ? equitySparkline(row.data?.equity_curve) : [];
                        const sparkColor = valueColor(row.profit);
                        const basisLabel = row.basis === 'entry_margin' ? '保证金' : row.basis === 'entry_notional' ? '全额本金' : '旧口径';
                        return (
                            <article className="batch-result-card" key={row.key}>
                                <div className="batch-result-card-head">
                                    <div><span className="batch-result-symbol">{row.symbol}</span><span className="batch-result-name">{meta?.name?.match(/\(([^)]+)\)/)?.[1] || meta?.name || ''}</span></div>
                                    <Tag color={row.success ? 'green' : 'red'} icon={row.success ? <CheckCircleOutlined /> : <CloseCircleOutlined />}>{row.success ? '完成' : '失败'}</Tag>
                                    {row.data?.data_info?.coverage_verified === false && <Tag color="warning">行情尾部未确认</Tag>}
                                </div>
                                <div className="batch-result-strategy">{strategyName(row.strategy)}</div>
                                {row.success ? (
                                    <>
                                        <div className="batch-result-main">
                                            <div><span>账户收益</span><strong style={{ color: valueColor(row.returnPct) }}>{formatPercent(row.returnPct)}</strong><small>净利 {formatNumber(row.profit)} 元</small></div>
                                            {paths.length ? (
                                                <svg className="batch-result-spark" viewBox="0 0 240 58" role="img" aria-label={`${row.symbol}权益走势`}>
                                                    <line x1="0" y1="56" x2="240" y2="56" stroke="var(--border-subtle)" />
                                                    {paths.map((path, index) => <path key={index} d={path} fill="none" stroke={sparkColor} strokeWidth="2" />)}
                                                </svg>
                                            ) : <span className="batch-result-spark-empty">无走势点数</span>}
                                        </div>
                                        <div className="batch-result-metrics">
                                            <div><span>最大回撤</span><b>{formatPercent(row.drawdown)}</b></div>
                                            <div><span>胜率</span><b>{formatPercent(row.winRate)}</b></div>
                                            <div><span>已平仓</span><b>{row.trades ?? '—'} 笔</b></div>
                                        </div>
                                        <div className="batch-result-unit">
                                            <span>单手净利<b style={{ color: valueColor(row.perHandProfit) }}>{formatNumber(row.perHandProfit)} 元</b></span>
                                            <Tooltip title={row.basis === 'entry_margin' ? '以开仓保证金为分母，累计已平仓单手收益率' : row.basis === 'entry_notional' ? '以全额开仓本金为分母' : '旧口径，请重新回测确认'}>
                                                <span>单手收益<b style={{ color: valueColor(row.perHandReturn) }}>{formatPercent(row.perHandReturn)}</b>（{basisLabel}）</span>
                                            </Tooltip>
                                        </div>
                                        <div className="batch-result-footer">
                                            <span>{periodMap[row.period] || row.period || '周期未知'} · {row.start ? `${row.start.slice(0, 10)} ~ ${row.end?.slice(0, 10) || ''}` : '默认窗口'}</span>
                                            <Button type="link" size="small" style={{ padding: 0 }} onClick={() => setDetailKey(row.key)}>查看详情</Button>
                                        </div>
                                    </>
                                ) : <div className="batch-result-error">{typeof row.error === 'string' ? row.error : JSON.stringify(row.error)}</div>}
                            </article>
                        );
                    })}
                </div>
            ) : <Empty description="没有符合条件的回测任务" />}
            <div className="batch-report-note">每次回测独立运行并分别使用初始资金，不叠加为组合收益；卡片与排名均展示实际成交后的数据。</div>
            {analysisOpen && <BatchBacktestAnalysis items={results.items} onClose={() => setAnalysisOpen(false)} />}
            <Drawer title={detail ? `${detail.symbol} · ${strategyName(detail.strategy)} · 完整回测结果` : ''} open={Boolean(detail)} onClose={() => setDetailKey(null)} width={screens.lg ? 1120 : '100%'} destroyOnClose>
                {detail?.data && <SingleBacktestResult results={detail.data} />}
            </Drawer>
        </section>
    );
}
