from contextlib import closing
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, JSON, Text, UniqueConstraint, ForeignKey, event
from sqlalchemy.orm import declarative_base
from sqlalchemy.orm import sessionmaker
import datetime
import os
from zoneinfo import ZoneInfo

# 数据库文件路径
DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "quant.db")
SQLALCHEMY_DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)


@event.listens_for(engine, 'connect')
def configure_sqlite_connection(connection, _record):
    with closing(connection.cursor()) as cursor:
        cursor.execute('PRAGMA busy_timeout=5000')
        cursor.execute('PRAGMA foreign_keys=ON')
        cursor.execute('PRAGMA journal_mode=WAL')


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def archive_timestamp():
    return datetime.datetime.now(ZoneInfo('Asia/Shanghai')).replace(tzinfo=None)

class BacktestRecord(Base):
    __tablename__ = "backtest_records"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, default=archive_timestamp)
    symbol = Column(String, index=True)
    period = Column(String)
    strategy_name = Column(String, default="TrendFollowingStrategy")
    
    # 策略参数 (JSON 存储)
    strategy_params = Column(JSON)
    
    # 回测结果指标
    initial_cash = Column(Float)
    final_value = Column(Float)
    net_profit = Column(Float)
    return_rate = Column(Float)  # 收益率 %
    sharpe_ratio = Column(Float)
    max_drawdown = Column(Float)
    total_trades = Column(Integer)
    win_rate = Column(Float)
    
    # 标记是否为自动优化的结果
    is_optimized = Column(Integer, default=0) # 0: 原始, 1: 优化后

    # 完整的回测结果数据
    detail_data = Column(JSON) 

class PracticeBook(Base):
    __tablename__ = 'practice_books'
    id = Column(Integer, primary_key=True)
    name = Column(String(80), unique=True, nullable=False)
    created_at = Column(DateTime, default=archive_timestamp, nullable=False)


class PracticeTrade(Base):
    __tablename__ = 'practice_trades'
    id = Column(Integer, primary_key=True)
    request_id = Column(String(36), unique=True, nullable=False)
    book_id = Column(Integer, ForeignKey('practice_books.id'), index=True, nullable=False)
    created_at = Column(DateTime, default=archive_timestamp, nullable=False)
    entry = Column(JSON, nullable=False)
    outcome = Column(JSON, nullable=False)
    pnl = Column(Float, nullable=False)


class SimulationRecord(Base):
    __tablename__ = "simulation_records"

    id = Column(String(36), primary_key=True)
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow, index=True)
    revision = Column(Integer, nullable=False)
    payload = Column(JSON, nullable=False)
    summary = Column(JSON, nullable=False)


class BacktestNote(Base):
    __tablename__ = "backtest_notes"

    id = Column(String(36), primary_key=True)
    created_at = Column(DateTime, nullable=False, index=True)
    content = Column(Text, nullable=False)
    snapshot = Column(JSON, nullable=False)


class BlindExercise(Base):
    __tablename__ = 'blind_exercises'
    __table_args__ = (UniqueConstraint('symbol', 'at'),)
    id = Column(String(36), primary_key=True)
    symbol = Column(String(4), nullable=False)
    at = Column(DateTime, nullable=False)
    created = Column(DateTime, default=archive_timestamp, nullable=False)
    answered = Column(DateTime)
    snapshot = Column(JSON, nullable=False)
    answer = Column(JSON)
    result = Column(JSON)
    memo = Column(Text, default='', nullable=False)


def init_db():
    Base.metadata.create_all(bind=engine)
    from .migrations import upgrade_database
    upgrade_database(engine)
