"""Isolated SDK event loop with a parent-enforced connection timeout."""
import contextlib
import io
import json
import math
import sys
import time
import pandas as pd

from .tq_provider import credentials, PERIODS, SERIES_LENGTH
from .market_worker import serve_worker


def open_session(_request):
    from tqsdk import TqApi, TqAuth
    user, password = credentials()
    return TqApi(auth=TqAuth(user, password), disable_print=True)


def collect(request):
    api = open_session(request)
    try:
        return collect_on(api, request)
    finally:
        api.close()


def collect_on(api, request):
    deadline = time.time() + 30
    if request['action'] == 'contracts':
        return {'contracts': list(api.query_quotes(ins_class='FUTURE',
            exchange_id=request['exchange'], product_id=request['product'], expired=None))}
    if request['action'] == 'contract_quote':
        serial = api.get_kline_serial(request['symbol'], 86400, data_length=2)
        while not api.is_serial_ready(serial):
            if not api.wait_update(deadline=deadline):
                raise TimeoutError
        valid = serial.loc[(serial.datetime > 0) & (serial.close > 0)]
        if valid.empty:
            raise ValueError('No contract prices')
        latest = valid.iloc[-1]
        date = pd.Timestamp(int(valid['datetime'].iloc[-1]), unit='ns', tz='UTC').tz_convert('Asia/Shanghai')
        return {'price': float(latest['close']), 'date': date.isoformat(sep=' ')}
    if request['action'] == 'bars':
        length = max(2, min(SERIES_LENGTH, int(request.get('data_length') or SERIES_LENGTH)))
        serial = api.get_kline_serial(request['symbol'], PERIODS[request['period']], data_length=length)
        while not api.is_serial_ready(serial):
            if not api.wait_update(deadline=deadline):
                raise TimeoutError
        columns = ['datetime', 'open', 'high', 'low', 'close', 'volume', 'close_oi']
        valid = serial.loc[serial.datetime > 0, columns].copy()
        # Avoid pandas' default float precision when encoding nanoseconds.
        valid['datetime'] = valid['datetime'].astype('int64')
        history_complete = bool(serial.loc[serial.datetime > 0, 'id'].min() == 0) if 'id' in serial else False
        return {'bars': valid.to_dict('records'), 'history_complete': history_complete}
    quote = api.get_quote(request['symbol'])
    while not quote.datetime or not math.isfinite(quote.last_price) or quote.last_price <= 0:
        if not api.wait_update(deadline=deadline):
            raise TimeoutError
    return {'price': float(quote.last_price), 'date': quote.datetime}


def error_response(error, _request):
    message = ('天勤取数超时，请检查网络或稍后重试' if isinstance(error, TimeoutError)
               else '天勤连接或取数失败，请核对快期账号、密码、品种及免费行情权限')
    return {'error': message, 'restart_worker': True}


if __name__ == "__main__":
    if '--session' in sys.argv:
        serve_worker(open_session, collect_on, error_response, close_session=lambda api: api.close())
        sys.exit(0)
    request = json.loads(sys.stdin.read())
    try:
        # SDK diagnostics may contain authentication context; never forward them.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            response = collect(request)
        print(json.dumps(response, ensure_ascii=False, allow_nan=False))
    except Exception as error:
        print(json.dumps(error_response(error, request), ensure_ascii=False))
        sys.exit(1)
