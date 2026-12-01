import React, {memo} from 'react';
import {Alert, Button, Card, Col, DatePicker, Form, InputNumber, Row, Select, Typography} from 'antd';
import {PlayCircleOutlined} from '@ant-design/icons';
import dayjs from 'dayjs';
import DataProviderSelect from '../../components/DataProviderSelect';
import ContractMonthLabel from '../../components/ContractMonthLabel';
import {filterContractMonthOptions} from '../../utils/contractBacktest';
import { DEFAULT_INITIAL_CASH } from '../../utils/tradingDefaults';

export default memo(function SimulationSetup({
    form,start,changeMode,changeContract,symbols,contracts,mode,only159Contracts,contractsLoading,
    contractError,setContractReload,contractRange,sessionPeriod,replayPeriod,loading,saving,provider,
}) {
    return (
        <Card className="sim-card" title="模拟设置">
            <Form form={form} layout="vertical" onFinish={start} initialValues={{data_provider:'tqsdk',data_source_mode:'contract',period:'60',start_date:dayjs().subtract(30,'day'),initial_cash:DEFAULT_INITIAL_CASH,margin_rate:10,fee:10,synthesize_60:false}}>
                <Row gutter={[16,0]}>
                    <Col xs={24} md={12} xl={8}><DataProviderSelect form={form} contractOnly={!!contractRange}/></Col>
                    <Col xs={24} md={8} xl={4}><Form.Item name="symbol" label="交易品种" rules={[{required:true,message:'请选择品种'}]}><Select showSearch optionFilterProp="label" options={symbols.map(x=>({value:x.code,label:x.name}))}/></Form.Item></Col>
                    <Col xs={24} md={8} xl={4}><Form.Item name="data_source_mode" label="合约类型"><Select onChange={changeMode} options={[{value:'contract',label:'具体合约（可选）'},{value:'weighted',label:'加权指数'},{value:'main',label:'主力连续'}]}/></Form.Item></Col>
                    {mode==='contract' && <Col xs={24} md={8} xl={4}>
                        <Form.Item name="contract_month" htmlFor={null} label={<ContractMonthLabel label="具体合约（可选）"/>}
                            extra={contractError && <span>{contractError} <Button type="link" size="small" onClick={()=>setContractReload(value=>value+1)}>重试</Button></span>}>
                            <Select aria-label="具体合约（可选）" allowClear showSearch optionFilterProp="label" placeholder="未选择时使用主力连续"
                                loading={contractsLoading} options={filterContractMonthOptions(contracts,only159Contracts)}
                                notFoundContent={contractsLoading?'正在加载合约…':contractError?'合约加载失败':'暂无可用合约'}
                                onChange={changeContract}/>
                        </Form.Item>
                    </Col>}
                    <Col xs={24} md={8} xl={4}><Form.Item name="start_date" label="模拟开始日期" rules={[{required:true,message:'请选择开始日期'}]} extra={contractRange ? `默认 ${contractRange.start_date}，结束 ${contractRange.end_date}；开始日期可调整` : undefined}><DatePicker style={{width:'100%'}} disabledDate={date=>!!contractRange && date && date.isAfter(dayjs(contractRange.end_date),'day')}/></Form.Item></Col>
                    <Col xs={24} md={8} xl={4}><Form.Item name="initial_cash" label="初始资金（元）" rules={[{required:true,type:'number',min:1}]}><InputNumber min={1} style={{width:'100%'}}/></Form.Item></Col>
                    <Col xs={12} md={8} xl={3}><Form.Item name="margin_rate" label="保证金率（%）" rules={[{required:true,type:'number',min:0.01,max:100}]}><InputNumber min={0.01} max={100} style={{width:'100%'}}/></Form.Item></Col>
                    <Col xs={12} md={8} xl={3}><Form.Item name="fee" label="单边手续费（元/手）" rules={[{required:true,type:'number',min:0}]}><InputNumber min={0} style={{width:'100%'}}/></Form.Item></Col>
                    <Col xs={24} md={8} xl={6}><Form.Item name="period" label="回放周期"
                        extra={sessionPeriod && replayPeriod!==sessionPeriod ? '点击「加载行情并开始」开启新周期的模拟' : undefined}>
                        <Select options={[{value:'60',label:'60 分钟模式'},{value:'5',label:'5 分钟模式'}]}/>
                    </Form.Item></Col>
                    <Col xs={24} md={12} xl={8} className="sim-start"><Button type="primary" size="large" htmlType="submit" loading={loading} disabled={saving} icon={<PlayCircleOutlined/>}>加载行情并开始</Button></Col>
                </Row>
                {mode==='weighted' && provider==='akshare' && <Alert type="warning" showIcon message="新浪来源暂不支持模拟加权指数，请选择天勤或掘金" style={{marginBottom:12}}/>}
            </Form>
            <Typography.Text type="secondary">按所选行情供应商的已完成 K 线回放；调整设置后请重新加载。开始日期之前的行情用于指标预热。选择具体合约时默认使用合约回测开始日期，可自行调整。</Typography.Text>
        </Card>
    );
});
