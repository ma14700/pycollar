import React, {useEffect, useCallback, useRef, useState} from 'react';
import {Alert, Button, Card, Col, Empty, Input, Popconfirm, Row, Select, Skeleton, Space, Table, Tag, Typography, message} from 'antd';
import {ArrowLeftOutlined, BarChartOutlined, CheckCircleOutlined, DeleteOutlined, EyeOutlined, HistoryOutlined, ReloadOutlined, TrophyOutlined} from '@ant-design/icons';
import {Link, useOutlet, useParams} from 'react-router-dom';
import api from '../../utils/api.js';
import {AnalysisHero, AnalysisStat, AnalysisChart} from '../../components/AnalyticsUi';
import {simulationActionLabel} from '../../utils/simulatedTrading';
import './SimulationHistory.css';

const number = value => Number.isFinite(value) ? value.toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}) : '—';
const pct = value => Number.isFinite(value) ? `${value>0?'+':''}${number(value)}%` : '—';
const valueColor = value => value>0?'#d9505e':value<0?'#20a087':'#64748b';
const emptyStats={trades:0,wins:0,losses:0,flat:0,realized:0,unrealized:0,winRate:null};
const labels={tqsdk:'天勤',gm:'掘金',tdx:'通达信',akshare:'新浪'};
const savedTime = value => value ? new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}) : '—';
const contractType = row => row.data_source==='weighted'?'加权指数':/\d{4}$/.test(row.symbol)?'具体合约':'主力连续';

