import React, { useMemo, useState } from 'react';
import { Segmented, Space, Tag } from 'antd';
import { useTheme } from '../context/ThemeContext';
import { getChartPalette } from '../utils/chartTheme';
import { getProfitDistributionOption } from '../utils/profitDistribution';
import { buildMovingAverageSeries } from '../utils/chartMovingAverages';
import { buildKlineIndicatorPanels } from '../utils/klineIndicators';
import ThemedChart from './ThemedChart';

const ChartPanel = ({ chartType, results, onChartClick, visibleBars, height }) => {
  const { isDark } = useTheme();
  const palette = getChartPalette(isDark);
  const [rangePreset, setRangePreset] = useState('default');

  const data = results || {};
  const equityCurve = Array.isArray(data.equity_curve) ? data.equity_curve : [];
  const klineObj = data.kline_data || {};
  const dates = Array.isArray(klineObj.dates) ? klineObj.dates : [];
  const klineData = Array.isArray(klineObj.values) ? klineObj.values : [];
  const signals = Array.isArray(data.signals) ? data.signals : Array.isArray(data.trades) ? data.trades : [];

  const equityStats = useMemo(() => {
    if (!equityCurve.length) return null;
    const initialCash = Number(data.metrics?.initial_cash) || Number(equityCurve[0]?.value) || 0;
    let peak = initialCash;
    const values = [];
    const drawdowns = [];
    const datesList = [];
    for (const item of equityCurve) {
      const val = Number(item?.value ?? 0);
      if (val > peak) peak = val;
      const dd = peak > 0 ? -((peak - val) / peak) * 100 : 0;
      datesList.push(item?.date || '');
      values.push(Number(val.toFixed(2)));
      drawdowns.push(Number(dd.toFixed(2)));
    }
    return { initialCash, values, drawdowns, datesList };
  }, [equityCurve, data.metrics?.initial_cash]);

  const option = useMemo(() => {
    if (!results) return {};

    if (chartType === 'pie') {
      return getProfitDistributionOption(results.metrics);
    }

    if (chartType === 'line') {
      if (!equityStats) {
        return {
          title: { text: '暂无权益数据', left: 'center', top: 'center' },
        };
      }
      const { initialCash, values, drawdowns, datesList } = equityStats;
      return {
        animation: false,
        tooltip: {
          trigger: 'axis',
          axisPointer: { type: 'cross' },
          formatter: (params) => {
            if (!params || !params.length) return '';
            const time = params[0].axisValue;
            const eq = params.find(p => p.seriesName === '账户权益')?.value;
            const dd = params.find(p => p.seriesName === '动态回撤')?.value;
            const retPct = initialCash > 0 && typeof eq === 'number' ? ((eq / initialCash - 1) * 100).toFixed(2) : null;
            return [
              `<strong>${time}</strong>`,
              typeof eq === 'number' ? `账户权益：<b>${eq.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b>` : '',
              retPct !== null ? `累计收益：<b>${Number(retPct) > 0 ? '+' : ''}${retPct}%</b>` : '',
              typeof dd === 'number' ? `动态回撤：<b>${dd.toFixed(2)}%</b>` : '',
            ].filter(Boolean).join('<br/>');
          },
        },
        axisPointer: { link: [{ xAxisIndex: 'all' }] },
        grid: [
          { left: 68, right: 24, top: 36, height: '53%' },
          { left: 68, right: 24, top: '70%', height: '16%' },
        ],
        xAxis: [
          { type: 'category', data: datesList, boundaryGap: false, axisLabel: { show: false }, axisTick: { show: false } },
          { type: 'category', gridIndex: 1, data: datesList, boundaryGap: false, axisLabel: { hideOverlap: true } },
        ],
        yAxis: [
          {
            type: 'value',
            scale: true,
            name: '权益（元）',
            axisLabel: {
              formatter: (val) => (Math.abs(val) >= 10000 ? `${(val / 10000).toFixed(1)}万` : val),
            },
          },
          {
            type: 'value',
            gridIndex: 1,
            max: 0,
            name: '回撤%',
            axisLabel: { formatter: '{value}%' },
          },
        ],
        dataZoom: [
          { type: 'inside', xAxisIndex: [0, 1] },
          { type: 'slider', xAxisIndex: [0, 1], height: 18, bottom: 8 },
        ],
        series: [
          {
            name: '账户权益',
            type: 'line',
            xAxisIndex: 0,
            yAxisIndex: 0,
            data: values,
            smooth: 0.15,
            showSymbol: false,
            lineStyle: { width: 2.2, color: palette.brand },
            itemStyle: { color: palette.brand },
            areaStyle: {
              color: {
                type: 'linear',
                x: 0, y: 0, x2: 0, y2: 1,
                colorStops: [
                  { offset: 0, color: palette.brandAreaStart },
                  { offset: 1, color: palette.brandAreaEnd },
                ],
              },
            },
            markLine: initialCash > 0 ? {
              symbol: 'none',
              silent: true,
              lineStyle: { color: palette.text, type: 'dashed', width: 1, opacity: 0.5 },
              label: { formatter: `初始 ${initialCash.toLocaleString('zh-CN')}`, position: 'insideEndTop', color: palette.text, fontSize: 10 },
              data: [{ yAxis: initialCash }],
            } : undefined,
          },
          {
            name: '动态回撤',
            type: 'line',
            xAxisIndex: 1,
            yAxisIndex: 1,
            data: drawdowns,
            showSymbol: false,
            lineStyle: { width: 1.5, color: palette.down },
            itemStyle: { color: palette.down },
            areaStyle: { color: isDark ? 'rgba(45, 212, 159, 0.16)' : 'rgba(18, 156, 114, 0.14)' },
          },
        ],
      };
    }

    // Kline mode
    if (!dates.length || !klineData.length) {
      return {
        title: { text: '暂无 K 线数据', left: 'center', top: 'center' },
      };
    }

    let zoomStart = visibleBars ? Math.max(0, (1 - visibleBars / dates.length) * 100) : 50;
    if (rangePreset === '100') zoomStart = Math.max(0, (1 - 100 / dates.length) * 100);
    else if (rangePreset === '250') zoomStart = Math.max(0, (1 - 250 / dates.length) * 100);
    else if (rangePreset === 'all') zoomStart = 0;

    const dkxData = klineObj.dkx || {};
    const seriesList = [];
    const movingAverages = buildMovingAverageSeries(klineObj);
    const validDatesSet = new Set(dates);

    seriesList.push({
      name: 'K线',
      type: 'candlestick',
      data: klineData,
      itemStyle: {
        color: palette.up,
        color0: palette.down,
        borderColor: palette.up,
        borderColor0: palette.down,
      },
      markPoint: {
        data: signals
          .filter(sig => validDatesSet.has(sig.bar_date || sig.date))
          .map(sig => {
            const name = sig.action || (sig.type === 'buy' ? '买入' : '卖出');
            let valueStr;
            if (sig.custom_label) {
              valueStr = sig.custom_label;
            } else {
              let displaySize = Math.abs(sig.size || 0);
              if (name.includes('反手') && sig.position !== undefined) {
                displaySize = Math.abs(sig.position);
              }
              valueStr = `${name}\n${displaySize}手`;
            }
            return {
              name,
              coord: [sig.bar_date || sig.date, sig.price],
              value: valueStr,
              itemStyle: {
                color: sig.itemStyle?.color || (sig.type === 'buy' ? palette.up : palette.down),
              },
              label: { show: true, fontSize: 10, lineHeight: 12 },
            };
          }),
      },
    });

    seriesList.push(...movingAverages);

    if (dkxData.dkx) {
      seriesList.push({
        name: 'DKX',
        type: 'line',
        data: dkxData.dkx,
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 2, color: '#9d6ef5' },
      });
    }
    if (dkxData.madkx) {
      seriesList.push({
        name: 'MADKX',
        type: 'line',
        data: dkxData.madkx,
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 2, color: '#f59e0b', type: 'dashed' },
      });
    }

    const panels = buildKlineIndicatorPanels(klineObj, equityCurve, data.strategy_info?.params);
    seriesList.push(...panels.series);

    return {
      animation: false,
      legend: {
        type: 'scroll',
        top: 6,
        data: seriesList.map(series => series.name),
        selected: {
          MA20: true,
          MA55: true,
          MA144: true,
          DKX: true,
          MADKX: true,
        },
      },
      grid: panels.grid,
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        formatter: (params) => {
          if (!params || !params.length) return '';
          const date = params[0].axisValue;
          let result = `<strong>${date}</strong><br/>`;
          params.forEach(param => {
            const { seriesName, marker, value } = param;
            if (param.seriesType === 'candlestick' && Array.isArray(value)) {
              const offset = value.length >= 5 ? 1 : 0;
              if (value.length >= 4) {
                result += `${marker} ${seriesName}<br/>开盘: ${value[offset]}<br/>收盘: ${value[offset + 1]}<br/>最低: ${value[offset + 2]}<br/>最高: ${value[offset + 3]}<br/>`;
              }
            } else {
              let val = value;
              if (Array.isArray(value) && value.length > 1) val = value[1];
              if (val === undefined || val === null) val = param.data;
              const formatted = typeof val === 'number' ? val.toFixed(2) : val ?? '-';
              result += `${marker} ${seriesName}: ${formatted}<br/>`;
            }
          });
          return result;
        },
      },
      xAxis: panels.xAxis,
      yAxis: panels.yAxis,
      dataZoom: [
        { type: 'inside', xAxisIndex: panels.axisIndices, start: zoomStart, end: 100 },
        { show: true, xAxisIndex: panels.axisIndices, type: 'slider', top: '94%', start: zoomStart, end: 100 },
      ],
      series: seriesList.map(s => ({
        ...s,
        xAxisIndex: s.xAxisIndex || 0,
        yAxisIndex: s.yAxisIndex || 0,
      })),
    };
  }, [results, chartType, equityStats, dates, klineData, klineObj, signals, equityCurve, visibleBars, rangePreset, palette, isDark]);

  if (!results) return null;

  const chartKey = `${chartType}-${equityCurve.length > 0 ? 'hasEq' : 'noEq'}-${rangePreset}`;
  const chartHeight = height || (chartType === 'kline' ? 720 : 540);
  const buySignals = signals.filter(s => s.type === 'buy').length;
  const sellSignals = signals.filter(s => s.type === 'sell').length;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {chartType === 'kline' && dates.length > 0 && (
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
          <Space size={6} wrap>
            <Tag>总 K 线 {dates.length} 根</Tag>
            <Tag color="red">买入/做多 {buySignals}</Tag>
            <Tag color="green">卖出/做空 {sellSignals}</Tag>
          </Space>
          <Segmented
            size="small"
            value={rangePreset}
            onChange={setRangePreset}
            options={[
              { label: '默认视图', value: 'default' },
              { label: '近 100 根', value: '100' },
              { label: '近 250 根', value: '250' },
              { label: '全部区间', value: 'all' },
            ]}
          />
        </div>
      )}
      <ThemedChart
        chartKey={chartKey}
        atr={klineObj.atr ?? { period: data.strategy_info?.params?.atr_period }}
        option={option}
        height={chartHeight}
        onEvents={onChartClick ? { click: onChartClick } : undefined}
      />
    </div>
  );
};

export default ChartPanel;
