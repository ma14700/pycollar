"""Saved notes with a fixed snapshot of the simulated market."""
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.dialects.sqlite import insert

from .database import BacktestNote


Price = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Number = Annotated[float, Field(allow_inf_nan=False)]


class NoteCandle(BaseModel):
    date: str = Field(pattern=r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')
    ohlc: tuple[Price, Price, Price, Price]


class NoteIndicators(BaseModel):
    ma20: Number | None = None
    ma55: Number | None = None
    ma144: Number | None = None
    dkx: Number | None = None
    madkx: Number | None = None
    dif: Number | None = None
    dea: Number | None = None
    macd: Number | None = None
    qk: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    qk_count: int = Field(ge=1, le=50)


class NotePosition(BaseModel):
    direction: Literal[1, -1]
    size: int = Field(ge=1)
    price: Price
    stop_price: Price | None = None
    unrealized: Number


class NoteSnapshot(BaseModel):
    symbol: str = Field(pattern=r'^[A-Za-z]+(?:0|\d{3,4})$', max_length=24)
    period: Literal['5', '60']
    data_provider: Literal['akshare', 'tqsdk', 'gm']
    data_source: Literal['main', 'weighted']
    synthesize_60: bool = False
    candles: list[NoteCandle] = Field(min_length=1, max_length=50)
    indicators: NoteIndicators
    position: NotePosition | None = None


class BacktestNotePayload(BaseModel):
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    snapshot: NoteSnapshot


def save_note(db, note_id, payload):
    values = payload.model_dump(mode='json')
    statement = insert(BacktestNote).values(id=note_id, created_at=datetime.now(timezone.utc).replace(tzinfo=None), **values)
    # Reuse the same ID on retry, preserving the original save time.
    db.execute(statement.on_conflict_do_update(index_elements=['id'], set_=values))
    db.commit()


def note_summary(note):
    snapshot = note.snapshot
    candle = snapshot['candles'][-1]
    return {
        'id': note.id, 'created_at': note.created_at.isoformat() + 'Z',
        'preview': note.content[:160], 'symbol': snapshot['symbol'], 'period': snapshot['period'],
        'candle_time': candle['date'], 'close': candle['ohlc'][1], 'qk': snapshot['indicators']['qk'],
    }
