"""Persist independent, named position-watch simulations in quant.db."""
from sqlalchemy.dialects.sqlite import insert
from fastapi import HTTPException
from .database import PracticeBook, PracticeTrade
from .position_watch import watch_position


def open_book(db, name):
    name = name.strip()
    if not name or len(name) > 80:
        raise HTTPException(400, '请输入 1 至 80 个字符的记录名称')
    db.execute(insert(PracticeBook).values(name=name).on_conflict_do_nothing(index_elements=['name']))
    db.commit()
    return db.query(PracticeBook).filter_by(name=name).one()


def simulate(entry):
    try:
        result = watch_position(**entry, local_only=True)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    end = result['exit']['price'] if result['exit'] else result['last']
    pnl = (end-entry['price'])*entry['side']*entry['lots']*result['multiplier']
    result.pop('bars', None)
    return dict(outcome=result, pnl=round(pnl, 2))


def append_trade(db, book_id, request_id, entry):
    if not db.get(PracticeBook, book_id):
        raise HTTPException(404, '练习记录不存在')
    existing = db.query(PracticeTrade).filter_by(request_id=request_id).first()
    if not existing:
        values = simulate(entry)
        db.execute(insert(PracticeTrade).values(book_id=book_id, request_id=request_id,
                   entry=entry, **values).on_conflict_do_nothing(index_elements=['request_id']))
        db.commit()
        existing = db.query(PracticeTrade).filter_by(request_id=request_id).one()
    if existing.book_id != book_id or existing.entry != entry:
        raise HTTPException(409, '本次开仓编号已被使用，请核对记录')
    return existing


def refresh_trade(db, book_id, trade_id):
    row = db.query(PracticeTrade).filter_by(book_id=book_id, id=trade_id).first()
    if not row:
        raise HTTPException(404, '找不到该笔练习')
    if not row.outcome['exit']:
        values = simulate(row.entry)
        if values['outcome']['updated'] < row.outcome['updated']:
            raise HTTPException(409, '缓存行情早于已保存的进度，请先刷新合约行情')
        row.outcome, row.pnl = values['outcome'], values['pnl']
        db.commit()
        db.refresh(row)
    return row


def trade_data(row):
    return dict(id=row.id, book_id=row.book_id, created_at=row.created_at,
                entry=row.entry, outcome=row.outcome, pnl=row.pnl)
