// Manual replay accounting; prices and capital are fictitious, never broker orders.
export const MAX_POSITION_LOTS = 1000000;

export function unrealizedPnl(position, price, multiplier) {
    return position ? (price - position.price) * position.direction * position.size * multiplier : 0;
}

export function accountView(account, price, multiplier, marginRate) {
    const position = account.position;
    const unrealized = unrealizedPnl(position,price,multiplier);
    const equity = account.balance + unrealized;
    const margin = position ? price * position.size * multiplier * marginRate : 0;
    return {unrealized,equity,margin,available:equity-margin};
}

function averageEntryPrice(position, price, size) {
    return position.price + (price - position.price) * (size / (position.size + size));
}

export function positionAtTime(orders, time) {
    let position = null;
    // The ledger stores the most recent fill first, including fills on the same bar.
    for (let index=orders.length-1;index>=0;index--) {
        const {date,action,price,size}=orders[index];
        if (date>time) break;
        switch (action[0]) {
            case '开':
                position={direction:action==='开多'?1:-1,price,size};
                break;
            case '加':
                position={...position,price:averageEntryPrice(position,price,size),size:position.size+size};
                break;
            case '减':
                position={...position,size:position.size-size};
                break;
            case '平':
                position=null;
                break;
        }
    }
    return position;
}
export function openPosition(account, {direction,price,size,multiplier,marginRate,fee,date}) {
    if (account.position) throw new Error('请先平掉当前持仓');
    return increasePosition(account, {direction,price,size,multiplier,marginRate,fee,date});
}

export function addPosition(account, order) {
    if (!account.position) throw new Error('请先开仓');
    return increasePosition(account, {...order, direction:account.position.direction});
}

function validateFill({price,multiplier,fee,size}) {
    if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(multiplier) || multiplier <= 0 ||
        !Number.isFinite(fee) || fee < 0 || !Number.isInteger(size) || size < 1 || size > MAX_POSITION_LOTS) {
        throw new Error('订单参数无效，请输入有效的手数');
    }
}

function increasePosition(account, order) {
    validateFill(order);
    const {direction,price,size,multiplier,marginRate,fee,date} = order;
    if (![1,-1].includes(direction) || !Number.isFinite(marginRate) || marginRate <= 0 || marginRate > 1) {
        throw new Error('订单参数无效');
    }
    const previous = account.position;
    const totalSize = (previous?.size ?? 0) + size;
    if (totalSize > MAX_POSITION_LOTS) throw new Error('加仓后手数超过持仓上限');
    const commission = fee * size;
    const required = price * size * multiplier * marginRate + commission;
    if (accountView(account, price, multiplier, marginRate).available < required) {
        throw new Error('可用资金不足以支付保证金和手续费');
    }
    const averagePrice = previous ? averageEntryPrice(previous,price,size) : price;
    const position = {
        ...previous, direction, price:averagePrice, size:totalSize, date:previous?.date ?? date,
        entryFee:(previous?.entryFee ?? 0) + commission,
    };
    const action = (previous ? '加' : '开') + (direction === 1 ? '多' : '空');
    return {...account, balance:account.balance - commission, position,
        orders:[{date,action,price,size,fee:commission,pnl:null}, ...account.orders]};
}

export function closePosition(account, order) {
    const previous = account.position;
    if (!previous) throw new Error('当前没有持仓');
    const {price,multiplier,fee,date,stopPrice,size = previous.size} = order;
    validateFill({price,multiplier,fee,size});
    if (size > previous.size) throw new Error('减仓手数不能超过当前持仓');
    const remaining = previous.size - size;
    const commission = fee * size;
    const allocatedFee = previous.entryFee * (size / previous.size);
    const gross = (price - previous.price) * previous.direction * size * multiplier;
    const position = remaining ? {...previous, size:remaining, entryFee:previous.entryFee - allocatedFee} : null;
    const action = (remaining ? '减' : '平') + (previous.direction === 1 ? '多' : '空');
    const fill = {date,action,price,size,fee:commission,pnl:gross - allocatedFee - commission};
    if (stopPrice != null) fill.stopPrice = stopPrice;
    return {...account, balance:account.balance + gross - commission, position,
        orders:[fill, ...account.orders]};
}

export function updatePositionStop(account, stopPrice, currentPrice, stopLots = null) {
    const position = account.position;
    if (!position) throw new Error('请先开仓');
    if (stopPrice !== null &&
        (!Number.isFinite(stopPrice) || stopPrice <= 0 || (currentPrice - stopPrice) * position.direction <= 0)) {
        throw new Error(position.direction === 1 ? '多单止损价必须大于 0，并低于当前收盘价' : '空单止损价必须高于当前收盘价');
    }
    if (stopLots !== null && (!Number.isSafeInteger(stopLots) || stopLots < 1)) {
        throw new Error('止损手数必须为正整数');
    }
    if ((position.stopPrice ?? null) === stopPrice && (position.stopLots ?? null) === stopLots) return account;
    return {...account,position:{...position,stopPrice,stopLots}};
}

export function applyStopLoss(account, [open,,low,high], terms) {
    const position = account.position;
    const stopPrice = position?.stopPrice;
    if (stopPrice == null) return account;
    const long = position.direction === 1;
    const crossedAtOpen = long ? open < stopPrice : open > stopPrice;
    const touchedStop = long ? low <= stopPrice : high >= stopPrice;
    if (!crossedAtOpen && !touchedStop) return account;
    const price = crossedAtOpen ? open : stopPrice;
    const size = Math.min(position.stopLots ?? position.size, position.size);
    const filled = closePosition(account,{...terms,price,stopPrice,size});
    return filled.position ? updatePositionStop(filled,null,price) : filled;
}

export function simulationActionLabel(order) {
    return order.stopPrice == null ? order.action : `止损${order.action}`;
}
export function newAccount(balance) {
    if (!Number.isFinite(balance) || balance <= 0) throw new Error('初始资金必须大于0');
    return {balance,position:null,orders:[]};
}
