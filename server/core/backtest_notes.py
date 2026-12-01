"""Saved notes with a fixed snapshot of the simulated market."""
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy.dialects.sqlite import insert

from .database import BacktestNote


Price = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Number = Annotated[float, Field(allow_inf_nan=False)]
BarPrices = tuple[Price, Price, Price, Price]
ChartDate = Annotated[str, Field(pattern=r'^\d{4}-\d{2}-\d{2}( \d{2}:\d{2}:\d{2})?$')]


class NoteCandle(BaseModel):
    date: str = Field(pattern=r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')
    ohlc: BarPrices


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


class NoteChart(BaseModel):
    dates: list[ChartDate] = Field(min_length=1, max_length=120)
    ohlc: list[BarPrices] = Field(min_length=1, max_length=120)
    ma20: list[Number | None] = Field(max_length=120)
    ma55: list[Number | None] = Field(max_length=120)
    ma144: list[Number | None] = Field(max_length=120)
    dif: list[Number | None] = Field(max_length=120)
    dea: list[Number | None] = Field(max_length=120)
    macd: list[Number | None] = Field(max_length=120)

    @model_validator(mode='after')
    def aligned_series(self):
        if any(len(getattr(self, field)) != len(self.dates) for field in ('ohlc', 'ma20', 'ma55', 'ma144', 'dif', 'dea', 'macd')):
            raise ValueError('心得图表的时间和指标长度不一致')
        if any(a >= b for a, b in zip(self.dates, self.dates[1:])):
            raise ValueError('心得图表的时间需按顺序排列')
        return self


class NoteSnapshot(BaseModel):
    symbol: str = Field(pattern=r'^[A-Za-z]+(?:0|\d{3,4})$', max_length=24)
    period: Literal['5', '60']
    data_provider: Literal['akshare', 'tqsdk', 'gm', 'tdx']
    data_source: Literal['main', 'weighted']
    synthesize_60: bool = False
    candle_end_ms: int | None = Field(default=None, ge=0)
    candles: list[NoteCandle] = Field(min_length=1, max_length=50)
    indicators: NoteIndicators
    position: NotePosition | None = None
    charts: dict[Literal['main', 'daily', 'weekly'], NoteChart] = Field(default_factory=dict)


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
