import {useEffect,useRef,useState} from 'react';
import {Alert,AutoComplete,Button,Card,Modal,Space,Table,Tag,Typography} from 'antd';
import api from '../utils/api';
import {randomId} from '../utils/randomId';
import {practiceError} from '../utils/practiceError';
import {TradeDetail} from './PracticeBook';
import {saveRequest} from '../utils/watchSession';

function SaveTrade({row,book,close,done,requests}){
  const [name,setName]=useState(book&&!row.books.includes(book.name)?book.name:'');
  const [options,setOptions]=useState([]);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  useEffect(()=>{
    const c=new AbortController();
    api.get('/api/practice',{signal:c.signal}).then(({data})=>setOptions(data.map(b=>({value:b.name}))))
      .catch(()=>{if(!c.signal.aborted)setError('未能读取练习列表，可直接输入名称。')});
    return ()=>c.abort();
  },[]);
  const target=name.trim();
  const duplicate=row.books.includes(target);
  async function save(){
    if(!target||duplicate||busy)return;
    setBusy(true);setError('');
    try{
      const {data:b}=await api.post('/api/practice',{name:target});
      // Keep the same request ID even after a timeout and reopening this dialog.
      await api.post('/api/practice/'+b.id+'/trades',saveRequest(requests.current,row,b,randomId),{timeout:90000});
      done(row.key,b.name);
    }catch(e){setError(practiceError(e))}finally{setBusy(false)}
  }
  return <Modal open title="保存到练习记录" onCancel={()=>{if(!busy)close()}} onOk={save}
    okText="保存" cancelText="取消" confirmLoading={busy} okButtonProps={{disabled:!target||duplicate}}>
    <p>{row.entry.symbol} · {row.entry.entry_time} · {row.entry.strategy} · {row.entry.side===1?'多':'空'} {row.entry.lots} 手</p>
    <AutoComplete style={{width:'100%'}} disabled={busy} options={options} value={name} onChange={setName}
      filterOption={(v,o)=>o.value.includes(v)} placeholder="选择已有记录，或输入新名称" allowClear/>
    <p>{duplicate?'该笔已存入此记录，请选择其他名称。':'按原开仓参数和当前缓存行情计算入库，未平仓结果可能更新。'}</p>
    {error&&<Alert type="error" message={error}/>}
  </Modal>;
}

export default function WatchSession({rows,book,tracked,track,onSaved,Review}){
  const [review,setReview]=useState(null);
  const [saving,setSaving]=useState(null);
  const [page,setPage]=useState(1);
  const [error,setError]=useState('');
  const [visible,setVisible]=useState(new Set());
  const latest=useRef(null);
  const requests=useRef(new Map());
  const hidden=r=>r.practice&&!visible.has(r.key);
  useEffect(()=>{
    if(latest.current!==rows[0]?.key)setPage(1);
    latest.current=rows[0]?.key;
  },[rows]);
  return <Card size="small" style={{marginTop:16}} title={'本次交易 · '+rows.length+' 笔'}
    extra={<Typography.Text type="secondary">最近开仓在前</Typography.Text>}>
    <Typography.Paragraph type="secondary">切换合约和模式会保留本页记录。刷新或离开页面前，请保存需要长期保留的交易。练习单点击回看后显示结果。</Typography.Paragraph>
    {error&&<Alert type="error" message={error}/>}
    <Table size="small" rowKey="key" dataSource={rows} scroll={{x:1160}}
      pagination={{current:page,pageSize:10,showSizeChanger:false,hideOnSinglePage:true,onChange:setPage}}
      locale={{emptyText:'点击开多或开空后，交易会在这里列出'}}
      columns={[
        {title:'合约 / 策略',render:(_,r)=><b>{r.entry.symbol} · {r.entry.strategy}</b>},
        {title:'方向',render:(_,r)=><Tag color={r.entry.side===1?'red':'green'}>{r.entry.side===1?'多':'空'} {r.entry.lots} 手</Tag>},
        {title:'开仓时间',render:(_,r)=>r.entry.entry_time},
        {title:'开仓价',render:(_,r)=>r.entry.price},
        {title:'平仓时间',render:(_,r)=>hidden(r)?'已隐藏':r.outcome.exit?.time??'持仓中'},
        {title:'平仓 / 最新',render:(_,r)=>hidden(r)?'—':r.outcome.exit?.price??r.outcome.last},
        {title:'盈亏（元）',render:(_,r)=>hidden(r)?'—':<Typography.Text style={{color:r.pnl>0?'#cf4149':r.pnl<0?'#08856b':undefined}}>{r.pnl.toFixed(2)}{!r.outcome.exit&&' 浮'}</Typography.Text>},
        {title:'练习记录',width:145,ellipsis:true,render:(_,r)=>r.books.join('、')||'未保存'},
        {title:'操作',fixed:'right',width:280,render:(_,r)=>{
          const exists=tracked.some(t=>t.id===r.entry.id);
          return <Space size={4}>
            <Button size="small" type="primary" ghost onClick={()=>{setVisible(old=>new Set(old).add(r.key));setReview(r)}}>回看 K 线</Button>
            <Button size="small" onClick={()=>setSaving(r)}>{r.books.length?'另存练习':'保存练习'}</Button>
            <Button size="small" disabled={exists} onClick={()=>{
              try{track(r.entry);setError('')}catch{setError('本机保存失败，请检查浏览器存储空间。')}
            }}>{exists?'已跟踪':'加入跟踪'}</Button>
          </Space>;
        }}
      ]}/>
    {review&&<Modal open width="96vw" footer={null} onCancel={()=>setReview(null)}
      title={review.entry.symbol+' · '+review.entry.strategy+' · '+review.entry.entry_time+' '+(review.entry.side===1?'开多':'开空')+' '+review.entry.price+' · '+(review.outcome.exit?'盈亏':'浮盈亏')+' '+review.pnl.toFixed(2)+' 元'}>
      <Review key={review.key} row={review}/>
      <TradeDetail row={review}/>
    </Modal>}
    {saving&&<SaveTrade row={saving} book={book} requests={requests} close={()=>setSaving(null)} done={(key,name)=>{onSaved(key,name);setSaving(null)}}/>}
  </Card>;
}
