import React,{useEffect,useState} from 'react';
import {Alert,Button,Card,Input,Modal,Select,Space,Statistic,Table,Tag,Typography} from 'antd';
import api from '../utils/api';

import {practiceError} from '../utils/practiceError';

export function TradeDetail({row}){
  const {entry:p,outcome:r}=row;
  return <div style={{maxWidth:940}}>
    <Typography.Paragraph>
      {p.provider} · 60 分钟 · {p.reentered?'MA144 重入':'首次开仓'} · 最小变动 {p.tick} · 乘数 {r.multiplier} · 行情截至 {r.updated}
      <br/>ATR14 {r.atr.toFixed(2)} 初始止损 {r.initial} {r.guard_label??'2%'} 保本 {r.guard} {r.trail_label??r.trail_activate_pct+'%'} 启动 {r.trail} 大 K 线 {r.big_label??r.big_candle_pct+'%'} 最后保护价 {r.last_protection}
    </Typography.Paragraph>
    {r.events.map((e,i)=><div key={i} style={{marginBottom:6}}>
      <Tag>{e.time}</Tag><b>{e.action} {e.price}</b> {e.detail}
    </div>)}
    {r.notes.map(n=><div key={n}>{n}</div>)}
  </div>;
}

function History({book,close,Review}){
  const [review,setReview]=useState(null);
  const [rows,setRows]=useState([]);
  const [busy,setBusy]=useState(true);
  const [error,setError]=useState('');
  const [retry,setRetry]=useState(0);
  const url='/api/practice/'+book.id+'/trades';
  useEffect(()=>{
    const controller=new AbortController();
    setBusy(true);setError('');
    api.get(url,{signal:controller.signal}).then(r=>setRows(r.data))
      .catch(e=>{if(!controller.signal.aborted)setError(practiceError(e))})
      .finally(()=>{if(!controller.signal.aborted)setBusy(false)});
    return ()=>controller.abort();
  },[url,retry]);
  async function refresh(id){
    setBusy(true);setError('');
    try{
      const {data}=await api.post(url+'/'+id+'/refresh');
      setRows(old=>old.map(t=>t.id===id?data:t));
    }catch(e){setError(practiceError(e))}finally{setBusy(false)}
  }
  const closed=rows.filter(r=>r.outcome.exit);
  const wins=closed.filter(r=>r.pnl>0).length;
  const sum=list=>list.reduce((n,r)=>n+r.pnl,0);
  return <Modal open width={review?'96vw':1140} title={'练习明细 · '+book.name} footer={null} onCancel={close}>
    {review&&<>
      <Space wrap style={{marginBottom:12}}>
        <Button onClick={()=>setReview(null)}>← 返回明细</Button>
        <b>{review.entry.symbol} · {review.entry.strategy} · {review.entry.side===1?'多':'空'} {review.entry.lots} 手</b>
        <span>{review.entry.entry_time} 开仓 {review.entry.price} → {review.outcome.exit
          ?review.outcome.exit.time+' 平仓 '+review.outcome.exit.price:'持仓中'}</span>
        <Tag color={review.pnl>0?'red':review.pnl<0?'green':'default'}>{review.outcome.exit?'盈亏':'浮盈亏'} {review.pnl.toFixed(2)} 元</Tag>
      </Space>
      <Review key={review.id} row={review}/>
      <TradeDetail row={review}/>
    </>}
    <div hidden={!!review}>
    <Space size="large" wrap style={{marginBottom:16}}>
      <Statistic title="总开仓" value={rows.length}/>
      <Statistic title="已平仓" value={closed.length}/>
      <Statistic title="盈利 / 亏损" value={wins+' / '+closed.filter(r=>r.pnl<0).length}/>
      <Statistic title="胜率" value={closed.length?(100*wins/closed.length).toFixed(1)+'%':'—'}/>
      <Statistic title="已平仓盈亏（元）" value={sum(closed)} precision={2}/>
      <Statistic title="未平仓浮盈亏（元）" value={sum(rows)-sum(closed)} precision={2}/>
    </Space>
    {error&&<Alert type="error" message={error} action={<Button onClick={()=>setRetry(n=>n+1)}>重新读取</Button>}/>}
    <Table size="small" loading={busy} rowKey="id" dataSource={rows} scroll={{x:1090}}
      locale={{emptyText:'还没有交易，点选 K 线后开多或开空即可自动保存'}}
      expandable={{expandedRowRender:r=><TradeDetail row={r}/>,expandRowByClick:true}}
      columns={[
        {title:'合约',render:(_,r)=>r.entry.symbol},
        {title:'策略',render:(_,r)=>r.entry.strategy},
        {title:'方向',render:(_,r)=>(r.entry.side===1?'多':'空')+r.entry.lots+'手'},
        {title:'开仓时间',render:(_,r)=>r.entry.entry_time},
        {title:'开仓价',render:(_,r)=>r.entry.price},
        {title:'平仓时间',render:(_,r)=>r.outcome.exit?.time??'持仓中'},
        {title:'平仓 / 最新',render:(_,r)=>r.outcome.exit?.price??r.outcome.last},
        {title:'盈亏（元）',render:(_,r)=><Typography.Text style={{color:r.pnl>0?'#cf4149':r.pnl<0?'#08856b':undefined}}>{r.pnl.toFixed(2)}{!r.outcome.exit&&' 浮'}</Typography.Text>},
        {title:'离场原因',render:(_,r)=>r.outcome.exit?.reason??<Button size="small" onClick={e=>{e.stopPropagation();refresh(r.id)}}>按缓存更新</Button>},
        {title:'回看',width:104,fixed:'right',render:(_,r)=><Button size="small" type="primary" ghost
          onClick={e=>{e.stopPropagation();setReview(r)}}>回看 K 线</Button>}
      ]}/>
    <Typography.Text type="secondary">点击行查看保护价与离场过程。每笔独立回放，按保存时的行情计算，未扣手续费和滑点。未平仓记录可在刷新相应合约后更新。</Typography.Text>
    </div>
  </Modal>;
}