export default function SimulationHistoryPage(){
    const outlet=useOutlet(), showList=!outlet;
    const [result,setResult]=useState(null), [loading,setLoading]=useState(true), [error,setError]=useState('');
    const [query,setQuery]=useState(''), [provider,setProvider]=useState('all'), [position,setPosition]=useState('all');
    const [page,setPage]=useState(1), [pageSize,setPageSize]=useState(10), [sort,setSort]=useState({});
    const request=useRef(null);
    const [reloadTick,setReloadTick]=useState(0);
    const load=useCallback(async()=>{
        if (!showList) return;
        request.current?.abort();
        const controller=new AbortController(); request.current=controller;
        setLoading(true);setError('');
        try {
            const {data}=await api.get('/api/simulation-records',{signal:controller.signal,
                params:{page,limit:pageSize,query,provider:provider==='all'?undefined:provider,
                    position:position==='all'?undefined:position==='open',...sort}});
            if (controller.signal.aborted) return;
            const lastPage=Math.max(1,Math.ceil(data.total/pageSize));
            if (page>lastPage) {setPage(lastPage);return;}
            setResult(data);
        } catch {
            if (!controller.signal.aborted) setError('模拟记录加载失败，请检查后端连接。');
        } finally { if (!controller.signal.aborted) setLoading(false); }
    },[showList,page,pageSize,query,provider,position,sort]);
    useEffect(()=>{
        const timer=setTimeout(load,160);
        return ()=>{clearTimeout(timer);request.current?.abort();};
    },[load,reloadTick]);
    const remove=async id=>{try{await api.delete(`/api/simulation-records/${id}`);message.success('模拟记录已删除');setReloadTick(tick=>tick+1);}catch{message.error('删除失败，请重试。');}};
    if (outlet) return outlet;
    const records=result?.items || [];
    const stats=result?.stats || emptyStats;
    const ranked=[...(result?.ranking || [])].reverse();
    const rankOption={tooltip:{trigger:'axis',axisPointer:{type:'shadow'},valueFormatter:value=>pct(value)},grid:{left:120,right:65,top:15,bottom:35},
        xAxis:{type:'value',axisLabel:{formatter:'{value}%'},splitLine:{lineStyle:{color:'#edf1f7'}}},yAxis:{type:'category',data:ranked.map(x=>`${x.symbol} · ${x.id.slice(0,6)}`),axisLabel:{color:'#64748b'}},
        series:[{type:'bar',barMaxWidth:20,data:ranked.map(x=>({value:+x.return_pct.toFixed(2),itemStyle:{color:valueColor(x.return_pct),borderRadius:4}})),label:{show:true,position:'right',formatter:'{c}%'}}]};
    const outcomeOption={tooltip:{trigger:'item'},legend:{bottom:0},series:[{type:'pie',radius:['57%','76%'],center:['50%','44%'],label:{formatter:'{b}: {c}'},data:[{name:'盈利',value:stats.wins,itemStyle:{color:'#e96b75'}},{name:'亏损',value:stats.losses,itemStyle:{color:'#40aa92'}},{name:'平盘',value:stats.flat,itemStyle:{color:'#aebbd0'}}]}]};
    const columns=[{title:'模拟记录',key:'symbol',width:220,fixed:'left',rowScope:'row',render:(_,row)=><><Link to={row.id}>{row.symbol}</Link><div className="sim-history-muted">{labels[row.data_provider]||row.data_provider} · {row.period || '60'}分钟 · {contractType(row)} · {row.id.slice(0,8)}</div></>},
        {title:'收益率',dataIndex:'return_pct',width:105,sorter:true,sortOrder:sort.sort==='return_pct'?(sort.direction==='asc'?'ascend':'descend'):null,render:v=><b style={{color:valueColor(v)}}>{pct(v)}</b>},
        {title:'账户盈亏',dataIndex:'net_profit',width:125,sorter:true,sortOrder:sort.sort==='net_profit'?(sort.direction==='asc'?'ascend':'descend'):null,render:v=><span style={{color:valueColor(v)}}>{number(v)}</span>},
        {title:'已平仓胜率',dataIndex:'win_rate',width:125,sorter:true,sortOrder:sort.sort==='win_rate'?(sort.direction==='asc'?'ascend':'descend'):null,render:v=>v==null?'—':`${number(v)}%`},
        {title:'成交笔数',dataIndex:'order_count',width:100,sorter:true,sortOrder:sort.sort==='order_count'?(sort.direction==='asc'?'ascend':'descend'):null},
        {title:'平仓交易',dataIndex:'closed_trades',width:100,sorter:true,sortOrder:sort.sort==='closed_trades'?(sort.direction==='asc'?'ascend':'descend'):null},
        {title:'持仓状态',dataIndex:'has_position',width:100,render:v=><Tag color={v?'processing':'default'}>{v?'持仓中':'空仓'}</Tag>},
        {title:'回放至',dataIndex:'current_time',width:165,sorter:true,sortOrder:sort.sort==='current_time'?(sort.direction==='asc'?'ascend':'descend'):null},
        {title:'保存时间',dataIndex:'updated_at',width:175,sorter:true,sortOrder:sort.sort==='updated_at'?(sort.direction==='asc'?'ascend':'descend'):null,render:savedTime},
        {title:'操作',key:'action',fixed:'right',width:120,render:(_,row)=><Space><Link to={row.id}><EyeOutlined/> 详情</Link><Popconfirm title="删除这条模拟记录？" description="删除后无法恢复。" onConfirm={()=>remove(row.id)} okText="删除" cancelText="取消"><Button type="text" size="small" danger icon={<DeleteOutlined/>} aria-label={`删除 ${row.symbol} 模拟记录`}/></Popconfirm></Space>}];
    return <div className="simulation-history">
        <AnalysisHero icon={<HistoryOutlined/>} eyebrow="SIMULATION HISTORY" title="模拟记录" description="回顾每次手动模拟，比较收益与已完成交易的胜率。" extra={<Button icon={<ReloadOutlined/>} onClick={load} loading={loading}>刷新记录</Button>}/>
        {error&&<Alert type="error" showIcon message={error} action={<Button size="small" onClick={load}>重试</Button>}/>}
        <Row gutter={[16,16]}><Col xs={12} lg={6}><AnalysisStat title="模拟次数" value={result?.total ?? 0} detail="当前筛选范围内的记录" icon={<HistoryOutlined/>}/></Col>
            <Col xs={12} lg={6}><AnalysisStat title="已平仓交易" value={stats.trades} detail={`盈利 ${stats.wins} · 亏损 ${stats.losses} · 平盘 ${stats.flat}`} icon={<CheckCircleOutlined/>} color="#258c7a"/></Col>
            <Col xs={12} lg={6}><AnalysisStat title="整体交易胜率" value={stats.winRate==null?'—':`${number(stats.winRate)}%`} detail="盈利平仓次数 ÷ 全部平仓次数" icon={<TrophyOutlined/>} color="#d69239"/></Col>
            <Col xs={12} lg={6}><AnalysisStat title="已实现盈亏合计" value={number(stats.realized)} detail={`含已付手续费 · 未实现 ${number(stats.unrealized)}`} icon={<BarChartOutlined/>} color={valueColor(stats.realized)}/></Col></Row>
        <Card className="analysis-card"><div className="simulation-filters"><Input.Search allowClear placeholder="搜索品种或合约，如 JM2701" value={query} maxLength={100} onChange={e=>{setQuery(e.target.value);setPage(1);}} style={{width:260}}/>
            <Select aria-label="按数据源筛选" value={provider} onChange={value=>{setProvider(value);setPage(1);}} style={{width:155}} options={[{value:'all',label:'全部数据源'},...Object.entries(labels).map(([value,label])=>({value,label}))]}/>
            <Select aria-label="按持仓状态筛选" value={position} onChange={value=>{setPosition(value);setPage(1);}} style={{width:140}} options={[{value:'all',label:'全部持仓状态'},{value:'open',label:'持仓中'},{value:'flat',label:'空仓'}]}/><span>共 {result?.total ?? 0} 条</span></div></Card>
        <Card className="analysis-card" title="模拟记录列表">
            <Table rowKey="id" sticky dataSource={records} columns={columns} loading={loading} scroll={{x:1290}} pagination={{current:page,pageSize,total:result?.total||0,showSizeChanger:true,showTotal:n=>`共 ${n} 条`}}
                onChange={(pagination,_,sorter,extra)=>{
                    if (extra.action==='sort') { setSort(sorter.order?{sort:sorter.field,direction:sorter.order==='ascend'?'asc':'desc'}:{});setPage(1); }
                    if (extra.action==='paginate') { setPage(pagination.pageSize===pageSize?pagination.current:1);setPageSize(pagination.pageSize); }
                }}
                locale={{emptyText:<Empty description={query || provider!=='all' || position!=='all'?'没有符合筛选条件的记录':'暂无模拟记录。在模拟交易盘面点击「记录模拟」后，记录会显示在这里。'}/>}}/>
        </Card>
        <Row gutter={[16,16]}><Col xs={24} lg={15}><AnalysisChart title="模拟收益率排行" subtitle="每次模拟独立计算" option={rankOption} hasData={ranked.length>0} height={270}/></Col>
            <Col xs={24} lg={9}><AnalysisChart title="平仓结果分布" subtitle="按交易次数汇总，平盘计入胜率分母" option={outcomeOption} hasData={stats.trades>0} height={270}/></Col></Row>
    </div>;
}

