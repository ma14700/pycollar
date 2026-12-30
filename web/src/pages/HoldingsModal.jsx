import {useEffect,useMemo,useRef,useState} from 'react';
import {ReloadOutlined} from '@ant-design/icons';
import {Button,Grid,Input,Modal,Popconfirm,Select,Space,Table,Tag,Typography} from 'antd';
import {replayHolding,refreshHolding} from '../utils/holdingApi';
import {formatHoldingTime,contractLabel,holdingRows,holdingSummary,loadHoldings} from '../utils/holdingRows';
import {TradeDetail} from './PracticeBook';

const colors={'持有中':'green','模拟离场':'default','待离场':'orange','计算中':'blue','行情不足':'gold','核对成交':'orange'};
const direction=p=>(p.side===1?'多':'空')+' '+p.lots+' 手';

const money=new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2,signDisplay:'exceptZero'});
const amountColor=value=>value>0?'#cf4149':value<0?'#08856b':undefined;

export default function HoldingsModal({list,current,close,openPosition,edit,saveReason,remove,add,Review,providers,onUpdated}){
  const [draft,setDraft]=useState(null);
  const replayKey=JSON.stringify(list,(key,value)=>key==='entry_reason'?undefined:value);
  const replayList=useMemo(()=>JSON.parse(replayKey),[replayKey]);
  const [quotes,setResults]=useState(new Map());
  const results=new Map(list.filter(entry=>quotes.has(entry.id)).map(entry=>[entry,quotes.get(entry.id)]));
  const [query,setQuery]=useState('');
  const [filter,setFilter]=useState('全部');
  const [review,setReview]=useState(null);
  const [refresh,setRefresh]=useState(0);
  const [updating,setUpdating]=useState(null);
  const task=useRef(null);
  function receive(entry,value){
    setResults(old=>new Map(old).set(entry.id,value));
  }
  useEffect(()=>{
    const controller=new AbortController();
    task.current=controller;
    setUpdating(null);
    setResults(new Map());
    loadHoldings(replayList,controller.signal,replayHolding,receive);
    return ()=>controller.abort();
  },[replayList,refresh]);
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
  const summary=holdingSummary(rows);
  const screens=Grid.useBreakpoint();
  const wide=screens.xxl;
  const pending=results.size<list.length;
  return <Modal open width="calc(100vw - 32px)" style={{top:16,maxWidth:2048,paddingBottom:16}} footer={null}
    title={review?'持仓回看 · '+contractLabel(review.entry.symbol):'全部持仓记录（'+list.length+'）'} onCancel={close}>
    {draft&&<Modal open title="开仓理由" width={480} okText="保存" cancelText="取消"
      onCancel={()=>setDraft(null)} onOk={()=>{
        if(saveReason(draft.entry,draft.text.trim()))setDraft(null);
      }}>
      <Typography.Paragraph>{contractLabel(draft.entry.symbol)} · {direction(draft.entry)} · {draft.entry.entry_time}</Typography.Paragraph>
      <Input.TextArea autoFocus aria-label="开仓理由" rows={4} maxLength={500} showCount
        placeholder="记录当时的入场信号、盘面判断或交易计划" value={draft.text}
        onChange={e=>setDraft({...draft,text:e.target.value})}/>
      <div style={{height:22}}/>
    </Modal>}
    {review&&<>
      <Space wrap style={{marginBottom:12}}>
        <Button onClick={()=>setReview(null)}>← 返回列表</Button>
        <b>{direction(review.entry)} · {review.entry.strategy}</b>
        {review.entry.entry_time} 开仓 {review.entry.price} · {review.status}
        <Button type="primary" onClick={()=>openPosition(review.entry)}>切换到该持仓</Button>
      </Space>
      {review.entry.entry_reason&&<Typography.Paragraph style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}><b>开仓理由　</b>{review.entry.entry_reason}</Typography.Paragraph>}
      <Review key={review.entry.id} row={review}/>
      <TradeDetail row={review}/>
    </>}
    <div hidden={!!review}>
      <div style={{display:'flex',alignItems:'center',flexWrap:'wrap',gap:'8px 30px',padding:'10px 16px',marginTop:14,
        background:'rgba(80,130,210,.07)',borderRadius:8,fontVariantNumeric:'tabular-nums'}}>
        {[[query.trim()||filter!=='全部'?'筛选参考总盈亏':'参考总盈亏',summary.total],['持仓浮盈亏',summary.floating],['模拟离场盈亏',summary.closed]].map(([label,value],i)=>
          <span key={label}>{label}（元） <strong style={{fontSize:i?17:23,color:amountColor(value)}}>
            {summary.count?money.format(value):'—'}</strong></span>)}
        <Typography.Text type="secondary" style={{marginLeft:'auto'}}>已计入 {summary.count} / {rows.length} 笔
          {rows.length>summary.count&&<Tag color="gold" style={{marginLeft:8}}>{rows.length-summary.count} 笔未计入</Tag>}
        </Typography.Text>
      </div>
      <Space wrap style={{marginBlock:12}}>
        <Input.Search aria-label="搜索持仓" placeholder="品种、合约、策略、日期或理由" allowClear style={{width:235}}
          value={query} onChange={e=>setQuery(e.target.value)}/>
        <Select aria-label="筛选持仓状态" style={{width:130}} value={filter} onChange={setFilter}
          options={['全部',...Object.keys(colors)].map(value=>({value,label:value==='全部'?'全部状态':value}))}/>
        <Button type="primary" icon={<ReloadOutlined/>} disabled={pending||!list.length} loading={!!updating}
          onClick={()=>update(replayList)}>{updating?'更新中 '+updating.done+'/'+updating.entries.length:'更新全部行情'}</Button>
        <Button disabled={!!updating} loading={pending} onClick={()=>setRefresh(n=>n+1)}>{pending?'计算中 '+results.size+'/'+list.length:'按缓存重算'}</Button>
        <Button onClick={add}>手动录入</Button>
        <Button type="primary" onClick={()=>openPosition(null)}>点图新增持仓</Button>
      </Space>
      <Table size="small" rowKey={r=>r.entry.id} dataSource={rows} pagination={false} scroll={{x:wide?1480:1100,y:'calc(100vh - 330px)'}}
        locale={{emptyText:list.length?'没有符合条件的记录':'暂无持仓，点击「点图新增持仓」或「手动录入」添加'}}
        expandable={{columnWidth:34,expandRowByClick:true,rowExpandable:r=>!!r.outcome||!!r.error||!!r.entry.entry_reason,
          expandedRowRender:r=><>
            {r.entry.entry_reason&&<div style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere',marginBottom:8}}><b>开仓理由　</b>{r.entry.entry_reason}</div>}
            {r.error?<Typography.Text type="warning">{r.error}</Typography.Text>:r.outcome&&<TradeDetail row={r}/>}</>}}
        columns={[
          {title:'合约 / 行情源',width:wide?150:120,render:(_,r)=><><b>{contractLabel(r.entry.symbol)}</b>
            {r.entry.entry_reason&&<Typography.Paragraph style={{margin:0,fontSize:13,whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}
              type="secondary" ellipsis={{rows:2,tooltip:r.entry.entry_reason}}>开仓理由 · {r.entry.entry_reason}</Typography.Paragraph>}
            <div><Button type="link" size="small" style={{paddingInline:0}} onClick={e=>{
              e.stopPropagation();
              setDraft({entry:r.entry,text:r.entry.entry_reason??''});
            }}>{r.entry.entry_reason?'修改理由':'补充开仓理由'}</Button></div>
            <div>{r.entry.id===current?.id&&<Tag color="blue">当前</Tag>}{providers.find(p=>p.value===r.entry.provider)?.label??r.entry.provider}</div></>},
          {title:'方向 / 策略',width:84,render:(_,r)=><><Tag color={r.entry.side===1?'red':'green'}>{direction(r.entry)}</Tag>
            <div>{r.entry.strategy}{r.entry.reentered?' 重入':''}</div></>},
          {title:'开仓价 / 时间',width:wide?148:102,sorter:(a,b)=>a.entry.entry_time.localeCompare(b.entry.entry_time),render:(_,r)=><>{r.entry.price}<div>{r.entry.entry_time}</div>
            {r.outcome?.estimated_fill&&<div>估算 {r.outcome.estimated_fill.start.slice(11)}–{r.outcome.estimated_fill.end.slice(11)}</div>}</>},
          {title:'持有时间',width:wide?118:94,sorter:(a,b)=>(a.outcome?.period?.minutes??-1)-(b.outcome?.period?.minutes??-1),
            render:(_,r)=>formatHoldingTime(r.outcome?.period?.minutes)},
          {title:'持有K线',width:90,sorter:(a,b)=>(a.outcome?.period?.bars??-1)-(b.outcome?.period?.bars??-1),
            render:(_,r)=>r.outcome?.period?.bars==null?'—':r.outcome.period.bars+' 根'},
          {title:'状态',width:84,render:(_,r)=><><Tag color={colors[r.status]}>{r.status}</Tag><div>{r.outcome?.exit?.reason??r.outcome?.reason}</div></>},
          {title:'保护价',width:66,render:(_,r)=>r.outcome?.last_protection??r.outcome?.stop??'—'},
          {title:'平仓 / 最新',width:wide?148:102,render:(_,r)=><>{r.price??'—'}<div>{r.outcome?.exit?.time}</div></>},
          {title:'行情截至',width:wide?152:112,render:(_,r)=>r.outcome?<>{r.outcome.updated}
            <div>{!results.get(r.entry)?.requested?<Tag>本地缓存</Tag>:r.outcome.cached?<Tag color="gold">更新失败 · 缓存</Tag>:
              r.outcome.current?<Tag color="green">已更新</Tag>:<Tag color="gold">未覆盖最新时段</Tag>}</div></>:'—'},
          {title:'盈亏（元）',width:108,align:'right',render:(_,r)=>r.pnl==null?'—':<Typography.Text style={{color:amountColor(r.pnl)}}>
            {r.pnl.toFixed(2)}{!r.outcome.exit&&' 浮'}</Typography.Text>},
          {title:'操作',width:wide?328:152,onCell:()=>({onClick:e=>e.stopPropagation()}),render:(_,r)=><Space wrap size={4}>
            <Button size="small" disabled={pending||!!updating} loading={updating?.entries.some(item=>item.id===r.entry.id)}
              onClick={()=>update([r.entry])}>更新行情</Button>
            <Button size="small" type="primary" onClick={()=>openPosition(r.entry)}>查看持仓</Button>
            <Button size="small" disabled={!r.outcome||!!updating} onClick={()=>setReview(r)}>回看 K 线</Button>
            <Button size="small" onClick={()=>edit(r.entry)}>编辑</Button>
            <Popconfirm title={'移除 '+r.entry.symbol+' '+r.entry.entry_time+' 的本地记录？'} okText="移除" cancelText="取消"
              onConfirm={()=>remove(r.entry)}><Button danger size="small">移除</Button></Popconfirm>
          </Space>}
        ]}/>
      <Typography.Paragraph type="secondary" style={{marginTop:12}}>显示 {rows.length} / {list.length} 笔。持有时间从成交或估算成交起算，至模拟离场或行情截止，含休市。持有 K 线按 60 分钟统计，含开仓和离场所在根及未收盘线。点击行查看详情。</Typography.Paragraph>
    </div>
  </Modal>;
}
