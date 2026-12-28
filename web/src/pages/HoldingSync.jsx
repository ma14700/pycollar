import {useCallback,useEffect,useRef,useState} from 'react';
import {GithubOutlined} from '@ant-design/icons';
import {storage,baseKey,fields,fingerprint,syncAction} from '../utils/holdingSync';
import {Alert, Button, Modal, Popconfirm, Space, message} from 'antd';
import api from '../utils/api';

const url='/api/holding-sync';
const options={headers:{'X-Holdings-Sync':'1'},timeout:10000};

function preview(label,items){
  return <div>
    <strong>{label}（{items.length} 笔）</strong>
    {items.map(p=><div key={p.id}>{p.symbol} · {p.side===1?'多':'空'} {p.lots} 手 · {p.price} · {p.entry_time} · {p.strategy} · {p.provider}{p.reentered?' · 重入':''}{p.entry_reason&&<div style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>开仓理由 · {p.entry_reason}</div>}</div>)}
  </div>;
}

export default function HoldingSync({list,disabled,restore}){
  const [snapshot,setSnapshot]=useState(null);
  const [busy,setBusy]=useState(false);
  const latest=useRef();
  latest.current={list,restore,disabled};
  function remember(data){
    localStorage.setItem(baseKey,fingerprint(data.holdings));
  }
  const apply=useCallback(data=>{
    latest.current.restore(data.holdings.map(p=>({...p,product:p.symbol.slice(0,-4)+'0',month:p.symbol.slice(-4)})));
    remember(data);
  },[]);
  function action(data){
    const raw=localStorage.getItem(storage);
    if(JSON.stringify(JSON.parse(raw)||[])!==JSON.stringify(latest.current.list))
      throw new Error('其他页面已更改持仓，请刷新页面');
    return syncAction(latest.current.list,data,localStorage.getItem(baseKey),raw===null);
  }
  useEffect(()=>{
    const controller=new AbortController();
    api.get(url,{...options,signal:controller.signal}).then(({data})=>{
      if(controller.signal.aborted)return;
      const next=action(data);
      if(next==='same')remember(data);
      if(next==='restore'&&!latest.current.disabled){
        apply(data);
        message.success('已载入项目持仓 '+data.holdings.length+' 笔');
      }
      if(next==='conflict')message.warning('本机与项目持仓不同，已保留本机记录，请打开持仓同步核对',6);
    }).catch(()=>{if(!controller.signal.aborted)message.warning('未能自动核对项目持仓，已保留本机记录')});
    return ()=>controller.abort();
  },[apply]);
  async function run(mode){
    setBusy(true);
    try{
      const project=snapshot||(await api.get(url,options)).data;
      const next=action(project);
      if(list!==latest.current.list)throw new Error('本机持仓已变化，请重新同步');
      const payload={...project,holdings:fields(list)};
      if(mode==='github'){
        if(!snapshot&&(['conflict','restore'].includes(next)||(!list.length&&project.holdings.length))){
          setSnapshot(project);
          message.warning('请先核对两边记录，再确认是否覆盖 GitHub');
          return;
        }
        const {data}=await api.post(url+'/github',payload,{...options,timeout:90000});
        remember(data.snapshot);
        setSnapshot(null);
        if(fingerprint(latest.current.list)!==fingerprint(data.snapshot.holdings)){
          message.warning('已同步点击时的持仓，后续修改请再同步一次',6);
          return;
        }
        message.success((data.pushed?'已推送到 GitHub':'与 GitHub 一致')+' · '+list.length+' 笔 · '+data.commit,6);
      }else if(mode==='save'){
        const {data}=await api.put(url,payload,options);
        remember(data);
        setSnapshot(data);
        message.success('已保存到项目，点击同步到 GitHub 即可推送',6);
      }else setSnapshot(project);
    }catch(error){
      const detail=error.response?.data?.detail;
      message.error(typeof detail==='string'?detail:error.isAxiosError?'同步未确认，请核对项目状态后重试':error.message,7);
    }finally{setBusy(false)}
  }
  function load(){
    try{
      apply(snapshot);
      setSnapshot(null);
      message.success('已恢复项目持仓，可点全部更新刷新行情');
    }catch{message.error('无法保存本地记录，请检查浏览器存储空间或刷新页面')}
  }
  return <>
    <Button disabled={disabled||busy} onClick={()=>run('preview')}>持仓同步</Button>
    <Button icon={<GithubOutlined/>} title="公开推送本机模拟持仓，仅提交 sync/holdings.json"
      disabled={disabled} loading={busy} onClick={()=>run(list.some(p=>p.entry_reason)?'preview':'github')}>同步到 GitHub</Button>
    <Modal title="持仓同步" open={!!snapshot} onCancel={()=>!busy&&setSnapshot(null)} footer={null} width={610}>
      {snapshot&&<Space direction="vertical" size="middle" style={{width:'100%'}}>
        <Alert type="warning" showIcon message="项目文件为明文，推送到公开 GitHub 后任何人都能看到历史记录。"
          description="同步只提交持仓文件。另一台电脑 git pull 后重新进入持仓模式即可载入。本机另有修改时请手动核对。"/>
        {preview('本机浏览器',list)}
        {preview(snapshot.saved_at?'项目文件 · '+new Date(snapshot.saved_at).toLocaleString():'尚无项目文件',snapshot.holdings)}
        <Space wrap>
          <Popconfirm title={'用本机 '+list.length+' 笔覆盖项目并公开推送（包括开仓理由）？'} onConfirm={()=>run('github')} okText="确认推送" cancelText="取消">
            <Button disabled={busy} icon={<GithubOutlined/>}>同步到 GitHub</Button>
          </Popconfirm>
          <Popconfirm title={'用本机 '+list.length+' 笔覆盖项目文件？'} onConfirm={()=>run('save')} okText="确认保存" cancelText="取消">
            <Button disabled={busy||(!list.length&&!snapshot.saved_at)}>保存到项目</Button>
          </Popconfirm>
          <Popconfirm title={'用项目 '+snapshot.holdings.length+' 笔替换本机持仓？'} description="替换前会在本机备份原记录。"
            onConfirm={load} okText="确认恢复" cancelText="取消">
            <Button type="primary" disabled={busy||!snapshot.saved_at}>从项目恢复</Button>
          </Popconfirm>
        </Space>
      </Space>}
    </Modal>
  </>;
}