const orderColumns=[{title:'K线时间',dataIndex:'date',width:165},{title:'操作',dataIndex:'action',width:100,render:(action,order)=><Tag color={order.stopPrice!=null?'orange':action.includes('多')?'red':'green'}>{simulationActionLabel(order)}</Tag>},
    {title:'成交价',dataIndex:'price',width:100,render:number},{title:'止损价',dataIndex:'stopPrice',width:100,render:number},
    {title:'手数',dataIndex:'size',width:75},{title:'手续费',dataIndex:'fee',width:110,render:number},
    {title:'平仓净盈亏',dataIndex:'pnl',width:140,render:v=>v==null?'—':<span style={{color:valueColor(v)}}>{number(v)}</span>}];

export function SimulationHistoryDetailPage(){
    const {recordId}=useParams();
    const [result,setResult]=useState(null), [attempt,setAttempt]=useState(0);
    useEffect(()=>{
        const controller=new AbortController();
        api.get(`/api/simulation-records/${recordId}`,{signal:controller.signal})
            .then(({data})=>setResult({recordId,attempt,detail:data}))
            .catch(error=>{
                if (!controller.signal.aborted) {
                    setResult({recordId,attempt,error:error.response?.status===404?'模拟记录不存在或已删除。':'读取模拟记录失败，请重试。'});
                }
            });
        return ()=>controller.abort();
    },[recordId,attempt]);
    const current=result?.recordId===recordId && result.attempt===attempt ? result : null;
    const detail=current?.detail;
    const detailOrders=detail?.snapshot.orders||[];
    const savedPosition=detail?.snapshot.position;
    const savedStop=savedPosition?.stopPrice!=null ?
        ` 待触发止损价 ${number(savedPosition.stopPrice)}，止损手数 ${savedPosition.stopLots==null?'全部':`${savedPosition.stopLots} 手`}。` : '';
    let cumulative=0;
    const pnlPoints=[...detailOrders].reverse().filter(order=>Number.isFinite(order.pnl)).map(order=>{
        cumulative+=order.pnl;
        return [order.date,+cumulative.toFixed(2)];
    });
    const pnlOption={tooltip:{trigger:'axis'},grid:{left:60,right:30,top:20,bottom:40},xAxis:{type:'category',data:pnlPoints.map(x=>x[0]),axisLabel:{hideOverlap:true}},yAxis:{type:'value',scale:true,splitLine:{lineStyle:{color:'#edf1f7'}}},
        series:[{type:'line',data:pnlPoints.map(x=>x[1]),smooth:false,symbol:'circle',lineStyle:{color:'#6381e7'},areaStyle:{color:'rgba(99,129,231,.12)'}}]};
    return <div className="simulation-history" ref={scrollHistoryTop}>
        <AnalysisHero icon={<HistoryOutlined/>} eyebrow="SIMULATION HISTORY" title={detail?`${detail.symbol} · 模拟详情`:'模拟详情'}
            description={detail?`${detail.start_date} ～ ${detail.current_time}`:undefined}
            extra={<Space wrap>
                {detail && <Link to={{pathname:'/simulated-market',search:`?${new URLSearchParams({resume:detail.id})}`}}>继续模拟</Link>}
                <Link className="simulation-list-link" to="/simulation-history"><ArrowLeftOutlined/> 返回模拟记录</Link>
            </Space>}/>
        {!current && <Card className="analysis-card"><Skeleton active/></Card>}
        {current?.error && <Alert type="error" showIcon message={current.error} action={<Button size="small" onClick={()=>setAttempt(value=>value+1)}>重试</Button>}/>}
        {detail&&<div className="simulation-detail"><Space wrap><Tag color="blue">{labels[detail.data_provider]||detail.data_provider}</Tag><Tag>{detail.period || '60'}分钟{detail.snapshot.synthesize_60?' · 合成':''}</Tag><Tag>{contractType(detail)}</Tag><Tag color={detail.has_position?'processing':'default'}>{detail.has_position?'持仓中':'空仓'}</Tag><Typography.Text type="secondary">保存于 {savedTime(detail.updated_at)}</Typography.Text></Space>
                <Row gutter={[12,12]}><Col xs={12} md={6}><Card size="small"><div className="sim-history-muted">账户权益</div><b>{number(detail.equity)}</b></Card></Col><Col xs={12} md={6}><Card size="small"><div className="sim-history-muted">已平仓胜率</div><b>{detail.win_rate==null?'—':`${number(detail.win_rate)}%`}</b></Card></Col><Col xs={12} md={6}><Card size="small"><div className="sim-history-muted">平仓交易数</div><b>{detail.closed_trades}</b></Card></Col><Col xs={12} md={6}><Card size="small"><div className="sim-history-muted">盈亏比</div><b>{detail.profit_loss_ratio==null?'—':`${number(detail.profit_loss_ratio)} : 1`}</b></Card></Col></Row>
                <Alert type="info" showIcon message="模拟设置与持仓" description={`初始资金 ${number(detail.initial_cash)} 元，合约乘数 ${detail.snapshot.multiplier}，保证金率 ${number(detail.snapshot.margin_rate*100)}%，单边手续费 ${number(detail.snapshot.fee)} 元/手。${savedPosition?` 当前持仓 ${savedPosition.direction===1?'多':'空'} ${savedPosition.size} 手，持仓均价 ${number(savedPosition.price)}，浮动盈亏 ${number(detail.unrealized)} 元。`:''}${savedStop}`}/>
                <AnalysisChart title="累计平仓净盈亏" subtitle="每次减仓或全部平仓计为一笔平仓成交，净盈亏含手续费" option={pnlOption} hasData={pnlPoints.length>0} height={240}/>
                <Card className="analysis-card" title="成交明细" extra={`${detail.order_count} 笔`}><Table rowKey={(_,index)=>index} columns={orderColumns} dataSource={detailOrders} size="small" pagination={{pageSize:8,hideOnSinglePage:true}} scroll={{x:790}} locale={{emptyText:'保存时暂无模拟成交'}}/></Card>
        </div>}
    </div>;
}

function scrollHistoryTop(page) {
    page?.parentElement?.scrollTo({top:0});
}
