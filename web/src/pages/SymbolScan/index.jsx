import React, { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Empty, Modal, Progress, Segmented, Select, Space, Tag, theme } from 'antd';
import { ScanOutlined, LineChartOutlined } from '@ant-design/icons';
import api from '../../utils/api';
import ThemedChart from '../../components/ThemedChart';
import { useTheme } from '../../context/ThemeContext';
import { getChartPalette } from '../../utils/chartTheme';
import { matches, age, dailyChart } from './scan';
import './scan.css';

const groups = { recent: '近期交叉', macd: 'MACD', ma: 'MA20 / 55', both: '双交叉同向', hour: '60 分钟同向', channel: '20 日突破', all: '全部品种' };
const sources = { tdx: '通达信', tqsdk: '天勤' };
const keyNames = ['JM0','FU0','J0','I0','RB0','HC0','SC0','MA0','SA0','FG0','AU0','AG0','CU0','M0','P0','Y0'];
const label = side => side > 0 ? '金叉' : side < 0 ? '死叉' : '持平';
const when = n => n === 0 ? '当日' : n + ' 日前';
const direction = side => side > 0 ? 'red' : side < 0 ? 'green' : 'default';

function Signal({ event, days, title }) {
  return <div className="trend-cell">
    <small>{title}</small>
    <div><Tag color={direction(event.side)}>{event.time ? label(event.side) : ['持平','多头','空头'][event.side === -1 ? 2 : event.side]}</Tag>
      {event.age !== null && <span style={{fontWeight: event.age < days ? 700 : 400}}>{when(event.age)}</span>}
    </div>
    <small>{event.time || '历史内未见交叉'} {event.zone}</small>
  </div>;
}

function Hour({ row }) {
  const h = row.hour;
  return <div className="trend-cell">
    <small>60 分钟</small>
    {h ? <>
      <div><Tag color={direction(h.side)}>{h.side > 0 ? '多头' : h.side < 0 ? '空头' : '持平'}</Tag>
        {h.touches.length ? (h.side > 0 ? '回踩 ' : '反抽 ') + h.touches.join('/') : h.age === 0 ? '刚' + label(h.side) : '—'}
      </div>
      <small>{h.end.slice(5)} · {h.close}</small>
    </> : <span title={row.hourError}>小时线缺失</span>}
  </div>;
}

function Detail({ row, days, onClose }) {
  const { isDark } = useTheme();
  const h = row.hour;
  return <Modal open onCancel={onClose} width={900} title={row.name + ' · 加权指数'} footer={null}>
    <Space wrap size={18}>
      <Signal title="日线 MACD" event={row.macd} days={days} />
      <Signal title="日线 MA20 / 55" event={row.ma} days={days} />
      <Hour row={row} />
    </Space>
    <ThemedChart height={454} option={dailyChart(row, getChartPalette(isDark))} />
    <p>截至 {row.day} · 日收 {row.close} · 最近 90 根以内日线，虚线标记图内最近一次交叉。</p>
    {row.channel && <p>{row.channel.time} 收盘{row.channel.side > 0 ? '突破前 20 日高点' : '跌破前 20 日低点'}</p>}
    {h ? <p>60 分钟 MA20 {h.fast} / MA55 {h.slow} · {h.time ? h.time + ' ' + label(h.side) : '近期未见交叉'}</p>
      : <Alert type="warning" message={row.hourError} />}
    <Button type="primary" icon={<LineChartOutlined />} href={'/year-cross?symbol=' + row.symbol + '&provider=' + row.provider} target="_blank">查看 60 分钟回测图形</Button>
  </Modal>;
}

