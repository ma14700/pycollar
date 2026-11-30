import React, {memo, useMemo} from 'react';
import {Card, Table, Tag, Typography} from 'antd';
import {simulationActionLabel} from '../../utils/simulatedTrading';
import {color, money} from './replayFormat';

const entryActions = new Set(['开多','开空','加多','加空']);
const entryColumns = [
    {title:'成交时间',dataIndex:'date',width:140},
    {title:'操作',dataIndex:'action',width:56,
        render:action=><Tag color={action.endsWith('多')?'red':'green'}>{action}</Tag>},
    {title:'成交点位',dataIndex:'price',align:'right',
        render:price=><strong className="sim-entry-price">{price.toLocaleString('zh-CN',{maximumFractionDigits:20})}</strong>},
    {title:'手数',dataIndex:'size',align:'right',width:50},
];

export const SimulationEntryLedger=memo(function SimulationEntryLedger({orders}) {
    const entries=useMemo(()=>orders.flatMap((order,index)=>entryActions.has(order.action)
        ? [{...order,sequence:orders.length-index}] : []),[orders]);

    return <section className="sim-entry-ledger" aria-labelledby="sim-entry-ledger-title">
        <div className="sim-entry-heading">
            <h3 id="sim-entry-ledger-title">开仓点位记录</h3>
            <Typography.Text type="secondary">{entries.length} 笔</Typography.Text>
        </div>
        {entries.length>0 ? <Table size="small" rowKey="sequence" columns={entryColumns} dataSource={entries}
            pagination={{pageSize:6,hideOnSinglePage:true,showSizeChanger:false}} scroll={{x:320}}/> :
            <div className="sim-entry-empty">本次模拟暂无开仓成交</div>}
    </section>;
});

const fillColumns=[{title:'时间',dataIndex:'date',width:165},{title:'操作',dataIndex:'action',width:100,render:(action,order)=><Tag color={order.stopPrice!=null?'orange':action.includes('多')?'red':'green'}>{simulationActionLabel(order)}</Tag>},
        {title:'成交价',dataIndex:'price',width:100},{title:'手数',dataIndex:'size',width:70},{title:'手续费',dataIndex:'fee',width:100,render:money},
        {title:'本次净盈亏',dataIndex:'pnl',width:120,render:v=>v==null?'—':<span style={{color:color(v)}}>{money(v)}</span>}];

export const SimulationFillLedger=memo(function SimulationFillLedger({orders}) {
    return <Card className="sim-card" title="模拟成交记录" extra={`${orders.length} 笔`}><Table rowKey={(_,index)=>index} columns={fillColumns} dataSource={orders} pagination={{pageSize:8,hideOnSinglePage:true}} scroll={{x:650}} locale={{emptyText:'暂无模拟成交'}}/></Card>;
});
