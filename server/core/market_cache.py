"""On-demand SQLite storage for completed contract candles and catalog responses."""
from dataclasses import dataclass
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3
import threading
import time

import numpy as np
import pandas as pd
from .bar_clock import BAR_END, bar_ends, beijing_index, labels_bar_end


CACHE_DB_PATH = Path(__file__).resolve().parents[1] / 'market_cache.sqlite3'
COLUMNS = ['Open', 'High', 'Low', 'Close', 'Volume', 'OpenInterest']
LOWER_BOUND = -(2 ** 62)
TDX_CACHE_VERSION = 'tdx:v2'
_locks, _locks_guard = {}, threading.Lock()


def _lock(key):
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


def is_contract(symbol, market_type='futures', data_source='main'):
    return market_type == 'futures' and data_source == 'main' and bool(
        re.fullmatch(r'[A-Za-z]+\d{2}(0[1-9]|1[0-2])', symbol))


def _timestamp(value):
    stamp = pd.Timestamp(value)
    return stamp.tz_convert('Asia/Shanghai').tz_localize(None) if stamp.tzinfo else stamp


def _seconds(value):
    return int(_timestamp(value).value // 10 ** 9)


def _now():
    return pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None)


def _cutoff(now, period, provider=None):
    if period == 'daily':
        return now.normalize() + pd.Timedelta(days=int(now >= now.normalize() + pd.Timedelta(hours=15, minutes=15)))
    if period == 'weekly':
        friday = now.normalize() + pd.Timedelta(days=4 - now.weekday())
        if now < friday + pd.Timedelta(hours=15, minutes=15):
            friday -= pd.Timedelta(days=7)
        return friday + pd.Timedelta(days=1)
    # Minute bars may start at session offsets (e.g. a 60m bar at 10:30).
    # Advance the coverage frontier as those bars finish, not at wall-clock hours.
    # TDX reports the actual close, including shortened bars at session end.
    lag = 0 if provider == 'tdx' or labels_bar_end(period, provider) else int(period)
    return now.floor('min') - pd.Timedelta(minutes=lag) + pd.Timedelta(minutes=1)


def _observed_upper(last, period):
    stamp = pd.Timestamp(last, unit='s')
    if period in ('daily', 'weekly'):
        return _seconds(stamp.normalize() + pd.Timedelta(days=1))
    return last + 60


def _required_upper(end, period):
    stamp = pd.Timestamp(end, unit='s')
    if period in ('daily', 'weekly'):
        last_day = (stamp - pd.Timedelta(seconds=1)).normalize()
        if last_day.weekday() >= 5:
            last_day = last_day - pd.offsets.BDay(1)
        return _seconds(last_day + pd.Timedelta(days=1))
    return end


TAIL_MAX_GAP = 10 * 86400
TAIL_TTL = 30


def _completed(frame, period, now, provider=None):
    if frame is None or frame.empty:
        raise ValueError('第三方未返回有效合约行情，未写入本地缓存')
    result = frame.copy()
    result.index = beijing_index(result.index)
    result = result.loc[bar_ends(result, period, provider) <= now].copy()
    if 'OpenInterest' not in result:
        result['OpenInterest'] = 0
    has_end = BAR_END in result
    result = result[COLUMNS + ([BAR_END] if has_end else [])].copy()
    result[COLUMNS] = result[COLUMNS].apply(pd.to_numeric, errors='coerce')
    if has_end:
        result[BAR_END] = beijing_index(result[BAR_END])
    if result.empty or not np.isfinite(result[COLUMNS].to_numpy()).all():
        raise ValueError('合约行情为空或包含无效数值，未写入本地缓存')
    if ((result[['Open', 'High', 'Low', 'Close']] <= 0).any().any()
            or (result.High < result[['Open', 'Close', 'Low']].max(axis=1)).any()
            or (result.Low > result[['Open', 'Close', 'High']].min(axis=1)).any()):
        raise ValueError('合约行情价格关系异常，未写入本地缓存')
    result = result[~result.index.duplicated(keep='first')].sort_index()
    result.attrs = frame.attrs.copy()
    return result


@dataclass
class ResourceValue:
    data: object
    ttl: float
    fallback: bool = False


