"""Persist independently versioned snapshots of manual simulation sessions."""
import datetime
import json
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy import select, text, update
from .database import SimulationRecord


class SnapshotConflict(ValueError):
    pass


def save_snapshot(db, record_id, revision, payload):
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    summary = snapshot_summary(payload)
    if revision == 1:
        statement = insert(SimulationRecord).values(
            id=record_id, revision=revision, payload=payload, summary=summary, created_at=now, updated_at=now).on_conflict_do_nothing()
    else:
        # A stale save must not recreate a record deleted by another tab.
        statement = update(SimulationRecord).where(SimulationRecord.id == record_id,
            SimulationRecord.revision == revision - 1).values(revision=revision, payload=payload, summary=summary, updated_at=now)
    if db.execute(statement).rowcount == 1:
        db.commit()
        return
    current = db.execute(select(SimulationRecord.revision, SimulationRecord.payload)
                         .where(SimulationRecord.id == record_id)).one_or_none()
    db.rollback()
    if current is None or current.revision != revision or current.payload != payload:
        raise SnapshotConflict('这条模拟记录已被更新或删除。本次进度仍在，可以另存为新记录。')


def snapshot_summary(data):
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
    return {'symbol':data['symbol'], 'data_provider':data['data_provider'], 'data_source':data.get('data_source','main'), 'start_date':data['start_date'],
              'period':data.get('period', '60'),
              'current_time':data['current_time'], 'initial_cash':data['initial_cash'], 'equity':equity,
              'realized_net':data['balance']-data['initial_cash'], 'unrealized':unrealized, 'net_profit':net,
              'return_pct':net/data['initial_cash']*100, 'closed_trades':len(closed), 'wins':len(profits),
              'losses':len(losses), 'flat':len(closed)-len(profits)-len(losses),
              'win_rate':len(profits)/len(closed)*100 if closed else None,
              'profit_loss_ratio':avg_profit/avg_loss if avg_profit is not None and avg_loss else None,
              'has_position':bool(position), 'order_count':len(orders)}


def summarize(row, detail=False):
    result = {**row.summary, 'id':row.id, 'created_at':row.created_at.isoformat()+'Z',
              'updated_at':row.updated_at.isoformat()+'Z'}
    if detail:
        result['snapshot'] = row.payload
    return result


def simulation_page(db, *, page=1, limit=10, query='', provider=None, position=None,
                    sort='updated_at', direction='desc'):
    fields = ('symbol data_provider current_time realized_net unrealized net_profit return_pct '
              'has_position order_count closed_trades wins losses flat win_rate').split()
    projection = ', '.join(f"json_extract(summary, '$.{field}') AS {field}" for field in fields)
    cte = f"""
    WITH records AS (
        SELECT id, created_at, updated_at, summary, {projection} FROM simulation_records
    ), results AS MATERIALIZED (
        SELECT * FROM records WHERE (:query = '' OR instr(lower(symbol), lower(:query)) > 0)
          AND (:provider IS NULL OR data_provider = :provider)
          AND (:position IS NULL OR has_position = :position)
    ), stats AS (
        SELECT count(*) AS total, coalesce(sum(closed_trades), 0) AS trades,
            coalesce(sum(wins), 0) AS wins, coalesce(sum(losses), 0) AS losses,
            coalesce(sum(flat), 0) AS flat, coalesce(sum(realized_net), 0) AS realized,
            coalesce(sum(unrealized), 0) AS unrealized
        FROM results
    )
    """
    columns = {'return_pct', 'net_profit', 'win_rate', 'order_count', 'closed_trades', 'current_time', 'updated_at'}
    order = sort if sort in columns else 'updated_at'
    ordering = 'ASC' if direction == 'asc' else 'DESC'
    params = {'query':query.strip(), 'provider':provider, 'position':position,
              'limit':limit, 'offset':(page - 1) * limit}
    def row_json(fields):
        return 'json_object(' + ','.join(f"'{field}',{field}" for field in fields.split()) + ')'

    stat_json = row_json('total trades wins losses flat realized unrealized')
    rank_json = row_json('id symbol return_pct')
    sql = cte + f"""
        SELECT 'item', summary, id, created_at, updated_at FROM (
            SELECT * FROM results ORDER BY {order} {ordering} NULLS LAST, id DESC LIMIT :limit OFFSET :offset)
        UNION ALL SELECT 'stats', {stat_json}, NULL, NULL, NULL FROM stats
        UNION ALL SELECT 'rank', {rank_json}, NULL, NULL, NULL FROM (
            SELECT id, symbol, return_pct FROM results ORDER BY return_pct DESC, id DESC LIMIT 10)
    """
    items, ranking, stats = [], [], {}
    for group, payload, record_id, created, updated in db.execute(text(sql), params):
        data = json.loads(payload)
        if group == 'item':
            data.update(id=record_id, created_at=created.replace(' ', 'T')+'Z', updated_at=updated.replace(' ', 'T')+'Z')
            items.append(data)
        elif group == 'rank':
            ranking.append(data)
        else:
            stats = data
    stats['winRate'] = stats['wins'] * 100 / stats['trades'] if stats['trades'] else None
    return {'items':items, 'total':stats['total'], 'stats':stats, 'ranking':ranking}
