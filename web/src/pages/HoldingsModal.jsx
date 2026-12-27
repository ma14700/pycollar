import {useEffect,useState} from 'react';
import {Button,Input,Modal,Popconfirm,Select,Space,Table,Tag,Typography} from 'antd';
import api from '../utils/api';
import {holdingRows,loadHoldings} from '../utils/holdingRows';
import {TradeDetail} from './PracticeBook';

const replay=(entry,signal)=>api.post('/api/strategy/position-watch',{...entry,local_only:true},{signal,timeout:90000});
const colors={'持有中':'green','模拟离场':'default','待离场':'orange','计算中':'blue','行情不足':'gold'};
const direction=p=>(p.side===1?'多':'空')+' '+p.lots+' 手';

export default function HoldingsModal({list,current,close,openPosition,edit,remove,add,Review,providers}){
  const [results,setResults]=useState(new Map());
  const [query,setQuery]=useState('');
  const [filter,setFilter]=useState('全部');
  const [review,setReview]=useState(null);
  const [refresh,setRefresh]=useState(0);
  useEffect(()=>{
    const controller=new AbortController();
    setResults(new Map());
    loadHoldings(list,controller.signal,replay,(entry,value)=>setResults(old=>new Map(old).set(entry,value)));
    return ()=>controller.abort();
  },[list,refresh]);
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
        <Button loading={pending} onClick={()=>setRefresh(n=>n+1)}>{pending?'计算中 '+results.size+'/'+list.length:'按缓存重算'}</Button>
        <Button onClick={add}>手动录入</Button>
        <Button type="primary" onClick={()=>openPosition(null)}>点图新增持仓</Button>
      </Space>
      <Table size="small" rowKey={r=>r.entry.id} dataSource={rows} pagination={false} scroll={{x:1360,y:'58vh'}}
        locale={{emptyText:list.length?'没有符合条件的记录':'暂无持仓，点击「点图新增持仓」或「手动录入」添加'}}
        expandable={{expandRowByClick:true,rowExpandable:r=>!!r.outcome||!!r.error,
          expandedRowRender:r=>r.error?<Typography.Text type="warning">{r.error}</Typography.Text>:<TradeDetail row={r}/>}}
        columns={[
          {title:'合约 / 行情源',width:140,render:(_,r)=><><b>{r.entry.symbol}</b> {r.entry.id===current?.id&&<Tag color="blue">当前</Tag>}
            <div>{providers.find(p=>p.value===r.entry.provider)?.label??r.entry.provider}</div></>},
          {title:'方向',width:85,render:(_,r)=><Tag color={r.entry.side===1?'red':'green'}>{direction(r.entry)}</Tag>},
          {title:'策略',width:85,render:(_,r)=>r.entry.strategy+(r.entry.reentered?' 重入':'')},
          {title:'开仓时间',width:165,sorter:(a,b)=>a.entry.entry_time.localeCompare(b.entry.entry_time),render:(_,r)=>r.entry.entry_time},
          {title:'开仓价',width:85,render:(_,r)=>r.entry.price},
          {title:'状态',width:116,render:(_,r)=><><Tag color={colors[r.status]}>{r.status}</Tag><div>{r.outcome?.exit?.reason??r.outcome?.reason}</div></>},
          {title:'保护价',width:82,render:(_,r)=>r.outcome?.last_protection??r.outcome?.stop??'—'},
          {title:'平仓 / 最新',width:145,render:(_,r)=><>{r.price??'—'}<div>{r.outcome?.exit?.time??r.outcome?.updated}</div></>},
          {title:'参考盈亏（元）',width:130,render:(_,r)=>r.pnl==null?'—':<Typography.Text style={{color:r.pnl>0?'#cf4149':r.pnl<0?'#08856b':undefined}}>
            {r.pnl.toFixed(2)}{!r.outcome.exit&&' 浮'}</Typography.Text>},
          {title:'操作',width:285,fixed:'right',onCell:()=>({onClick:e=>e.stopPropagation()}),render:(_,r)=><Space size={4}>
            <Button size="small" type="primary" onClick={()=>openPosition(r.entry)}>查看持仓</Button>
            <Button size="small" disabled={!r.outcome} onClick={()=>setReview(r)}>回看 K 线</Button>
            <Button size="small" onClick={()=>edit(r.entry)}>编辑</Button>
            <Popconfirm title={'移除 '+r.entry.symbol+' '+r.entry.entry_time+' 的本地记录？'} okText="移除" cancelText="取消"
              onConfirm={()=>remove(r.entry)}><Button danger size="small">移除</Button></Popconfirm>
          </Space>}
        ]}/>
      <Typography.Paragraph type="secondary" style={{marginTop:12}}>显示 {rows.length} / {list.length} 笔。点击行查看保护价路径和离场依据。状态与盈亏按本地缓存模拟，未计手续费和滑点。查看持仓可刷新行情。</Typography.Paragraph>
    </div>
  </Modal>;
}