class MarketCache:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else CACHE_DB_PATH

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript('''
                CREATE TABLE IF NOT EXISTS contract_candles (
                    provider TEXT NOT NULL, symbol TEXT NOT NULL, period TEXT NOT NULL,
                    timestamp INTEGER NOT NULL, open REAL NOT NULL, high REAL NOT NULL,
                    low REAL NOT NULL, close REAL NOT NULL, volume REAL NOT NULL, open_interest REAL NOT NULL,
                    PRIMARY KEY(provider, symbol, period, timestamp));
                CREATE TABLE IF NOT EXISTS candle_coverage (
                    id INTEGER PRIMARY KEY, provider TEXT NOT NULL, symbol TEXT NOT NULL, period TEXT NOT NULL,
                    lower_bound INTEGER NOT NULL, upper_bound INTEGER NOT NULL,
                    first_bar INTEGER NOT NULL, last_bar INTEGER NOT NULL, bar_count INTEGER NOT NULL,
                    metadata TEXT NOT NULL, checked_at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS candle_coverage_lookup ON candle_coverage(provider, symbol, period);
                CREATE TABLE IF NOT EXISTS candle_tail_checks (
                    provider TEXT NOT NULL, symbol TEXT NOT NULL, period TEXT NOT NULL,
                    observed_upper INTEGER NOT NULL, checked_until INTEGER NOT NULL,
                    checked_at INTEGER NOT NULL, warmup INTEGER NOT NULL,
                    PRIMARY KEY(provider, symbol, period));
                CREATE TABLE IF NOT EXISTS candle_ends (
                    provider TEXT NOT NULL, symbol TEXT NOT NULL, period TEXT NOT NULL,
                    timestamp INTEGER NOT NULL, bar_end INTEGER NOT NULL,
                    PRIMARY KEY(provider, symbol, period, timestamp));
                CREATE TABLE IF NOT EXISTS resource_cache (
                    key TEXT PRIMARY KEY, payload TEXT NOT NULL, expires_at REAL NOT NULL);
            ''')
            with connection:
                yield connection
        finally:
            connection.close()

    def _state(self, connection, key):
        rows = connection.execute('''SELECT lower_bound, upper_bound, first_bar, last_bar, bar_count, metadata, checked_at
            FROM candle_coverage WHERE provider=? AND symbol=? AND period=? ORDER BY id''', key).fetchall()
        intervals, metadata, warmup_checks = [], {}, []
        for lower, upper, first, last, count, payload, checked_at in rows:
            actual = connection.execute('''SELECT COUNT(*) FROM contract_candles
                WHERE provider=? AND symbol=? AND period=? AND timestamp BETWEEN ? AND ?''', (*key, first, last)).fetchone()[0]
            if actual == count:
                # Old versions certified through the clock/delivery month. Keep bars, bound by evidence.
                upper = min(upper, _observed_upper(last, key[2]))
                intervals.append((lower, upper))
                info = json.loads(payload)
                metadata.update(info)
                if 'cache_requested_warmup' in info:
                    warmup_checks.append((info['cache_requested_warmup'], lower, upper, checked_at))
        merged = []
        for lower, upper in sorted(intervals):
            if merged and lower <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(upper, merged[-1][1]))
            else:
                merged.append((lower, upper))
        return merged, metadata, warmup_checks

    def _covered_interval(self, intervals, start, end):
        lower = min(_seconds(start), end) if start is not None else None
        return next(((left, right) for left, right in reversed(intervals)
                     if right >= end and (left <= lower if lower is not None else left < end)), None)

    def candles(self, provider, symbol, period, loader, start_date=None, end_date=None, required_start_date=None,
                full_series=False):
        if not is_contract(symbol):
            raise ValueError('本地行情缓存只接受具体期货合约')
        # TDX v1 bars used an incompatible clock and could overstate historical coverage.
        storage_provider = TDX_CACHE_VERSION if provider == 'tdx' else provider
        key = (storage_provider, symbol.upper(), str(period))
        with _lock((str(self.path.resolve()), *key)):
            now = _now()
            cutoff = _seconds(_cutoff(now, period, provider))
            end = min(_seconds(_timestamp(end_date) + pd.Timedelta(days=1)), cutoff) if end_date else cutoff
            current = end >= cutoff
            end = _required_upper(end, period)
            required_start = required_start_date if required_start_date is not None else start_date
            warmup = _seconds(start_date) if provider in ('gm', 'tdx') and start_date else None
            delivery_month = pd.Timestamp(year=2000 + int(symbol[-4:-2]), month=int(symbol[-2:]), day=1)
            expired_snapshot = end_date is None and now >= delivery_month + pd.offsets.MonthBegin(1)
            expiry = _seconds(delivery_month + pd.offsets.MonthBegin(1))
            checked_at = _seconds(now)
            lower_required = _seconds(required_start) if required_start is not None else None

            def tail_interval(intervals, observed_upper=None):
                return next(((left, right) for left, right in reversed(intervals)
                             if right < end and (observed_upper is None or right == observed_upper)
                             and (lower_required is None or left <= lower_required < right)
                             and (expired_snapshot or end - right <= TAIL_MAX_GAP)), None)

            with self._connect() as connection:
                intervals, metadata, warmup_checks = self._state(connection, key)
                covered = self._covered_interval(intervals, required_start, end)
                # A short download cannot satisfy a longer warmup. Briefly reuse
                # a verified attempt if the provider returned a shorter prefix.
                hit = covered is not None and (
                    warmup is None or covered[0] <= warmup or any(
                        requested <= warmup and covered[0] <= lower < end <= upper
                        and time.time() - checked_at < 3600
                        for requested, lower, upper, checked_at in warmup_checks
                    )
                )
                status = 'hit'
                downloaded = 0
                if not hit and covered is None:
                    tail = connection.execute('''SELECT observed_upper,checked_until,checked_at,warmup
                        FROM candle_tail_checks WHERE provider=? AND symbol=? AND period=?''', key).fetchone()
                    if tail is not None:
                        observed, checked_until, prior_at, prior_warmup = tail
                        fresh_check = (0 <= checked_at - prior_at < TAIL_TTL and
                                       (checked_until >= end or (current and period not in ('daily', 'weekly'))))
                        if (fresh_check or (expired_snapshot and prior_at >= expiry)) and (warmup is None or prior_warmup <= warmup):
                            covered = tail_interval(intervals, observed)
                            if covered is not None:
                                hit, status = True, 'unconfirmed_tail'
                if not hit:
                    status = 'partial' if intervals else 'miss'
                    fresh = _completed(loader(), period, now, provider)
                    downloaded = len(fresh)
                    info = fresh.attrs.get('data_info', {}).copy()
                    # Each loader returns its complete available rolling series, before date slicing.
                    first, last = _seconds(fresh.index.min()), _seconds(fresh.index.max())
                    lower = LOWER_BOUND if info.get('history_complete') else first
                    if provider == 'gm' and 'queried_start' in info:
                        queried_start = _seconds(info['queried_start'])
                        # A completed query can start shortly before the first bar
                        # over weekends and holidays. Longer gaps remain unverified.
                        if 0 <= first - queried_start <= 10 * 86400:
                            lower = min(lower, queried_start)
                    if warmup is not None and (provider == 'tdx' or 'queried_start' in info):
                        info['cache_requested_warmup'] = warmup
                    upper = _observed_upper(last, period)
                    records = [(*key, _seconds(date), *map(float, row))
                               for date, row in zip(fresh.index, fresh[COLUMNS].itertuples(index=False, name=None))]
                    # Closed historical bars are immutable; repeated responses cannot overwrite them.
                    connection.executemany('INSERT OR IGNORE INTO contract_candles VALUES (?,?,?,?,?,?,?,?,?,?)', records)
                    if BAR_END in fresh:
                        clock_rows = [(*key, _seconds(date), _seconds(bar_end))
                                      for date, bar_end in fresh[BAR_END].dropna().items()]
                        connection.executemany('INSERT OR IGNORE INTO candle_ends VALUES (?,?,?,?,?)', clock_rows)
                    count = connection.execute('''SELECT COUNT(*) FROM contract_candles
                        WHERE provider=? AND symbol=? AND period=? AND timestamp BETWEEN ? AND ?''', (*key, first, last)).fetchone()[0]
                    payload, recorded_at = json.dumps(info, ensure_ascii=False), time.time()
                    changed = connection.execute('''UPDATE candle_coverage SET bar_count=?,metadata=?,checked_at=?
                        WHERE provider=? AND symbol=? AND period=? AND lower_bound=? AND upper_bound=? AND first_bar=? AND last_bar=?''',
                        (count, payload, recorded_at, *key, lower, upper, first, last)).rowcount
                    if not changed:
                        connection.execute('''INSERT INTO candle_coverage
                            (provider,symbol,period,lower_bound,upper_bound,first_bar,last_bar,bar_count,metadata,checked_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?)''', (*key, lower, upper, first, last, count, payload, recorded_at))
                    connection.commit()
                    intervals, metadata, _ = self._state(connection, key)
                    covered = self._covered_interval(intervals, required_start, end)
                    if covered is None:
                        # A successful refresh can leave a holiday/session gap. Keep it
                        # separate from observed coverage, and recheck active contracts.
                        partial = tail_interval(intervals, upper)
                        if partial is None:
                            raise ValueError('本地及第三方合约行情未完整覆盖所选区间，请检查行情来源或缩短时间范围')
                        covered, status = partial, 'unconfirmed_tail'
                        connection.execute('INSERT OR REPLACE INTO candle_tail_checks VALUES (?,?,?,?,?,?,?)',
                                           (*key, upper, end, checked_at, warmup if warmup is not None else LOWER_BOUND))
                # Never concatenate disconnected rolling windows into indicator warmup.
                where = 'provider=? AND symbol=? AND period=? AND timestamp>=? AND timestamp<?'
                parameters = [*key, *covered]
                first, last = connection.execute(f'''SELECT MIN(timestamp), MAX(timestamp) FROM contract_candles
                    WHERE {where}''', parameters).fetchone()
                if start_date and not full_series:
                    where += ' AND timestamp>=?'
                    parameters.append(_seconds(start_date))
                if end_date and not full_series:
                    where += ' AND timestamp<?'
                    parameters.append(_seconds(_timestamp(end_date) + pd.Timedelta(days=1)))
                rows = connection.execute(f'''SELECT timestamp,open,high,low,close,volume,open_interest,
                    (SELECT bar_end FROM candle_ends AS clock WHERE clock.provider=c.provider AND clock.symbol=c.symbol
                     AND clock.period=c.period AND clock.timestamp=c.timestamp)
                    FROM contract_candles AS c WHERE {where} ORDER BY timestamp''', parameters).fetchall()
            frame = pd.DataFrame([row[1:-1] for row in rows], columns=COLUMNS,
                                 index=pd.DatetimeIndex(pd.to_datetime([row[0] for row in rows], unit='s')))
            if any(row[-1] is not None for row in rows):
                frame[BAR_END] = pd.to_datetime([row[-1] for row in rows], unit='s')
            metadata.update(cache_status=status, cache_downloaded_bars=downloaded,
                            coverage_verified=status != 'unconfirmed_tail',
                            history_complete=covered[0] == LOWER_BOUND,
                            available_start=str(pd.Timestamp(first, unit='s')), available_end=str(pd.Timestamp(last, unit='s')))
            frame.attrs['data_info'] = metadata
            return frame

    def latest_minutes(self, provider, symbol, start):
        return self.latest_candles(provider, symbol, start, '5')

    def latest_candles(self, provider, symbol, start, period):
        """Read only the latest connected coverage, without contacting the vendor."""
        key = (TDX_CACHE_VERSION if provider == 'tdx' else provider, symbol, period)
        with self._connect() as db:
            intervals, _, _ = self._state(db, key)
            if not intervals:
                return None
            left, right = intervals[-1]
            rows = db.execute('''SELECT timestamp,open,high,low,close,volume,open_interest
                FROM contract_candles WHERE provider=? AND symbol=? AND period=?
                AND timestamp>=? AND timestamp<? ORDER BY timestamp''',
                (*key, max(left, _seconds(start)), right)).fetchall()
        if not rows:
            return None
        return pd.DataFrame([row[1:] for row in rows], columns=COLUMNS,
                            index=pd.to_datetime([row[0] for row in rows], unit='s'))

    def derived(self, key, version, loader):
        """Keep one snapshot per series. Never fall back to a different input version."""
        with _lock((str(self.path.resolve()), 'derived', key)):
            with self._connect() as db:
                row = db.execute('SELECT payload FROM resource_cache WHERE key=?', (key,)).fetchone()
                if row:
                    saved = json.loads(row[0])
                    if saved['version'] == version:
                        return saved['data']
                data = loader()
                payload = json.dumps(dict(version=version, data=data))
                db.execute('INSERT OR REPLACE INTO resource_cache VALUES (?,?,?)', (key, payload, 0))
                return data

    def resource(self, key, loader, ttl=21600):
        with _lock((str(self.path.resolve()), 'resource', key)):
            with self._connect() as connection:
                row = connection.execute('SELECT payload, expires_at FROM resource_cache WHERE key=?', (key,)).fetchone()
                if row and row[1] > time.time():
                    return json.loads(row[0])
                try:
                    value = loader()
                except Exception:
                    if row:
                        connection.execute('UPDATE resource_cache SET expires_at=? WHERE key=?', (time.time() + 60, key))
                        return json.loads(row[0])
                    raise
                if isinstance(value, ResourceValue):
                    data, ttl = value.data, value.ttl
                    if value.fallback and row:
                        data = json.loads(row[0])
                else:
                    data = value
                payload = json.dumps(data, ensure_ascii=False)
                connection.execute('INSERT OR REPLACE INTO resource_cache VALUES (?,?,?)', (key, payload, time.time() + ttl))
                return json.loads(payload)