export default function SymbolScan() {
  const { token } = theme.useToken();
  const [symbols,setSymbols] = useState([]);
  const [selection,setSelection] = useState([]);
  const [provider,setProvider] = useState('tdx');
  const [days,setDays] = useState(5);
  const [group,setGroup] = useState('recent');
  const [side,setSide] = useState(0);
  const [rows,setRows] = useState([]);
  const [loading,setLoading] = useState(false);
  const [loadError,setLoadError] = useState(false);
  const [query,setQuery] = useState('');
  const [detail,setDetail] = useState(null);
  const [total,setTotal] = useState(0);
  const active = useRef(null);

  useEffect(() => {
    const ctl = new AbortController();
    api.get('/api/symbols?market_type=futures',{signal:ctl.signal}).then(({data}) => {
      const list = data.futures;
      if (!list.length) throw Error();
      setSymbols(list);
      setSelection(list.map(s => s.code));
    }).catch(() => { if (!ctl.signal.aborted) setLoadError(true); });
    return () => { ctl.abort(); active.current?.abort(); };
  }, []);

  const failures = rows.filter(r => r.error || r.hourError);
  const ok = rows.filter(r => !r.error);
  const shown = ok.filter(r => matches(r,group,days,side) && (r.name+' '+r.symbol).toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a,b) => age(a,group)-age(b,group) || a.symbol.localeCompare(b.symbol));
  const latest = ok.reduce((s,r) => r.day > s ? r.day : s,'');
  const reset = () => { setRows([]); setTotal(0); setDetail(null); };

  async function scan(retry = false) {
    if (active.current) return;
    const ctl = new AbortController();
    active.current = ctl;
    const codes = retry ? failures.map(r => r.symbol) : selection;
    const queue = symbols.filter(s => codes.includes(s.code)).sort((a,b) =>
      Number(keyNames.includes(b.code)) - Number(keyNames.includes(a.code)));
    setRows(retry ? rows.filter(r => !codes.includes(r.symbol)) : []);
    setTotal(selection.length);
    setLoading(true);
    async function worker() {
      while (queue.length && !ctl.signal.aborted) {
        const {code:symbol,name} = queue.shift();
        let result;
        try {
          const { data } = await api.get('/api/strategy/trend-scan', {
            params: {symbol,provider}, signal: ctl.signal, timeout: 55000,
          });
          result = data;
        } catch (e) {
          const msg = e.response?.data?.detail;
          result = {error: typeof msg === 'string' ? msg : '请求超时或行情不可用'};
        }
        if (!ctl.signal.aborted) setRows(old => [...old,{ ...result, symbol, name, provider }]);
      }
    }
    await Promise.all(Array.from({length:provider === 'tdx' ? 3 : 1},worker));
    if (active.current === ctl) { active.current=null; setLoading(false); }
  }
  const pick = codes => { setSelection(codes); reset(); };
  return <div className="trend-page" style={{'--border':token.colorBorderSecondary,'--muted':token.colorTextSecondary,
    '--surface':token.colorBgContainer,'--accent':token.colorPrimary,'--tint':token.colorPrimaryBg}}>
    <Card size="small" title="品种扫描" extra={<Tag color="blue">加权指数 · 已收盘</Tag>}>
      <Space wrap>
        <Select mode="multiple" aria-label="扫描品种" maxTagCount={1} optionFilterProp="search" allowClear
          style={{width:220}} placeholder="搜索品种" disabled={loading} value={selection} onChange={pick}
          options={symbols.map(s=>({label:s.name,value:s.code,search:s.name+" "+s.code}))} />
        <Button disabled={loading} onClick={()=>pick(symbols.map(s=>s.code))}>全选</Button>
        <Button disabled={loading} onClick={()=>pick(keyNames.filter(k=>symbols.some(s=>s.code===k)))}>常用品种</Button>
        <Select aria-label="行情源" value={provider} disabled={loading} onChange={p=>{setProvider(p);reset();}}
          options={Object.entries(sources).map(([value,label])=>({value,label}))} />
        {loading ? <Button danger onClick={()=>{active.current?.abort();active.current=null;setLoading(false);}}>停止扫描</Button>
          : <Button type="primary" disabled={!selection.length} icon={<ScanOutlined />} onClick={()=>scan()}>开始扫描 · {selection.length}</Button>}
      </Space>
      {loadError && <Alert type="error" message="品种列表加载失败，请刷新页面" />}
      {!!total && <div className="trend-progress">
        <span>{loading ? '扫描中' : rows.length < total ? '已停止' : '已完成'} {rows.length}/{total} · 日线可用 {ok.length}</span>
        <Progress percent={Math.round(100*rows.length/total)} size="small" showInfo={false} />
      </div>}
      {!!failures.length && <details>
        <summary>行情不完整 {failures.length} 个，展开查看</summary>
        {failures.map(r=><div key={r.symbol}>{r.name} · {r.error || r.hourError}</div>)}
        <Button disabled={loading} onClick={()=>scan(true)}>重试缺失品种</Button>
      </details>}
    </Card>
    <div className="trend-results">
      <Space wrap style={{justifyContent:'space-between',display:'flex'}}>
        <Segmented value={days} onChange={setDays} options={[1,3,5,10].map(n=>({value:n,label:n===1?'当日':'近 '+n+' 日'}))} />
        <Segmented value={side} onChange={setSide} options={[{label:'双向',value:0},{label:'看多',value:1},{label:'看空',value:-1}]} />
      </Space>
      <div className="trend-groups">{Object.entries(groups).map(([id,name])=>
        <button key={id} aria-pressed={group===id} onClick={()=>setGroup(id)}>{name} <b>{ok.filter(r=>matches(r,id,days,side)).length}</b></button>)}</div>
      <div className="trend-meta">
        <input type="search" placeholder="筛选名称或代码" value={query} onChange={e=>setQuery(e.target.value)} />
        <span>{shown.length} 个品种 {latest && ' · 最新日线 '+latest}</span>
      </div>
      <details><summary>查看筛选口径</summary>
        <p>按各品种最后收盘日倒数交易日，当日计入。日线 MACD 使用 DIF / DEA（12、26、9），零轴位置取交叉确认日。均线按 MA20 和 MA55，触线不算反向穿越。</p>
        <p>近期交叉取两种指标最近一次交叉的并集。双交叉要求两种交叉均在窗口内且同向。60 分钟同向要求至少一种近期日线交叉和当前小时均线同向。20 日突破按收盘超出前 20 日高低点判断。全部品种按任一日线指标当前方向筛选。</p>
        <p>60 分钟由 15 分钟线按交易时段合成。回踩或反抽指最近一根小时线触及上一根 MA20 或 MA55，前后收盘都在趋势一侧。时间为北京收盘时间。</p>
      </details>
      {!shown.length && <Empty description={!total?'选择品种开始扫描':loading?'正在读取行情…':'当前筛选无结果，请切换时间窗口或查看全部品种'} />}
      {shown.map(row=><div className="trend-row" key={row.symbol}>
        <div><strong>{row.name}</strong><small style={{color:row.day<latest?token.colorWarning:undefined}}>{row.day} · {row.close}</small>
          {row.channel?.age < days && <Tag color={direction(row.channel.side)}>20 日{row.channel.side>0?'突破':'跌破'} · {when(row.channel.age)}</Tag>}</div>
        <Signal title="日线 MACD" event={row.macd} days={days} />
        <Signal title="日线 MA20 / 55" event={row.ma} days={days} />
        <Hour row={row} />
        <Button size="small" onClick={()=>setDetail(row)}>看图</Button>
      </div>)}
    </div>
    {detail && <Detail row={detail} days={days} onClose={()=>setDetail(null)} />}
  </div>;
}
