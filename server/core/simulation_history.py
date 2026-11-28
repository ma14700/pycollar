"""Persist independently versioned snapshots of manual simulation sessions."""
import datetime
from sqlalchemy.dialects.sqlite import insert
from .database import SimulationRecord


def save_snapshot(db, record_id, revision, payload):
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    statement = insert(SimulationRecord).values(id=record_id, revision=revision, payload=payload,
                                                 created_at=now, updated_at=now)
    statement = statement.on_conflict_do_update(index_elements=['id'],
        set_={'revision':statement.excluded.revision, 'payload':statement.excluded.payload, 'updated_at':now},
        where=SimulationRecord.revision < statement.excluded.revision)
    db.execute(statement)
    db.commit()


def summarize(row, detail=False):
    data = row.payload
    orders = data['orders']
    closed = [order for order in orders
              if order['action'] in ('减多', '减空', '平多', '平空') and order.get('pnl') is not None]
    profits = [order['pnl'] for order in closed if order['pnl'] > 0]
    losses = [-order['pnl'] for order in closed if order['pnl'] < 0]
    position = data.get('position')
    unrealized = ((data['current_price'] - position['price']) * position['direction'] * position['size'] * data['multiplier']) if position else 0
    equity = data['balance'] + unrealized
    net = equity - data['initial_cash']
    avg_profit = sum(profits)/len(profits) if profits else None
    avg_loss = sum(losses)/len(losses) if losses else None
    result = {'id':row.id, 'created_at':row.created_at.isoformat()+'Z', 'updated_at':row.updated_at.isoformat()+'Z',
              'symbol':data['symbol'], 'data_provider':data['data_provider'], 'data_source':data.get('data_source','main'), 'start_date':data['start_date'],
              'period':data.get('period', '60'),
              'current_time':data['current_time'], 'initial_cash':data['initial_cash'], 'equity':equity,
              'realized_net':data['balance']-data['initial_cash'], 'unrealized':unrealized, 'net_profit':net,
              'return_pct':net/data['initial_cash']*100, 'closed_trades':len(closed), 'wins':len(profits),
              'losses':len(losses), 'flat':len(closed)-len(profits)-len(losses),
              'win_rate':len(profits)/len(closed)*100 if closed else None,
              'profit_loss_ratio':avg_profit/avg_loss if avg_profit is not None and avg_loss else None,
              'has_position':bool(position), 'order_count':len(orders)}
    if detail:
        result['snapshot'] = data
    return result
