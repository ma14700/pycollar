import test from 'node:test';
import assert from 'node:assert/strict';
import {accountView,addPosition,applyStopLoss,closePosition,newAccount,openPosition,positionAtTime,unrealizedPnl,updatePositionStop} from '../src/utils/simulatedTrading.js';

test('long position marks to market and nets both sides of fees',()=>{
    const a=openPosition(newAccount(10000),{direction:1,price:100,size:2,multiplier:10,marginRate:.1,fee:5,date:'a'});
    assert.deepEqual(accountView(a,110,10,.1),{unrealized:200,equity:10190,margin:220,available:9970});
    const b=closePosition(a,{price:110,multiplier:10,fee:5,date:'b'});
    assert.equal(b.balance,10180);assert.equal(b.position,null);assert.equal(b.orders[0].pnl,180);
});

test('adding and reducing keep weighted cost, allocate entry fees and reconcile the ledger',()=>{
    const terms={multiplier:10,marginRate:.1,fee:5};
    const opened=openPosition(newAccount(10000),{...terms,direction:1,price:100,size:2,date:'open'});
    const added=addPosition(opened,{...terms,price:110,size:2,date:'add'});
    assert.deepEqual(added.position,{direction:1,price:105,size:4,date:'open',entryFee:20});
    assert.equal(added.orders[0].action,'加多');
    assert.equal(accountView(added,110,10,.1).equity,10180);

    const reduced=closePosition(added,{...terms,price:115,size:1,date:'reduce'});
    assert.equal(reduced.orders[0].action,'减多');
    assert.equal(reduced.orders[0].pnl,90);
    assert.deepEqual(reduced.position,{direction:1,price:105,size:3,date:'open',entryFee:15});
    assert.deepEqual(accountView(reduced,115,10,.1),{unrealized:300,equity:10375,margin:345,available:10030});
    assert.throws(()=>closePosition(reduced,{...terms,price:115,size:4}),/不能超过/);

    const closed=closePosition(reduced,{...terms,price:95,date:'close'});
    assert.equal(closed.orders[0].action,'平多');
    assert.equal(closed.position,null);
    assert.equal(closed.orders[0].pnl,-330);
    assert.equal(closed.balance,9760);
    assert.equal(closed.balance-10000,closed.orders.reduce((sum,order)=>sum+(order.pnl??0),0));
});

test('short adds and reductions follow short direction, and adds use marked available funds',()=>{
    const terms={multiplier:10,marginRate:.1,fee:0};
    const opened=openPosition(newAccount(1000),{...terms,direction:-1,price:100,size:2});
    const added=addPosition(opened,{...terms,price:110,size:2});
    assert.equal(added.position.price,105);
    assert.equal(added.orders[0].action,'加空');
    const reduced=closePosition(added,{...terms,price:95,size:1});
    assert.equal(reduced.orders[0].action,'减空');
    assert.equal(reduced.orders[0].pnl,100);
    assert.equal(closePosition(reduced,{...terms,price:105,size:3}).position,null);
    assert.throws(()=>addPosition(added,{...terms,price:125,size:2}),/可用资金不足/);
});
test('short profit, losses and funds checks follow direction and contract size',()=>{
    const a=openPosition(newAccount(1000),{direction:-1,price:100,size:1,multiplier:10,marginRate:.1,fee:0,date:'a'});
    assert.equal(accountView(a,90,10,.1).unrealized,100);
    assert.equal(closePosition(a,{price:120,multiplier:10,fee:0,date:'b'}).balance,800);
    assert.throws(()=>openPosition(a,{direction:1,price:100,size:1,multiplier:10,marginRate:.1,fee:0}),/先平/);
    assert.throws(()=>openPosition(newAccount(99),{direction:1,price:100,size:1,multiplier:10,marginRate:.1,fee:0}),/不足/);
    assert.throws(()=>closePosition(newAccount(1000),{price:100,multiplier:10,fee:0}),/没有持仓/);
});

test('a long stop waits for the low to touch its price and closes the remaining lots at the stop',()=>{
    const terms={multiplier:10,marginRate:.1,fee:5};
    const opened=openPosition(newAccount(10000),{...terms,direction:1,price:100,size:2,date:'open'});
    assert.throws(()=>updatePositionStop(opened,100,100),/低于/);
    assert.throws(()=>updatePositionStop(opened,0,100),/大于 0/);
    const armed=updatePositionStop(opened,95,100);
    const added=addPosition(armed,{...terms,price:106,size:1,date:'add'});
    const reduced=closePosition(added,{...terms,price:108,size:1,date:'reduce'});
    assert.equal(reduced.position.stopPrice,95);
    assert.equal(applyStopLoss(reduced,[100,110,96,112],terms),reduced);

    const filled=applyStopLoss(reduced,[100,105,95,108],{...terms,date:'touch'});
    assert.equal(filled.position,null);
    assert.deepEqual(filled.orders[0],{date:'touch',action:'平多',price:95,size:2,fee:10,pnl:-160,stopPrice:95});
    assert.equal(applyStopLoss(filled,[90,91,89,92],terms),filled);
});

