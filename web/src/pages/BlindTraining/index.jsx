import React, { useEffect, useState } from 'react';
import { Alert, Button, Drawer, Empty, Input, InputNumber, Segmented, Select, Spin, Tag, message } from 'antd';
import { AimOutlined, DownloadOutlined, HistoryOutlined } from '@ant-design/icons';
import api from '../../utils/api';
import { futuresMap } from '../../constants';
import CandlePanel from './CandlePanel';
import './blind.css';

const url='/api/blind';
const choices=Object.entries({...futuresMap,SI:'工业硅',LC:'碳酸锂',PS:'多晶硅',LG:'原木',PR:'瓶片',AD:'铸造铝合金',OP:'胶版印刷纸'})
  .map(([value,name])=>({value,label:name+' · '+value}));
const clock=t=>t?.replace('T',' ').slice(0,16);
const empty={direction:'',reason:'',exit:'固定阻撑',stop:null,target:null};
const draftKey=id=>'blind:v1:'+id;
function draft(id) {
  try {return JSON.parse(localStorage.getItem(draftKey(id)))||empty;} catch {return empty;}
}
function errorText(e) {
  const detail=e.response?.data?.detail;
  return typeof detail==='string'?detail:'请求未完成，请检查后端和天勤连接后重试';
}

function Practice({symbol,changeSymbol}) {
  const [list,setList]=useState([]);
  const [item,setItem]=useState(null);
  const [form,setForm]=useState(empty);
  const [memo,setMemo]=useState('');
  const [count,setCount]=useState(10);
  const [busy,setBusy]=useState('读取题库');
  const [problem,setProblem]=useState('');
  const [drawer,setDrawer]=useState(false);
  const [filter,setFilter]=useState('全部');
  const done=list.filter(x=>x.answer).sort((a,b)=>b.answered.localeCompare(a.answered));
  const todo=list.filter(x=>!x.answer);
  const locked=!!item?.answer;
  const same=done.filter(x=>x.answer.direction===x.result.signal).length;
  function display(data) {
    setItem(data);
    setForm(data?.answer||(data?draft(data.id):empty));
    setMemo(data?.memo||'');
    setDrawer(false);
  }
  async function task(title,fn) {
    setBusy(title); setProblem('');
    try {await fn();} catch(e){setProblem(errorText(e));setDrawer(false);}
    finally {setBusy('');}
  }
  async function load(id) {
    const {data}=await api.get(url+'/list',{params:{symbol}});
    setList(data);
    const next=id||data.find(x=>!x.answer)?.id;
    display(next?(await api.get(url+'/'+next)).data:null);
  }
  useEffect(()=>{
    let current=true;
    async function init(){
      try {
        const {data}=await api.get(url+'/list',{params:{symbol}});
        const next=data.find(x=>!x.answer);
        const first=next?(await api.get(url+'/'+next.id)).data:null;
        if(current){setList(data);display(first);}
      }catch(e){if(current)setProblem(errorText(e));}
      finally{if(current)setBusy('');}
    }
    init();
    return ()=>{current=false;};
  },[symbol]);
  function edit(patch) {
    const value={...form,...patch};
    setForm(value);
    try{localStorage.setItem(draftKey(item.id),JSON.stringify(value));}catch{ /* optional local draft */ }
  }
  function refresh(data) {
    display(data);
    setList(prev=>prev.map(x=>x.id===data.id?data:x));
  }
  async function generate() {
    const {data}=await api.post(url+'/generate',{symbol,count});
    await load();
    message.success('已加入 '+data.count+' 道新题');
  }
  async function submit() {
    const {data}=await api.post(url+'/'+item.id+'/answer',form);
    refresh(data);
    try{localStorage.removeItem(draftKey(item.id));}catch{ /* optional local draft */ }
  }
  async function save(){
    refresh((await api.put(url+'/'+item.id+'/memo',{memo})).data);
    message.success('复盘已保存');
  }
  async function exportAll(){
    const {data}=await api.get(url+'/export',{params:{symbol}});
    const link=document.createElement('a');
    link.href=URL.createObjectURL(new Blob([JSON.stringify({symbol,source:'天勤加权',exercises:data})],{type:'application/json'}));
    link.download=symbol+'-盲盘复盘-'+data.length+'.json';
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),10000);
  }
  const dirty=locked&&memo!==item.memo;
  const pos=todo.findIndex(x=>x.id===item?.id);
  const next=pos<0?todo[0]:todo.length>1?todo[(pos+1)%todo.length]:null;
  const go=id=>task('读取题目',async()=>{if(dirty)await save();await load(id);});
  const dist=item?item.hour.at(-1).High-item.hour.at(-1).Low:0;
  const bar=item?.hour.at(-1);
  const wick=dist?['上影 '+((bar.High-Math.max(bar.Open,bar.Close))*100/dist).toFixed(1)+'%',
    '下影 '+((Math.min(bar.Open,bar.Close)-bar.Low)*100/dist).toFixed(1)+'%'].join('　'):'无振幅';
  return <div className="blind-page">
    <div className="blind-row blind-between">
      <div><h2><AimOutlined/> 盲盘训练</h2><small>天勤加权 · 15 分钟合成 60 分钟 · 先判断，再看后 6 根</small></div>
      <div className="blind-row">
        <Select aria-label="品种" style={{width:164}} showSearch optionFilterProp="label" value={symbol} options={choices}
          disabled={!!busy||dirty} onChange={changeSymbol}/>
        <Select aria-label="出题数" value={count} onChange={setCount} options={[5,10,20,40].map(v=>({value:v,label:v+' 题'}))}/>
        <Button type="primary" disabled={!!busy||dirty} onClick={()=>task('拉取加权行情，生成不重复题目',generate)}>生成新题</Button>
        <Button icon={<HistoryOutlined/>} disabled={!!busy} onClick={()=>setDrawer(true)}>训练记录 {done.length}</Button>
      </div>
    </div>
    {problem&&<Alert type="error" showIcon message={problem} action={<Button onClick={()=>go(item?.id)}>重新读取</Button>}/>}
    <div className="blind-row blind-progress">
      <b>{symbol} 加权</b><span>待练 {todo.length}</span><span>已答 {done.length}</span>
      <span>与参考方向一致 {same} / {done.length}</span>
      <small>含等待，仅核对信号识别，不代表胜率</small>
      <Button type="link" icon={<DownloadOutlined/>} disabled={!done.length||!!busy||dirty} onClick={()=>task('导出记录',exportAll)}>导出本品种 JSON</Button>
    </div>
    <Spin spinning={!!busy} tip={busy}>
      {!item?<section className="blind-box blind-empty"><Empty description={done.length?'本品种已全部练完，可继续生成或回看记录':'选择品种，生成第一组加权行情题'}>
        <Button type="primary" disabled={!!busy} onClick={()=>task('正在生成题目，首次加载需要一点时间',generate)}>生成 {count} 题</Button></Empty></section>:
      <>
        <div className="blind-row blind-between">
          <div><Tag color={locked?'green':'blue'}>{locked?'已揭晓':'待判断'}</Tag>
            {locked?clock(item.at)+' · '+item.source:'仅显示决策时已收盘的数据'}&emsp;{wick}</div>
          <Button disabled={!next||!!busy} onClick={()=>go(next.id)}>{locked?'下一道未答题':'换一道'}</Button>
        </div>
        <div className="blind-pair">
          <CandlePanel item={item}/><CandlePanel item={item} daily/>
        </div>
        <section className="blind-box">
          <div className="blind-row"><strong>我的判断</strong>
            <Segmented disabled={locked} options={[{label:'做多',value:'多'},{label:'做空',value:'空'},{label:'等待',value:'等'}]}
              value={form.direction} onChange={direction=>edit({direction,stop:null,target:null})}/>
            {form.direction && form.direction!=='等'&&<>
              <Select disabled={locked} value={form.exit} options={['固定阻撑','反叉退出'].map(value=>({value,label:value}))} onChange={exit=>edit({exit,target:null})}/>
              <InputNumber disabled={locked} placeholder="止损价" aria-label="止损价" style={{width:125}} value={form.stop} onChange={stop=>edit({stop})}/>
              {form.exit==='固定阻撑'&&<InputNumber disabled={locked} placeholder="目标价" aria-label="目标价" style={{width:125}} value={form.target} onChange={target=>edit({target})}/>}
            </>}
            {!locked&&<small>以 60 分钟收盘价 {bar.Close} 为计划参考</small>}
          </div>
          <Input.TextArea readOnly={locked} value={form.reason} maxLength={1500} autoSize={{minRows:2,maxRows:6}}
            onChange={e=>edit({reason:e.target.value})} placeholder="关键位置在哪里？最近三根谁占优？什么情况证明我错了，或还缺什么才入场？"/>
          {!locked?<div className="blind-row blind-between"><small>提交后原判断不可改，可另写复盘。滚轮缩放图表。</small>
            <Button type="primary" disabled={!form.direction||!form.reason.trim()||!!busy} onClick={()=>task('保存判断',submit)}>锁定并揭晓</Button></div>:
          <>
            <div className="blind-result"><b>参考 · {item.reference.signal}</b>&emsp;{item.reference.reason}&emsp;·&emsp;平台容差 {item.tolerance} 点
              <div>下一根开 {item.result.entry}&emsp;后 6 根最高 {item.result.high}&emsp;最低 {item.result.low}&emsp;末收 {item.result.close}</div>
              <small>上方指标保持决策时点，日线不向前推进。区间高低不代表成交先后。</small></div>
            <Input.TextArea placeholder="复盘补记 · 执行哪里做对了？下次只改一件什么事？" value={memo} maxLength={2500}
              onChange={e=>setMemo(e.target.value)} autoSize={{minRows:2,maxRows:6}}/>
            <div className="blind-row"><Button type="primary" disabled={!dirty||!!busy} onClick={()=>task('保存复盘',save)}>保存补记</Button>
              {next&&<Button onClick={()=>go(next.id)} disabled={!!busy}>{dirty?'保存并继续':'继续训练'}</Button>}</div>
          </>}
        </section>
      </>}
    </Spin>
    <details><summary>题目怎么选，记录保存在哪里？</summary>
      <p>每题各看 72 根。日盘及凌晨仅看此前已收盘日线，晚间可见当天日线。均线 MA20 / 55 定方向，触及上根 MA20、55 或 144 后收回，或突破前四根平台后 12 根内回踩守住。焦煤平台宽度和回踩距离均为 2 点，其余品种按 20 根均波幅的 15% 试算。</p>
      <p>顺势影线至少 40%，过滤连续三根反向 MACD 放大。混入未通过条件的长影线。参考判断不包含仓位和盈亏比。已答记录及图表保存在本项目数据库，导出 JSON 可用于后续对话复盘。</p>
    </details>
    <Drawer open={drawer} title={symbol+' · 训练记录'} width={480} onClose={()=>setDrawer(false)}>
      <Segmented options={['全部','多','空','等','不一致']} value={filter} onChange={setFilter}/>
      {!done.length&&<Empty description="还没有提交的题目"/>}
      {done.filter(r=>filter==='全部'||(filter==='不一致'?r.answer.direction!==r.result.signal:r.answer.direction===filter)).map(r=>
        <button className="blind-history" key={r.id} onClick={()=>go(r.id)}>
          <small>{clock(r.at)} · 答题于 {clock(r.answered)}</small>
          <div><Tag color={r.answer.direction===r.result.signal?'green':'orange'}>我的判断 {r.answer.direction}</Tag>参考 {r.result.signal}&emsp;后 6 根末收 {r.result.close}</div>
          <div>{r.answer.reason}</div>{r.memo&&<small>补记 · {r.memo}</small>}
        </button>)}
    </Drawer>
  </div>;
}

export default function BlindTraining(){
  const [symbol,setSymbol]=useState(()=>localStorage.getItem('blind:symbol')||'JM');
  return <Practice key={symbol} symbol={symbol} changeSymbol={v=>{localStorage.setItem('blind:symbol',v);setSymbol(v);}}/>;
}
