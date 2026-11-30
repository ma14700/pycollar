import React, {useEffect, useState} from 'react';
import {Alert, Button, Card, Drawer, Empty, Skeleton, Table, Tag} from 'antd';
import {FormOutlined} from '@ant-design/icons';
import {Link} from 'react-router-dom';
import {AnalysisHero} from '../../components/AnalyticsUi';
import api from '../../utils/api';
import {noteNumber, ReplayNoteSnapshot} from './ReplayNote';

const pageSize=12;
const savedTime=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'short',timeStyle:'short'});

export default function BacktestNotesPage() {
    const [page,setPage]=useState(1);
    const [reload,setReload]=useState(0);
    const [list,setList]=useState({items:[],total:0});
    const [loading,setLoading]=useState(true);
    const [error,setError]=useState(false);
    const [noteId,setNoteId]=useState(null);
    const [detail,setDetail]=useState(null);
    const [detailError,setDetailError]=useState(false);
    const [detailReload,setDetailReload]=useState(0);

    useEffect(()=>{
        const controller=new AbortController();
        setLoading(true);
        setError(false);
        api.get('/api/backtest-notes',{params:{page},signal:controller.signal})
            .then(({data})=>{if (!controller.signal.aborted) setList(data);})
            .catch(()=>{if (!controller.signal.aborted) setError(true);})
            .finally(()=>{if (!controller.signal.aborted) setLoading(false);});
        return ()=>controller.abort();
    },[page,reload]);

    useEffect(()=>{
        if (!noteId) return;
        const controller=new AbortController();
        setDetailError(false);
        api.get(`/api/backtest-notes/${noteId}`,{signal:controller.signal})
            .then(({data})=>{if (!controller.signal.aborted) setDetail(data);})
            .catch(()=>{if (!controller.signal.aborted) setDetailError(true);});
        return ()=>controller.abort();
    },[noteId,detailReload]);

    const openNote=id=>{
        setDetail(null);
        setDetailError(false);
        setNoteId(id);
    };
    const columns=[
        {title:'回放时间',dataIndex:'candle_time',width:164},
        {title:'品种 / 周期',key:'symbol',width:155,render:(_,note)=><><strong>{note.symbol}</strong> <Tag>{note.period} 分钟</Tag></>},
        {title:'心得',dataIndex:'preview',render:text=><div className="replay-note-preview">{text}</div>},
        {title:'收盘',dataIndex:'close',width:94,align:'right',render:noteNumber},
        {title:'QK（点）',dataIndex:'qk',width:100,align:'right',render:noteNumber},
        {title:'保存时间',dataIndex:'created_at',width:154,render:value=>savedTime.format(new Date(value))},
        {title:'操作',key:'view',width:76,render:(_,note)=><Button type="link" size="small" onClick={()=>openNote(note.id)}
            aria-label={`查看心得 ${note.symbol} ${note.candle_time}`}>查看</Button>},
    ];

    return <div className="analysis-page backtest-notes-page">
        <AnalysisHero icon={<FormOutlined/>} title="回测心得" description="查看模拟回放时记录的交易想法和行情快照。"
            extra={<Link to="/simulated-market">前往模拟交易盘面</Link>}/>
        {error && <Alert showIcon type="error" message="回测心得加载失败" className="replay-note-error"
            action={<Button size="small" onClick={()=>setReload(value=>value+1)}>重试</Button>}/>}
        <Card className="analysis-card" title={`已保存心得（${list.total}）`}>
            <Table size="small" rowKey="id" columns={columns} dataSource={list.items} loading={loading} scroll={{x:920}}
                pagination={{current:page,pageSize,total:list.total,showSizeChanger:false,hideOnSinglePage:true,onChange:setPage}}
                locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={error?'暂时无法加载':'在行情回放中点击「回测想法」即可记录'}/>}}/>
        </Card>
        <Drawer title="回测心得详情" open={!!noteId} onClose={()=>setNoteId(null)} width="min(780px, 100vw)" destroyOnHidden>
            {detailError ? <Alert showIcon type="error" message="心得详情加载失败" action={<Button size="small"
                onClick={()=>setDetailReload(value=>value+1)}>重试</Button>}/> : detail ? <>
                <p className="replay-note-content">{detail.content}</p>
                <ReplayNoteSnapshot key={detail.id} snapshot={detail.snapshot} showChart/>
            </> : <Skeleton active/>}
        </Drawer>
    </div>;
}
