import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Button, Card, Empty, Select, Space, Spin, Tag, Typography } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import api from '../utils/api';
import ThemedChart from '../components/ThemedChart';
import { useTheme } from '../context/ThemeContext';
import { getChartPalette } from '../utils/chartTheme';

const currentYear = new Date().getFullYear();
const presets = [{ code: 'JM0', name: 'JM (焦煤)' }, { code: 'FU0', name: 'FU (燃油)' }];

function chartOption(bars, focus, palette) {
  const markers = (name, color, up) => ({
    type: 'scatter', name, z: 6, symbol: 'triangle', symbolRotate: up ? 0 : 180,
    symbolSize: focus === null ? 11 : 15, symbolOffset: [0, up ? 12 : -12],
    itemStyle: { color, opacity: 1 },
    label: { show: focus !== null, position: up ? 'bottom' : 'top', color, formatter: name },
    data: bars.flatMap((bar, i) => bar.cross === name ? [[i, bar.ohlc[up ? 2 : 3]]] : []),
  });
  const start = focus === null ? 0 : Math.max(0, Math.min(focus - 48, bars.length - 96));
  const zoom = focus === null ? { start: 0, end: 100 } :
    { startValue: start, endValue: Math.min(start + 95, bars.length - 1) };
  return {
    animation: false,
    grid: { left: 12, right: 70, top: 42, bottom: 66 },
    legend: { top: 2, selectedMode: false },
    tooltip: {
      trigger: 'axis', confine: true, axisPointer: { type: 'cross' },
      formatter(items) {
        const b = bars[items[0]?.axisValueIndex ?? items[0]?.dataIndex];
        if (!b) return '';
        const [o,c,l,h] = b.ohlc;
        return [b.time + '  ' + (b.cross || ''), '开 ' + o + '　收 ' + c, '高 ' + h + '　低 ' + l,
          'MA20　' + (b.fast?.toFixed(2) ?? '—'), 'MA55　' + (b.slow?.toFixed(2) ?? '—'),
          'ATR(14)　' + (items.find(s => s.seriesId === 'wilder-atr')?.data ?? '—')].join('<br/>');
      },
    },
    xAxis: { type: 'category', data: bars.map(b => b.time), axisLabel: { formatter: t => t.slice(5, 16) } },
    yAxis: { type: 'value', position: 'right', scale: true, boundaryGap: ['12%', '12%'] },
    dataZoom: [{ type: 'inside', ...zoom }, { type: 'slider', bottom: 9, height: 26, ...zoom }],
    series: [
      { type: 'candlestick', name: '60 分钟', data: bars.map(b => b.ohlc),
        itemStyle: { color: palette.up, color0: palette.down, borderColor: palette.up, borderColor0: palette.down } },
      ...['fast','slow'].map((field, i) => ({
        type: 'line', name: i ? 'MA55' : 'MA20', data: bars.map(b => b[field]),
        showSymbol: false, lineStyle: { width: 1.6 }, color: i ? palette.brand : '#e6a128',
      })),
      markers('金叉', palette.up, true), markers('死叉', palette.down, false),
    ],
  };
}

function YearChart({ symbol, year, provider }) {
  const { isDark } = useTheme();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [view, setView] = useState({ focus: null });
  const { focus } = view;
  const bars = data?.bars;
  useEffect(() => {
    const controller = new AbortController();
    api.get('/api/strategy/year-cross', { params: { symbol, year, provider }, signal: controller.signal, timeout: 90000 })
      .then(res => { if (!controller.signal.aborted) setData(res.data); })
      .catch(e => {
        if (controller.signal.aborted) return;
        const detail = e.response?.data?.detail;
        setError(typeof detail === 'string' ? detail : '行情加载失败，请刷新或切换行情源');
      });
    return () => controller.abort();
  }, [symbol, year, provider]);
  const option = useMemo(() => bars && chartOption(bars, view.focus, getChartPalette(isDark)), [bars, view, isDark]);
  if (error) return <Alert type="error" message={error} showIcon />;
  if (!bars) return <div style={{ padding: 36, textAlign: 'center' }}><Spin /> 正在合成 60 分钟行情…</div>;
  const signals = bars.flatMap((b,i) => b.cross ? [{ ...b, i }] : []);
  const golden = signals.filter(b => b.cross === '金叉').length;
  return <>
    {!data.warm && <Alert type="warning" message="年前数据不足，年初部分交叉可能缺失。下方显示实际覆盖时段。" />}
    <Space wrap style={{ margin: '12px 0' }}>
      <Tag color="red">金叉 {golden}</Tag><Tag color="green">死叉 {signals.length - golden}</Tag>
      <Typography.Text type="secondary">{bars[0].time} 至 {bars.at(-1).time} · {bars.length} 根</Typography.Text>
      <Button size="small" onClick={() => setView({ focus: null })}>全年视图</Button>
    </Space>
    <ThemedChart option={option} height="clamp(370px, 54vh, 740px)" />
    <Typography.Paragraph strong>交叉记录 · 点击定位到对应 K 线</Typography.Paragraph>
    {signals.length ? <Space wrap>
      {signals.map(({ time, cross, i }) => <Button key={time} size="small" type={focus === i ? 'primary' : 'default'}
        onClick={() => setView({ focus: i })}><span style={{color: focus === i ? 'inherit' : cross === '金叉' ? '#e54854' : '#129c72'}}>{cross}</span>
        {time.slice(5)}</Button>)}
    </Space> : <Empty description="该时段没有确认的交叉" />}
  </>;
}

export default function YearCross() {
  const [symbols, setSymbols] = useState(presets);
  const query = new URLSearchParams(window.location.search);
  const [symbol, setSymbol] = useState(query.get('symbol') || 'JM0');
  const [year, setYear] = useState(currentYear);
  const [provider, setProvider] = useState(query.get('provider') === 'tqsdk' ? 'tqsdk' : 'tdx');
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    api.get('/api/symbols?market_type=futures').then(({data}) => setSymbols(data.futures)).catch(() => {});
  }, [refresh]);
  return <Card title="回测图形" extra={<Tag color="blue">60 分钟 · 加权指数</Tag>}>
    <Space wrap>
      <Select showSearch optionFilterProp="label" aria-label="品种" style={{ width: 190 }} value={symbol} onChange={setSymbol}
        options={symbols.map(s => ({ value: s.code, label: s.name }))} />
      <Select aria-label="年份" value={year} onChange={setYear} options={Array.from({length: 10}, (_,i) =>
        ({ value: currentYear-i, label: (currentYear-i) + ' 年' }))} />
      <Select aria-label="行情源" value={provider} onChange={setProvider} options={[
        { value: 'tdx', label: '通达信' }, { value: 'tqsdk', label: '天勤' }]} />
      <Button icon={<ReloadOutlined />} onClick={() => setRefresh(n => n+1)}>刷新</Button>
      <Typography.Text type="secondary">MA20 上穿 MA55 为金叉，下穿为死叉 · 北京时间收盘确认</Typography.Text>
    </Space>
    <div style={{ marginTop: 12 }}>
      <YearChart key={[symbol,year,provider,refresh].join('-')} {...{symbol,year,provider}} />
    </div>
  </Card>;
}