export default function PracticeBook({book,select,disabled,Review,revision}){
  const [books,setBooks]=useState([]);
  const [name,setName]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [show,setShow]=useState(false);
  useEffect(()=>{
    const c=new AbortController();
    api.get('/api/practice',{signal:c.signal}).then(r=>setBooks(r.data))
      .catch(e=>{if(!c.signal.aborted)setError(practiceError(e))});
    return ()=>c.abort();
  },[revision]);
  async function start(){
    if(!name.trim()||busy||disabled)return;
    setBusy(true);setError('');
    try{
      const {data}=await api.post('/api/practice',{name:name.trim()});
      setBooks(old=>[data,...old.filter(b=>b.id!==data.id)]);
      select(data);setName('');
    }catch(e){setError(practiceError(e))}finally{setBusy(false)}
  }
  return <Card size="small" style={{marginBottom:12}}>
    <Space wrap>
      <b>练习记录</b>
      <Select showSearch optionFilterProp="label" placeholder="选择已有回测记录" style={{width:225}}
        disabled={disabled||busy} value={book?.id} options={books.map(b=>({value:b.id,label:b.name}))}
        onChange={id=>{select(books.find(b=>b.id===id));setName('');setError('')}}/>
      <Input placeholder="输入新名称，同名续记" style={{width:215}} maxLength={80} value={name}
        disabled={disabled||busy} onChange={e=>setName(e.target.value)} onPressEnter={start}/>
      <Button type="primary" loading={busy} disabled={disabled||!name.trim()} onClick={start}>保存并开始</Button>
      <Button disabled={!book||disabled} onClick={()=>setShow(true)}>查看练习明细</Button>
      {book&&<Tag color="blue">当前记录 · {book.name}</Tag>}
    </Space>
    {error&&<Alert message={error} type="error"/>}
    {show&&book&&<History book={book} Review={Review} close={()=>setShow(false)}/>}
  </Card>;
}
