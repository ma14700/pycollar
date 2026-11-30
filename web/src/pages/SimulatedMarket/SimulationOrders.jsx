import React, {memo, useId, useRef} from 'react';
import {Alert, Button, InputNumber, Popover, Tag, Typography} from 'antd';
import {CloseOutlined} from '@ant-design/icons';
import {addPosition, closePosition, MAX_POSITION_LOTS, openPosition, simulationActionLabel} from '../../utils/simulatedTrading';
import {money} from './replayFormat';

const focusQuickOrder = node => node?.focus({preventScroll:true});

export function SimulationActionPopover({label,title,open,onOpenChange,type,disabled,children}) {
    const id=useId();
    const trigger=useRef(null);
    const close=()=>{
        onOpenChange(false);
        trigger.current?.focus();
    };
    return <Popover trigger="click" placement="bottomRight" open={open} onOpenChange={onOpenChange} destroyOnHidden
        content={<section id={id} className="sim-quick-order" role="dialog" aria-label={title} tabIndex={-1}
            ref={focusQuickOrder} onKeyDown={event=>{
                if (event.key==='Escape') {
                    event.stopPropagation();
                    close();
                }
            }}>
            <div className="sim-quick-order-heading"><strong>{title}</strong>
                <Button type="text" size="small" icon={<CloseOutlined/>} aria-label={`关闭${title}`} onClick={close}/>
            </div>
            <div className="sim-quick-order-body">{children}</div>
        </section>}>
        <Button ref={trigger} type={type} disabled={disabled} aria-haspopup="dialog" aria-expanded={open}
            aria-controls={open?id:undefined}>{label}</Button>
    </Popover>;
}

export const SimulationTradeButtons=memo(function SimulationTradeButtons({position,lots,reviewing,executeOrder,compact=false}) {
    const validLots=Number.isInteger(lots) && lots>=1 && lots<=MAX_POSITION_LOTS;
    return <>
        <div className="sim-order-buttons">
            {position ? <>
                <Button type="primary" danger={position.direction===1} className={position.direction===-1?'sim-short':undefined}
                    disabled={reviewing || !validLots || lots+position.size>MAX_POSITION_LOTS}
                    onClick={()=>executeOrder(addPosition,{size:lots})}>{position.direction===1?'加多':'加空'}</Button>
                <Button disabled={reviewing || !validLots || lots>position.size} onClick={()=>executeOrder(closePosition,{size:lots})}>减仓</Button>
            </> : <>
                <Button type="primary" danger disabled={reviewing || !validLots} onClick={()=>executeOrder(openPosition,{direction:1,size:lots})}>开多</Button>
                <Button type="primary" className="sim-short" disabled={reviewing || !validLots} onClick={()=>executeOrder(openPosition,{direction:-1,size:lots})}>开空</Button>
            </>}
        </div>
        {position && <>
            {!compact && validLots && lots>position.size && <Typography.Text type="secondary">本次最多可减 {position.size} 手。</Typography.Text>}
            <Button block={!compact} size={compact?'middle':'large'} disabled={reviewing} onClick={()=>executeOrder(closePosition)}>全部平仓</Button>
        </>}
    </>;
});

export const SimulationStopControls=memo(function SimulationStopControls({position,reviewing,stopDraft,setStopDraft,stopLotsDraft,setStopLotsDraft,changeStop,compact=false}) {
    const id=useId();
    const stopPriceId=`${id}-stop-price`, stopLotsId=`${id}-stop-lots`;
    const activeStop=position.stopPrice ?? null;
    const activeStopLots=position.stopLots ?? null;
    const stopUnchanged=stopDraft===activeStop && stopLotsDraft===activeStopLots;
    return <section className="sim-stop" aria-label="止损单设置">
        <div className="sim-stop-heading">{!compact && <strong>止损单设置</strong>}
            <Tag color={activeStop==null?'default':'orange'}>{activeStop==null?'未设置':`生效中 ${activeStop} · ${activeStopLots==null?'全部':`${activeStopLots} 手`}`}</Tag>
        </div>
        <div className="sim-stop-fields">
            <div><label htmlFor={stopPriceId}>止损价</label>
                <InputNumber id={stopPriceId} min={0} value={stopDraft} onChange={setStopDraft}
                    disabled={reviewing} placeholder="输入价格"/></div>
            <div><label htmlFor={stopLotsId}>止损手数</label>
                <InputNumber id={stopLotsId} min={1} max={Number.MAX_SAFE_INTEGER} precision={0} value={stopLotsDraft}
                    onChange={setStopLotsDraft} disabled={reviewing} placeholder="全部"/></div>
        </div>
        <div className="sim-stop-controls">
            <Button disabled={reviewing || stopDraft==null || stopUnchanged} onClick={()=>changeStop(stopDraft,stopLotsDraft)}>{activeStop==null?'设置止损':'更新止损'}</Button>
            {activeStop!=null && <Button type="link" size="small" disabled={reviewing} onClick={()=>changeStop(null)}>撤销止损</Button>}
        </div>
        <small>止损价须{position.direction===1?'低于':'高于'}当前收盘价，下一根 K 线起生效。手数留空或超过当时持仓时全平，成交后撤销该止损单。</small>
        <small>{position.direction===1?'做多时，开盘价低于止损价':'做空时，开盘价高于止损价'}，按开盘价成交。开盘等于止损价，或盘中触及时，按止损价成交。</small>
    </section>;
});

export const SimulationOrderControls=memo(function SimulationOrderControls({
    price, date, multiplier, marginRate, available, reviewing, position, stopFilled,
    lots, setLots, executeOrder, stopControlProps,
}) {
    const lotsId=useId();
    return <>
        <div className="sim-order-price"><span>{reviewing?'交易进度收盘价':'当前收盘价'}</span><strong>{money(price)}</strong><small>{date}</small></div>
        {reviewing && <Alert type="info" showIcon message="回到最新回放位置后可继续下单"/>}
        <div className="sim-order-row"><span>合约乘数</span><b>{multiplier} 元 / 点 / 手</b></div>
        <div className="sim-order-row"><span>保证金率</span><b>{marginRate*100}%</b></div>
        <div className="sim-order-row"><span>当前持仓</span><b>{position?`${position.direction===1?'多':'空'} ${position.size} 手`:'空仓'}</b></div>
        {position && <div className="sim-order-row"><span>持仓均价</span><b>{money(position.price)}</b></div>}
        {stopFilled && <Alert type="warning" showIcon message={`${simulationActionLabel(stopFilled)}已成交`}
            description={`${stopFilled.price===stopFilled.stopPrice?'按止损价成交':'按开盘价成交'} · 成交价 ${money(stopFilled.price)} · 止损价 ${money(stopFilled.stopPrice)} · ${stopFilled.size} 手`}/>}
        <div className="sim-lots">
            <label htmlFor={lotsId}>{position?'加减仓手数':'开仓手数'}</label>
            <InputNumber id={lotsId} min={1} max={MAX_POSITION_LOTS} precision={0} value={lots} onChange={setLots} disabled={reviewing} style={{width:120}}/>
        </div>
        <SimulationTradeButtons position={position} lots={lots} reviewing={reviewing} executeOrder={executeOrder}/>
        {position && <SimulationStopControls {...stopControlProps}/>}
        <p className="sim-order-note">手动下单按当前 K 线收盘价成交。加仓更新持仓均价，减仓结算所选手数并分摊开仓手续费。</p>
        {available<0&&<Alert type="warning" showIcon message="可用资金为负" description="当前模拟不自动强平，请自行处理持仓。"/>}
    </>;
});
