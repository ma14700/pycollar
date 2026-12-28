import {useState} from 'react';
import {Alert, Button, Modal, Popconfirm, Space, message} from 'antd';
import api from '../utils/api';

const url='/api/holding-sync';
const options={headers:{'X-Holdings-Sync':'1'},timeout:10000};

function preview(label,items){
  return <div>
    <strong>{label}（{items.length} 笔）</strong>
    {items.map(p=><div key={p.id}>{p.symbol} · {p.side===1?'多':'空'} {p.lots} 手 · {p.price} · {p.entry_time} · {p.strategy} · {p.provider}{p.reentered?' · 重入':''}</div>)}
  </div>;
}

export default function HoldingSync({list,disabled,restore}){
  const [snapshot,setSnapshot]=useState(null);
  const [busy,setBusy]=useState(false);
  async function run(write){
    setBusy(true);
    try{
      if(write){
        const holdings=list.map(({id,symbol,side,lots,price,entry_time,strategy,provider,tick,reentered})=>
          ({id,symbol,side,lots,price,entry_time,strategy,provider,tick,reentered}));
        const {data}=await api.put(url,{...snapshot,holdings},options);
        setSnapshot(data);
        message.success('已保存到项目，需提交并推送才能在家拉取',6);
      }else setSnapshot((await api.get(url,options)).data);
    }catch(error){
      const detail=error.response?.data?.detail;
      message.error(typeof detail==='string'?detail:'同步失败，请核对持仓字段和本机服务');
    }finally{setBusy(false)}
  }
  function load(){
    try{
      restore(snapshot.holdings.map(p=>({...p,product:p.symbol.slice(0,-4)+'0',month:p.symbol.slice(-4)})));
      setSnapshot(null);
      message.success('已恢复项目持仓，可点全部更新刷新行情');
    }catch{message.error('无法保存本地记录，请检查浏览器存储空间或刷新页面')}
  }
  return <>
    <Button disabled={disabled} loading={busy} onClick={()=>run(false)}>持仓同步</Button>
    <Modal title="持仓同步" open={!!snapshot} onCancel={()=>!busy&&setSnapshot(null)} footer={null} width={610}>
      {snapshot&&<Space direction="vertical" size="middle" style={{width:'100%'}}>
        <Alert type="warning" showIcon message="项目文件为明文，推送到公开 GitHub 后任何人都能看到历史记录。"
          description="保存只写入 sync/holdings.json。提交并推送后，另一台电脑执行 git pull，再从项目恢复。"/>
        {preview('本机浏览器',list)}
        {preview(snapshot.saved_at?'项目文件 · '+new Date(snapshot.saved_at).toLocaleString():'尚无项目文件',snapshot.holdings)}
        <Space wrap>
          <Popconfirm title={'用本机 '+list.length+' 笔覆盖项目文件？'} onConfirm={()=>run(true)} okText="确认保存" cancelText="取消">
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
