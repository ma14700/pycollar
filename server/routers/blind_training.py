from uuid import uuid4
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, defer
from sqlalchemy.exc import IntegrityError

from core.database import BlindExercise, archive_timestamp
from core.blind_training import generate
from core.tq_provider import tq_symbol
from dependencies import get_db

router = APIRouter(prefix='/api/blind')


class Batch(BaseModel):
    symbol: str = Field(pattern='^[A-Z]{1,3}$')
    count: int = Field(10, ge=1, le=40)


class Answer(BaseModel):
    direction: Literal['多', '空', '等']
    reason: str = Field(min_length=1, max_length=1500)
    exit: Literal['固定阻撑', '反叉退出']
    stop: float | None = Field(None, gt=0, allow_inf_nan=False)
    target: float | None = Field(None, gt=0, allow_inf_nan=False)


class Note(BaseModel):
    memo: str = Field(max_length=2500)


def record(x, detail=True):
    data = dict(id=x.id, symbol=x.symbol, answer=x.answer, memo=x.memo,
                answered=x.answered, created=x.created)
    if x.answered:
        data.update(at=x.at, result=x.result)
    if detail:
        data.update({k:v for k,v in x.snapshot.items()
                     if x.answered or k in ('source','hour','daily','version')})
    return data


def get(db, key):
    item = db.get(BlindExercise, key)
    if not item:
        raise HTTPException(404, '找不到这道题')
    return item


@router.post('/generate')
def create(batch: Batch, db: Session = Depends(get_db)):
    try:
        tq_symbol(batch.symbol+'0','weighted')
        used = {v for v, in db.query(BlindExercise.at).filter_by(symbol=batch.symbol)}
        db.rollback()  # no open read transaction while waiting for the market worker
        rows = generate(batch.symbol,batch.count,used)
        if not rows:
            raise HTTPException(422,'该品种暂无未练过且预热充分的样本，请换品种或稍后再试')
        for at,snapshot in rows:
            db.add(BlindExercise(id=str(uuid4()), symbol=batch.symbol, at=at, snapshot=snapshot))
        db.commit()
        return {'count':len(rows)}
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,'另一个窗口已生成相同题目，请刷新') from None
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    except ConnectionError:
        raise HTTPException(503,'天勤连接失败，请检查行情配置后重试') from None


@router.get('/list')
def listing(symbol: str, db: Session = Depends(get_db)):
    query = db.query(BlindExercise).options(defer(BlindExercise.snapshot)).filter_by(symbol=symbol)
    return [record(x, False) for x in query.order_by(BlindExercise.created, BlindExercise.id)]


@router.get('/export')
def export(symbol: str, db: Session = Depends(get_db)):
    query = db.query(BlindExercise).filter_by(symbol=symbol).filter(BlindExercise.answered.isnot(None))
    return [record(x) for x in query.order_by(BlindExercise.answered)]


@router.get('/{key}')
def read(key: str, db: Session = Depends(get_db)):
    return record(get(db,key))


@router.post('/{key}/answer')
def answer(key: str, form: Answer, db: Session = Depends(get_db)):
    x = get(db,key)
    if not form.reason.strip():
        raise HTTPException(422,'请写下判断理由')
    if x.answered:
        raise HTTPException(409,'答案已锁定，请刷新')
    q = x.snapshot
    close = q['hour'][-1]['Close']
    s = {'多':1,'空':-1,'等':0}[form.direction]
    if s and (not form.stop or (close-form.stop)*s<=0):
        raise HTTPException(422,'止损须在决策收盘价的亏损侧')
    if s and form.exit=='固定阻撑' and (not form.target or (form.target-close)*s<=0):
        raise HTTPException(422,'固定目标须在决策收盘价的盈利侧')
    future = q['future']
    result = dict(signal=q['reference']['signal'], entry=future[0]['Open'],
                  high=max(v['High'] for v in future),low=min(v['Low'] for v in future),
                  close=future[-1]['Close'])
    changed = db.query(BlindExercise).filter(BlindExercise.id==key,BlindExercise.answered.is_(None)).update(
        dict(answer=form.model_dump(),answered=archive_timestamp(),result=result),synchronize_session=False)
    if not changed:
        raise HTTPException(409,'答案已锁定，请刷新')
    db.commit()
    db.refresh(x)
    return record(x)


@router.put('/{key}/memo')
def memo(key: str, body: Note, db: Session = Depends(get_db)):
    x=get(db,key)
    if not x.answered:
        raise HTTPException(409,'请先提交判断')
    x.memo=body.memo
    db.commit()
    return record(x)
