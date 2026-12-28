import {useEffect,useRef,useState} from 'react';
import {ReloadOutlined} from '@ant-design/icons';
import {Button,Input,Modal,Popconfirm,Select,Space,Table,Tag,Typography} from 'antd';
import {replayHolding,refreshHolding} from '../utils/holdingApi';
import {holdingRows,loadHoldings} from '../utils/holdingRows';
import {TradeDetail} from './PracticeBook';

const colors={'持有中':'green','模拟离场':'default','待离场':'orange','计算中':'blue','行情不足':'gold','核对成交':'orange'};
const direction=p=>(p.side===1?'多':'空')+' '+p.lots+' 手';

export default function HoldingsModal({list,current,close,openPosition,edit,remove,add,Review,providers,onUpdated}){
  const [results,setResults]=useState(new Map());
  const [query,setQuery]=useState('');
  const [filter,setFilter]=useState('全部');
  const [review,setReview]=useState(null);
  const [refresh,setRefresh]=useState(0);
  const [updating,setUpdating]=useState(null);
  const task=useRef(null);
  function receive(entry,value){
    setResults(old=>new Map(old).set(entry,value));
  }
  useEffect(()=>{
    const controller=new AbortController();
    task.current=controller;
    setUpdating(null);
    setResults(new Map());
    loadHoldings(list,controller.signal,replayHolding,receive);
    return ()=>controller.abort();
  },[list,refresh]);
  async function update(entries){
    const {signal}=task.current;
    setUpdating({entries,done:0});
    await loadHoldings(entries,signal,refreshHolding,(entry,value)=>{
      receive(entry,{...value,requested:true});
      setUpdating(old=>({...old,done:old.done+1}));
      if(value.outcome)onUpdated(entry);
    });
    if(!signal.aborted)setUpdating(null);
  }
  const rows=holdingRows(list,results,query,filter);
  const pending=results.size<list.length;
  return <Modal open width="96vw" style={{top:28,maxWidth:review?1900:1550}} footer={null}
    title={review?'持仓回看 · '+review.entry.symbol:'全部持仓记录（'+list.length+'）'} onCancel={close}>
    {review&&<>
      <Space wrap style={{marginBottom:12}}>
        <Button onClick={()=>setReview(null)}>← 返回列表</Button>
        <b>{direction(review.entry)} · {review.entry.strategy}</b>
        {review.entry.entry_time} 开仓 {review.entry.price} · {review.status}
        <Button type="primary" onClick={()=>openPosition(review.entry)}>切换到该持仓</Button>
      </Space>
      <Review key={review.entry.id} row={review}/>
      <TradeDetail row={review}/>
    </>}
    <div hidden={!!review}>
      <Space wrap style={{marginBlock:12}}>
        <Input.Search aria-label="搜索持仓" placeholder="合约、策略或开仓日期" allowClear style={{width:235}}
          value={query} onChange={e=>setQuery(e.target.value)}/>
        <Select aria-label="筛选持仓状态" style={{width:130}} value={filter} onChange={setFilter}
          options={['全部',...Object.keys(colors)].map(value=>({value,label:value==='全部'?'全部状态':value}))}/>
        <Button type="primary" icon={<ReloadOutlined/>} disabled={pending||!list.length} loading={!!updating}
          onClick={()=>update(list)}>{updating?'更新中 '+updating.done+'/'+updating.entries.length:'更新全部行情'}</Button>
        <Button disabled={!!updating} loading={pending} onClick={()=>setRefresh(n=>n+1)}>{pending?'计算中 '+results.size+'/'+list.length:'按缓存重算'}</Button>
        <Button onClick={add}>手动录入</Button>
        <Button type="primary" onClick={()=>openPosition(null)}>点图新增持仓</Button>
      </Space>
      <Table size="small" rowKey={r=>r.entry.id} dataSource={rows} pagination={false} scroll={{x:1580,y:'58vh'}}
        locale={{emptyText:list.length?'没有符合条件的记录':'暂无持仓，点击「点图新增持仓」或「手动录入」添加'}}
        expandable={{expandRowByClick:true,rowExpandable:r=>!!r.outcome||!!r.error,
          expandedRowRender:r=>r.error?<Typography.Text type="warning">{r.error}</Typography.Text>:<TradeDetail row={r}/>}}
        columns={[
          {title:'合约 / 行情源',width:140,render:(_,r)=><><b>{r.entry.symbol}</b> {r.entry.id===current?.id&&<Tag color="blue">当前</Tag>}
            <div>{providers.find(p=>p.value===r.entry.provider)?.label??r.entry.provider}</div></>},
          {title:'方向',width:85,render:(_,r)=><Tag color={r.entry.side===1?'red':'green'}>{direction(r.entry)}</Tag>},
          {title:'策略',width:85,render:(_,r)=>r.entry.strategy+(r.entry.reentered?' 重入':'')},
          {title:'开仓时间',width:165,sorter:(a,b)=>a.entry.entry_time.localeCompare(b.entry.entry_time),render:(_,r)=><>{r.entry.entry_time}
            {r.outcome?.estimated_fill&&<div>估算 {r.outcome.estimated_fill.start.slice(11)}–{r.outcome.estimated_fill.end.slice(11)}</div>}</>},
          {title:'开仓价',width:85,render:(_,r)=>r.entry.price},
          {title:'状态',width:116,render:(_,r)=><><Tag color={colors[r.status]}>{r.status}</Tag><div>{r.outcome?.exit?.reason??r.outcome?.reason}</div></>},
          {title:'保护价',width:82,render:(_,r)=>r.outcome?.last_protection??r.outcome?.stop??'—'},
          {title:'平仓 / 最新',width:145,render:(_,r)=><>{r.price??'—'}<div>{r.outcome?.exit?.time}</div></>},
          {title:'行情截至（5分钟）',width:165,render:(_,r)=>r.outcome?<>{r.outcome.updated}
            <div>{!results.get(r.entry)?.requested?<Tag>本地缓存</Tag>:r.outcome.cached?<Tag color="gold">更新失败 · 缓存</Tag>:
              r.outcome.current?<Tag color="green">已更新</Tag>:<Tag color="gold">未覆盖最新时段</Tag>}</div></>:'—'},
          {title:'参考盈亏（元）',width:130,render:(_,r)=>r.pnl==null?'—':<Typography.Text style={{color:r.pnl>0?'#cf4149':r.pnl<0?'#08856b':undefined}}>
            {r.pnl.toFixed(2)}{!r.outcome.exit&&' 浮'}</Typography.Text>},
          {title:'操作',width:365,fixed:'right',onCell:()=>({onClick:e=>e.stopPropagation()}),render:(_,r)=><Space size={4}>
            <Button size="small" disabled={pending||!!updating} loading={updating?.entries.includes(r.entry)}
              onClick={()=>update([r.entry])}>更新行情</Button>
            <Button size="small" type="primary" onClick={()=>openPosition(r.entry)}>查看持仓</Button>
            <Button size="small" disabled={!r.outcome||!!updating} onClick={()=>setReview(r)}>回看 K 线</Button>
            <Button size="small" onClick={()=>edit(r.entry)}>编辑</Button>
            <Popconfirm title={'移除 '+r.entry.symbol+' '+r.entry.entry_time+' 的本地记录？'} okText="移除" cancelText="取消"
              onConfirm={()=>remove(r.entry)}><Button danger size="small">移除</Button></Popconfirm>
          </Space>}
        ]}/>
      <Typography.Paragraph type="secondary" style={{marginTop:12}}>显示 {rows.length} / {list.length} 笔。更新全部行情会按各持仓的行情源读取已完成的 5 分钟线，重算保护价和模拟盈亏。按缓存重算仅使用本地数据。点击行查看详情。</Typography.Paragraph>
    </div>
  </Modal>;
}
