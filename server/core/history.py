"""Lightweight saved-backtest summaries, separate from full result payloads."""
from .database import BacktestRecord
from sqlalchemy import String, case, cast, func, or_

SUMMARY_FIELDS = ('id', 'timestamp', 'symbol', 'period', 'strategy_name', 'final_value',
                  'return_rate', 'net_profit', 'max_drawdown', 'win_rate', 'total_trades', 'initial_cash')


def summary_query(db):
    return db.query(*(getattr(BacktestRecord, field) for field in SUMMARY_FIELDS)).filter(
        BacktestRecord.detail_data.isnot(None))


def summary(row):
    return {field: getattr(row, field) for field in SUMMARY_FIELDS}


def history_page(db, cursor=None, limit=200):
    query = summary_query(db)
    if cursor is not None:
        query = query.filter(BacktestRecord.id < cursor)
    rows = query.order_by(BacktestRecord.id.desc()).limit(limit + 1).all()
    more = len(rows) > limit
    items = [summary(row) for row in rows[:limit]]
    return {'items': items, 'has_more': more,
            'next_cursor': items[-1]['id'] if more else None}


def archive_page(db, *, page=1, limit=10, query='', symbol=None, strategy=None, outcome=None,
                 start=None, end=None, sort='savedAt', direction='desc', charts=True,
                 alias_symbols=(), alias_strategies=()):
    record = BacktestRecord
    base = summary_query(db)
    selected = base
    cash = func.coalesce(record.initial_cash, record.final_value - record.net_profit)
    rate = case((cash > 0, func.coalesce(record.net_profit * 100.0 / cash, record.return_rate)), else_=record.return_rate)
    pnl = func.coalesce(record.net_profit, rate)
    if query.strip():
        query = query.strip()
        matches = [cast(record.id, String).contains(query, autoescape=True),
                   record.symbol.icontains(query, autoescape=True), record.strategy_name.icontains(query, autoescape=True)]
        matches.extend(func.upper(record.symbol).op('GLOB')(alias.upper() + '[0-9]*')
                       for alias in alias_symbols if alias.isascii() and alias.isalpha())
        if alias_symbols:
            matches.append(func.upper(record.symbol).in_([alias.upper() for alias in alias_symbols]))
        if alias_strategies:
            matches.append(record.strategy_name.in_(alias_strategies))
        selected = selected.filter(or_(*matches))
    if symbol:
        selected = selected.filter(record.symbol == symbol)
    if strategy:
        selected = selected.filter(record.strategy_name == strategy)
    if outcome in ('profit', 'loss', 'flat'):
        selected = selected.filter({'profit': pnl > 0, 'loss': pnl < 0, 'flat': pnl == 0}[outcome])
    saved_day = func.date(record.timestamp)
    if start:
        selected = selected.filter(saved_day >= start)
    if end:
        selected = selected.filter(saved_day <= end)
    order = {'savedAt': record.timestamp, 'returnPct': rate, 'netProfit': record.net_profit,
             'drawdownPct': record.max_drawdown}[sort]
    ordered = order.asc() if direction == 'asc' else order.desc()
    items = selected.order_by(ordered.nulls_last(), record.id.desc()).offset((page - 1) * limit).limit(limit).all()
    if not charts:
        return {'items': [summary(row) for row in items], 'total': selected.count()}
    count, symbols_count, known, profitable, average = selected.with_entities(
        func.count(), func.count(func.distinct(record.symbol)), func.count(pnl),
        func.coalesce(func.sum(case((pnl > 0, 1), else_=0)), 0), func.avg(rate)).one()
    top = selected.filter(rate.isnot(None)).order_by(rate.desc(), record.id.desc()).limit(12).all()
    risks = selected.filter(rate.isnot(None), record.max_drawdown.isnot(None)).order_by(record.id.desc()).limit(200).all()
    return {'items': [summary(row) for row in items], 'total': count, 'archive_total': base.count(),
            'stats': {'count': count, 'symbols': symbols_count, 'known': known, 'profitable': profitable,
                      'profitablePct': profitable * 100 / known if known else None, 'averageReturn': average},
            'ranking': [summary(row) for row in top], 'risk_sample': [summary(row) for row in risks],
            'symbols': [value for (value,) in base.with_entities(record.symbol).distinct().order_by(record.symbol) if value],
            'strategies': [value for (value,) in base.with_entities(record.strategy_name).distinct().order_by(record.strategy_name) if value]}