test('long and short stops fill at the opening price across a gap and can be replaced or cancelled',()=>{
    const terms={multiplier:10,marginRate:.1,fee:0};
    const long=openPosition(newAccount(10000),{...terms,direction:1,price:100,size:1});
    const short=openPosition(newAccount(10000),{...terms,direction:-1,price:100,size:1});
    assert.throws(()=>updatePositionStop(short,99,100),/高于/);
    const longStop=updatePositionStop(long,95,100);
    assert.equal(applyStopLoss(longStop,[92,105,90,109],terms).orders[0].price,92);
    assert.equal(applyStopLoss(longStop,[95,101,95,104],terms).orders[0].price,95);
    const shortStop=updatePositionStop(updatePositionStop(short,108,100),105,100);
    assert.equal(applyStopLoss(shortStop,[98,96,94,104],terms),shortStop);
    assert.equal(applyStopLoss(shortStop,[100,96,94,105],terms).orders[0].price,105);
    assert.equal(applyStopLoss(shortStop,[108,96,94,110],terms).orders[0].price,108);
    assert.equal(applyStopLoss(shortStop,[105,101,99,105],terms).orders[0].price,105);
    const cancelled=updatePositionStop(shortStop,null,100);
    assert.equal(applyStopLoss(cancelled,[108,110,100,111],terms),cancelled);
});

test('a partial stop closes the configured lots once and leaves the rest open',()=>{
    const terms={multiplier:10,marginRate:.1,fee:5};
    const opened=openPosition(newAccount(10000),{...terms,direction:1,price:100,size:3,date:'open'});
    assert.throws(()=>updatePositionStop(opened,95,100,0),/正整数/);
    assert.throws(()=>updatePositionStop(opened,95,100,1.5),/正整数/);
    const armed=updatePositionStop(opened,95,100,2);
    const updated=updatePositionStop(armed,95,100,1);
    const filled=applyStopLoss(updated,[100,102,95,104],{...terms,date:'touch'});
    assert.equal(filled.position.size,2);
    assert.equal(filled.position.entryFee,10);
    assert.equal(filled.position.stopPrice,null);
    assert.equal(filled.position.stopLots,null);
    assert.deepEqual(filled.orders[0],{date:'touch',action:'减多',price:95,size:1,fee:5,pnl:-60,stopPrice:95});
    assert.equal(applyStopLoss(filled,[92,88,87,94],terms),filled);
});

test('stop lots are capped at the position size at trigger time',()=>{
    const terms={multiplier:10,marginRate:.1,fee:0};
    const opened=openPosition(newAccount(10000),{...terms,direction:-1,price:100,size:4,date:'open'});
    const armed=updatePositionStop(opened,105,100,3);
    const reduced=closePosition(armed,{...terms,price:99,size:2,date:'reduce'});
    assert.equal(reduced.position.stopLots,3);
    const filled=applyStopLoss(reduced,[108,102,101,110],{...terms,date:'gap'});
    assert.equal(filled.position,null);
    assert.deepEqual(filled.orders[0],{date:'gap',action:'平空',price:108,size:2,fee:0,pnl:-160,stopPrice:105});
});

test('review values reflect fills as of the viewed bar, including same-bar fills and stops',()=>{
    const terms={multiplier:10,marginRate:.1,fee:5};
    const opened=openPosition(newAccount(10000),{...terms,direction:1,price:100,size:2,date:'2026-11-26 09:00:00'});
    const added=addPosition(opened,{...terms,price:110,size:2,date:'2026-11-26 10:00:00'});
    const reduced=closePosition(added,{...terms,price:110,size:1,date:'2026-11-26 10:00:00'});
    const armed=updatePositionStop(reduced,95,110);
    const stopped=applyStopLoss(armed,[94,100,90,100],{...terms,date:'2026-11-26 11:00:00'});
    const latest=openPosition(stopped,{...terms,direction:-1,price:115,size:1,date:'2026-11-26 13:30:00'});
    const {orders}=latest;
    assert.equal(positionAtTime(orders,'2026-11-25 22:00:00'),null);
    assert.deepEqual(positionAtTime(orders,'2026-11-26 09:00:00'),{direction:1,price:100,size:2});
    const earlier=positionAtTime(orders,'2026-11-26 10:00:00');
    assert.deepEqual(earlier,{direction:1,price:105,size:3});
    assert.equal(unrealizedPnl(earlier,110,terms.multiplier),150);
    assert.equal(positionAtTime(orders,'2026-11-26 11:00:00'),null);
    assert.equal(unrealizedPnl(positionAtTime(orders,'2026-11-26 14:30:00'),120,terms.multiplier),-50);
    assert.equal(latest.position.direction,-1);
    assert.equal(orders.length,5);
});
