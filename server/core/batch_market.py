"""In-process, bounded candle snapshots for a single batch of backtests."""

from collections import OrderedDict
from concurrent.futures import Future
from threading import Lock
from time import monotonic
from uuid import uuid4

import pandas as pd


def market_key(request):
    return tuple(sorted((key, value) for key, value in request.items() if key != 'start_date'))


class BatchMarket:
    def __init__(self, warmups):
        self.warmups = warmups
        self.frames = OrderedDict()
        self.inflight = {}
        self.lock = Lock()

    def fetch(self, loader, **request):
        original = request.get('start_date')
        shared_start = self.warmups.get(market_key(request)) if original is not None else None
        shared = {**request, 'start_date': min(original, shared_start)} if shared_start else request
        key = tuple(sorted(shared.items()))
        with self.lock:
            frame = self.frames.get(key)
            future = self.inflight.get(key)
            if frame is not None:
                self.frames.move_to_end(key)
            owner = frame is None and future is None
            if owner:
                future = self.inflight[key] = Future()
        if owner:
            try:
                frame = loader(**shared)
                if frame is not None and not frame.empty:
                    # pandas 3 Copy-on-Write isolates changes to either frame.
                    frame = frame.copy(deep=False)
                    frame.attrs['data_info'] = {**frame.attrs.get('data_info', {}), 'batch_snapshot': uuid4().hex}
                    with self.lock:
                        self.frames[key] = frame
                        if len(self.frames) > 16:
                            self.frames.popitem(last=False)
                future.set_result(frame)
            except BaseException as error:
                future.set_exception(error)
                raise
            finally:
                with self.lock:
                    self.inflight.pop(key)
        elif frame is None:
            frame = future.result()
        if frame is None:
            return None
        if not frame.empty and original and shared.get('start_date') != original:
            frame = frame.loc[frame.index >= pd.Timestamp(original)]
        return frame.copy(deep=False)


class BatchMarketRegistry:
    def __init__(self, ttl=3600, limit=8):
        self.ttl, self.limit = ttl, limit
        self.scopes = OrderedDict()
        self.lock = Lock()

    def get(self, batch_id, warmups=None):
        now = monotonic()
        with self.lock:
            while self.scopes and (expiry := next(iter(self.scopes.values()))[0]) < now:
                self.scopes.popitem(last=False)
            prior = self.scopes.pop(batch_id, None)
            if prior is None and warmups is None:
                return None
            scope = prior[1] if prior else BatchMarket(warmups)
            self.scopes[batch_id] = (now + self.ttl, scope)
            if len(self.scopes) > self.limit:
                self.scopes.popitem(last=False)
            return scope
