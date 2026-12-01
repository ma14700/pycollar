"""Run Keep Simple v2.0 on weighted futures with Beijing-time candle alignment.

From the project root: python -m scripts.backtest_keep_simple_v2 --output-dir results
Use --data-dir to replay saved <PRODUCT>_daily.csv and <PRODUCT>_15m.csv inputs.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import pandas as pd

from server.core.keep_simple_v2 import MARKET_COLUMNS, apply_weights, metrics, prepare, replay
from server.core.tdx_provider import fetch_tdx_data, tdx_symbol
from server.core.tq_provider import credentials, tq_symbol

DEFAULT_PRODUCTS = ("SA", "FG", "FU", "MA", "P", "AG")
PRODUCTS = {"SA": "纯碱", "FG": "玻璃", "FU": "燃油", "MA": "甲醇", "P": "棕榈油", "AG": "沪银", "JM": "焦煤"}


def serial_frame(serial: pd.DataFrame) -> pd.DataFrame:
    serial = serial.loc[serial.datetime > 0]
    timestamps = pd.to_datetime(serial.datetime.astype("int64"), unit="ns", utc=True)
    timestamps = timestamps.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    return pd.DataFrame({key: serial[key].to_numpy() for key in MARKET_COLUMNS},
                        index=pd.DatetimeIndex(timestamps, name="timestamp"))


def provider_inputs(data_dir: Path | None, products=DEFAULT_PRODUCTS, provider: str = "tqsdk",
                    start: pd.Timestamp | None = None, end: pd.Timestamp | None = None):
    if data_dir is not None:
        for product in products:
            daily, quarter = (
                pd.read_csv(data_dir / f"{product}_{period}.csv", index_col="timestamp", parse_dates=["timestamp"])
                for period in ("daily", "15m")
            )
            yield product, daily, quarter
        return

    if provider == "tdx":
        rename = {"Open": "open", "High": "high", "Low": "low", "Close": "close", "OpenInterest": "close_oi"}
        d_start = (start - pd.Timedelta(days=550)).strftime("%Y-%m-%d") if start is not None else None
        q_start = (start - pd.Timedelta(days=90)).strftime("%Y-%m-%d") if start is not None else None
        end_str = end.strftime("%Y-%m-%d") if end is not None else None
        for product in products:
            daily = fetch_tdx_data(product + "0", "daily", start_date=d_start, end_date=end_str,
                                   data_source="weighted", required_start_date=start.strftime("%Y-%m-%d") if start is not None else None)
            quarter = fetch_tdx_data(product + "0", "15", start_date=q_start, end_date=end_str,
                                     data_source="weighted", required_start_date=start.strftime("%Y-%m-%d") if start is not None else None)
            yield product, daily.rename(columns=rename)[MARKET_COLUMNS], quarter.rename(columns=rename)[MARKET_COLUMNS]
        return

    from tqsdk import TqApi, TqAuth

    username, password = credentials()
    if not username or not password:
        raise ValueError("缺少本机天勤账号配置")
    with TqApi(auth=TqAuth(username, password), disable_print=True) as api:
        for product in products:
            symbol = tq_symbol(product + "0", "weighted")
            daily = serial_frame(api.get_kline_serial(symbol, 86400, data_length=600))
            quarter = serial_frame(api.get_kline_serial(symbol, 900, data_length=10_000))
            yield product, daily, quarter


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    now = pd.Timestamp.now(tz="Asia/Shanghai").tz_localize(None)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=pd.Timestamp, default=now.normalize().replace(month=1, day=1))
    parser.add_argument("--end", type=pd.Timestamp, default=now.normalize(), help="Inclusive Beijing calendar date")
    parser.add_argument("--products", nargs="+", choices=PRODUCTS, default=DEFAULT_PRODUCTS)
    parser.add_argument("--provider", choices=("tqsdk", "tdx"), default="tqsdk")
    parser.add_argument("--data-dir", type=Path, help="Use saved TianQin input CSVs")
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    start = args.start.normalize()
    cutoff = min(now, args.end.normalize() + pd.Timedelta(days=1, nanoseconds=-1))
    if start > cutoff:
        parser.error("开始日期必须不晚于数据截止时间")

    summary = []
    all_trades = []
    for product, daily, quarter in provider_inputs(args.data_dir, dict.fromkeys(args.products), args.provider, start, args.end.normalize()):
        hourly, market_info = prepare(daily, quarter, product, start, cutoff, strict_oi_match=(args.provider != "tdx"))
        trades, mark = replay(hourly)
        cooling = apply_weights(trades, mark, cooling_enabled=True)
        prov_sym = tdx_symbol(product + "0", "weighted")[2] if args.provider == "tdx" else tq_symbol(product + "0", "weighted")
        result = {"product": product, "name": PRODUCTS[product],
                  "provider_symbol": prov_sym,
                  **market_info, **metrics(trades, mark), **cooling}
        summary.append(result)
        all_trades.extend({"product": product, **trade} for trade in trades + ([mark] if mark is not None else []))
        print(json.dumps(result, ensure_ascii=False, default=str), flush=True)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(args.output_dir / "keep_simple_v2_summary.csv", summary)
    write_csv(args.output_dir / "keep_simple_v2_trades.csv", all_trades)
    (args.output_dir / "keep_simple_v2_summary.json").write_text(
        json.dumps({"start": start, "cutoff": cutoff, "products": summary},
                   ensure_ascii=False, default=str, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
