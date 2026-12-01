import datetime
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from server.core.data_loader import fetch_data
from server.core.futures_fundamentals import (
    _czce_receipt, _fetch_position_rank, _resolve_active_contract, fetch_futures_fundamentals,
)
from server.core.market_cache import MarketCache
from server.core.tdx_provider import (
    KlinePages,
    _decode_tdx_oi,
    _normalize_daily_rows,
    _normalize_minute_rows,
    _fetch_kline_pages,
    _price_decimals_for_symbol,
    _validate_ohlc,
    fetch_tdx_data,
    fetch_tdx_quote,
    tdx_symbol,
)


def _encode_oi_as_float(oi: int) -> float:
    return struct.unpack("<f", struct.pack("<I", oi))[0]


def _bars(*timestamps):
    return [dict(date_time=pd.Timestamp(stamp), open=100., high=103., low=99., close=102., vol=10)
            for stamp in timestamps]


class TdxProviderTests(unittest.TestCase):
    def test_symbol_mapping_across_exchanges(self):
        self.assertEqual(tdx_symbol("JM0", "main"), (29, "JML8", "DCE.JML8"))
        self.assertEqual(tdx_symbol("JM0", "weighted"), (29, "JML9", "DCE.JML9"))
        self.assertEqual(tdx_symbol("MA701", "main"), (28, "MA2701", "CZCE.MA2701"))
        self.assertEqual(tdx_symbol("SC0", "weighted"), (30, "SCL9", "INE.SCL9"))
        self.assertEqual(tdx_symbol("LC2701", "main"), (66, "LC2701", "GFEX.LC2701"))
        with self.assertRaises(ValueError):
            tdx_symbol("JM2701", "weighted")

    def test_oi_decode_and_night_timestamp_normalization(self):
        self.assertEqual(_decode_tdx_oi(_encode_oi_as_float(728686)), 728686)
        rows = [
            {"date_time": datetime.datetime(2026, 11, 27, 15, 0), "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "vol": 10, "amount": _encode_oi_as_float(50000)},
            # 周五夜盘到周六凌晨在通达信中均标记为下周一 2026-11-30
            {"date_time": datetime.datetime(2026, 11, 30, 21, 15), "open": 101.0, "high": 103.0, "low": 100.0, "close": 102.0, "vol": 20, "amount": _encode_oi_as_float(50100)},
            {"date_time": datetime.datetime(2026, 11, 30, 0, 0), "open": 102.0, "high": 102.5, "low": 101.5, "close": 102.0, "vol": 5, "amount": _encode_oi_as_float(50150)},
            {"date_time": datetime.datetime(2026, 11, 30, 0, 15), "open": 102.0, "high": 103.0, "low": 101.0, "close": 102.5, "vol": 8, "amount": _encode_oi_as_float(50200)},
        ]
        now = pd.Timestamp("2026-12-01 15:00:00")
        df = _normalize_minute_rows(rows, "15", now)
        self.assertEqual(
            df.index.strftime("%Y-%m-%d %H:%M:%S").tolist(),
            [
                "2026-11-27 14:45:00",
                "2026-11-27 21:00:00",
                "2026-11-27 23:45:00",
                "2026-11-28 00:00:00",
            ],
        )
        self.assertEqual(df["OpenInterest"].tolist(), [50000, 50100, 50150, 50200])

    def test_daily_normalization_filters_unfinished_day(self):
        rows = [
            {"date_time": datetime.datetime(2026, 11, 30, 15, 0), "open": 1440.0, "high": 1480.0, "low": 1430.0, "close": 1450.0, "vol": 1000, "amount": _encode_oi_as_float(690000)},
            {"date_time": datetime.datetime(2026, 12, 1, 15, 0), "open": 1450.0, "high": 1490.0, "low": 1445.0, "close": 1475.0, "vol": 1200, "amount": _encode_oi_as_float(728686)},
        ]
        df = _normalize_daily_rows(rows, pd.Timestamp("2026-12-01 14:30:00"))
        self.assertEqual(len(df), 1)
        self.assertEqual(df.index[0], pd.Timestamp("2026-11-30 00:00:00"))
        self.assertEqual(int(df["OpenInterest"].iloc[0]), 690000)

    def test_native_bond_hourly_keeps_both_final_closes(self):
        prefix = "2026-11-30 "
        rows = _bars(*(prefix + time for time in ("10:30", "11:30", "14:00", "15:00", "15:15")))
        bars = _normalize_minute_rows(rows, "60", pd.Timestamp(prefix + "15:15"), symbol="T2612")
        self.assertEqual(bars.index.strftime("%H:%M").tolist(), ["09:30", "10:30", "13:00", "14:00", "15:00"])
        self.assertEqual(bars["bar_end"].dt.strftime("%H:%M").tolist()[-2:], ["15:00", "15:15"])
        partial = _normalize_minute_rows(rows, "60", pd.Timestamp(prefix + "15:12"), symbol="T2612")
        self.assertEqual(len(partial), 4)

    def test_native_goods_and_equity_sessions(self):
        prefix = "2026-11-30 "
        midmorning = _normalize_minute_rows(_bars(prefix + "10:45"), "30", pd.Timestamp(prefix + "16:00"), symbol="JM2701")
        self.assertEqual(midmorning.index[0], pd.Timestamp(prefix + "10:00"))
        equity = _normalize_minute_rows(_bars(prefix + "15:00"), "60", pd.Timestamp(prefix + "16:00"), symbol="IF2612")
        self.assertEqual(equity.index[0], pd.Timestamp(prefix + "14:00"))

    def test_long_night_hourly_crosses_midnight_and_keeps_holiday_session(self):
        rows = _bars("2026-11-27 15:00", "2026-11-30 22:00", "2026-11-30 02:00",
                     "2026-11-30 09:30", "2026-11-30 10:45", "2026-12-01 09:30", "2026-12-01 10:45")
        bars = _normalize_minute_rows(rows, "60", pd.Timestamp("2026-12-01 16:00"), symbol="AU2702")
        self.assertEqual(bars.index.strftime("%m-%d %H:%M").tolist(),
                         ["11-27 14:45", "11-27 21:00", "11-28 01:00", "11-28 02:00",
                          "11-30 09:30", "12-01 09:00", "12-01 09:30"])
        self.assertEqual(bars.loc["2026-11-28 02:00", "bar_end"], pd.Timestamp("2026-11-30 09:30"))

    def test_conflicting_bars_are_rejected(self):
        rows = _bars("2026-11-30 15:00", "2026-11-30 15:00")
        rows[1]["close"] += 1
        with self.assertRaisesRegex(ValueError, "K 线时间冲突"):
            _normalize_minute_rows(rows, "60", pd.Timestamp("2026-11-30 16:00"), symbol="IF2612")

    @patch("opentdx.client.exQuotationClient")
    def test_paging_distinguishes_requested_start_exhaustion_and_transport_failure(self, factory):
        client = factory.return_value
        rows = _bars("2026-11-02 15:00", "2026-11-03 15:00")
        client.get_kline.side_effect = [rows, rows, [], rows, None, rows]
        recent = _fetch_kline_pages(29, "JM2701", 4, pd.Timestamp("2026-11-12"), 3)
        self.assertEqual(recent.stop_reason, "requested_start")
        full = _fetch_kline_pages(29, "JM2701", 4, pd.Timestamp("2026-10-01"), 3)
        self.assertEqual(full.stop_reason, "provider_exhausted")
        with self.assertRaises(ConnectionError):
            _fetch_kline_pages(29, "JM2701", 4, None, 3)
        limited = _fetch_kline_pages(29, "JM2701", 4, None, 1)
        self.assertEqual(limited.stop_reason, "page_limit")
        self.assertEqual(client.disconnect.call_count, 4)
        factory.assert_called_with(heartbeat=False, raise_exception=True)

    def test_short_cache_fetch_does_not_hide_earlier_warmup_or_read_legacy_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = MarketCache(Path(directory) / "cache.db")
            legacy = _normalize_daily_rows(_bars("2026-10-20"), pd.Timestamp("2026-11-01"))
            legacy["Close"] = 100.0
            legacy.attrs["data_info"] = {"history_complete": True}
            # Simulate rows written by the old adapter under the original key.
            with patch("server.core.market_cache.TDX_CACHE_VERSION", "tdx"):
                cache.candles("tdx", "JM2701", "daily", lambda: legacy,
                              start_date="2026-10-15", end_date="2026-10-20")
            recent = KlinePages(_bars("2026-10-20", "2026-10-21"), "requested_start")
            earlier = KlinePages(_bars("2026-09-15", "2026-10-20", "2026-10-21"), "requested_start")
            with patch("server.core.tdx_provider.MarketCache", return_value=cache), \
                 patch("server.core.tdx_provider._fetch_kline_pages", side_effect=[recent, earlier]) as fetch:
                end = {"end_date": "2026-10-21", "required_start_date": "2026-10-20", "cache_contract": True}
                first = fetch_tdx_data("JM2701", start_date="2026-10-20", **end)
                extended = fetch_tdx_data("JM2701", start_date="2026-09-15", **end)
                fetch_tdx_data("JM2701", start_date="2026-09-15", **end)
                self.assertEqual(fetch.call_count, 2)
                self.assertEqual(fetch.call_args.args[3], pd.Timestamp("2026-09-15"))
                self.assertFalse(first.attrs["data_info"]["history_complete"])
                self.assertEqual(first.Close.iloc[0], 102.0)
                self.assertEqual(extended.index[0], pd.Timestamp("2026-09-15"))

    @patch("opentdx.client.exQuotationClient")
    def test_quote_returns_source_date_and_releases_connection_after_failed_login(self, factory):
        client = factory.return_value
        client.get_quotes.return_value = [dict(date=datetime.date(2026, 11, 30), close=110.5650024)]
        quote = fetch_tdx_quote("T2612")
        self.assertEqual((quote["date"], quote["quote_kind"], quote["price"]), ("2026-11-30", "latest_quote", 110.565))
        self.assertTrue(quote["queried_at"].endswith("+08:00"))
        client.login.return_value = False
        with self.assertRaises(ConnectionError):
            fetch_tdx_quote("T2612")
        self.assertEqual(client.disconnect.call_count, 2)

    def test_main_contract_uses_current_list_interest_and_concrete_contract_can_end_in_zero(self):
        rows = [
            dict(value="2610", symbol="JM2610", open_interest=10_000, quote_date="2026-10-15"),
            dict(value="2612", symbol="JM2612", open_interest=500, quote_date="2026-12-01"),
            dict(value="2701", symbol="JM2701", open_interest=800, quote_date="2026-12-01"),
            dict(value="2702", symbol="JM2702", open_interest=2000, quote_date="2026-11-27"),
        ]
        with patch("server.core.futures_fundamentals.fetch_tdx_contracts", return_value=rows):
            self.assertEqual(_resolve_active_contract("JM", datetime.datetime(2026, 12, 1)), "JM2701")
        with patch("server.core.futures_fundamentals._fetch_position_rank") as position, \
             patch("server.core.futures_fundamentals._fetch_warehouse_inventory", return_value=None), \
             patch("server.core.futures_fundamentals._fetch_spot_basis", return_value=None):
            data = fetch_futures_fundamentals("JM0", "2610")
        self.assertEqual(data["active_contract"], "JM2610")
        self.assertEqual(position.call_args.args[0], "JM2610")

    def test_position_rank_ignores_summaries_and_positions_below_top_20(self):
        def ranks(**kwargs):
            label = kwargs["symbol"]
            return pd.DataFrame({"名次": [1, 21, "总计"], "会员简称": ["席位一", "席位二", "总计"],
                                 label: ["1,000", 200, 1200], "比上交易增减": [10, 20, 30]})

        with patch("server.core.futures_fundamentals._exchange_ranks", return_value=(None, None)), \
             patch("server.core.futures_fundamentals.ak.futures_hold_pos_sina", side_effect=ranks):
            data = _fetch_position_rank("JM2610", datetime.datetime(2026, 10, 15))
        self.assertEqual(data["top20_long"], 1000)
        self.assertEqual(data["top20_long_chg"], 10)

    def test_czce_inventory_uses_product_total_and_handles_taxed_warehouse_rows(self):
        table = pd.DataFrame({"仓库编号": ["01", "总计", "备注"],
                              "仓单数量(完税)": [100, "1,000", ""], "仓单数量(保税)": [50, 200, ""],
                              "当日增减": [1, 5, None]})
        actual = _czce_receipt({"PTA": table}, "TA")
        self.assertEqual(actual["inventory"], 1200)
        self.assertEqual(actual["change"], 5)

    def test_data_loader_routes_tdx_provider(self):
        sample = pd.DataFrame(
            {"Open": [10.0], "High": [11.0], "Low": [9.0], "Close": [10.5], "Volume": [100], "OpenInterest": [5000]},
            index=pd.DatetimeIndex([pd.Timestamp("2026-11-30")]),
        )
        with patch("server.core.tdx_provider.fetch_tdx_data", return_value=sample) as mock_fetch:
            res = fetch_data("JM0", period="daily", data_source="weighted", data_provider="tdx")
            self.assertEqual(len(res), 1)
            mock_fetch.assert_called_once()

    def test_fundamentals_handles_partial_sources(self):
        with patch("server.core.futures_fundamentals._fetch_position_rank", return_value={"net_long": 5000}), \
             patch("server.core.futures_fundamentals._fetch_warehouse_inventory", return_value={"inventory": 1000}), \
             patch("server.core.futures_fundamentals._fetch_spot_basis", return_value={"main_basis": 300.0}):
            data = fetch_futures_fundamentals("JM2701")
            self.assertEqual(data["root"], "JM")
            self.assertEqual(data["active_contract"], "JM2701")
            self.assertEqual(data["position_rank"]["net_long"], 5000)
            self.assertEqual(data["warehouse_inventory"]["inventory"], 1000)
            self.assertEqual(data["spot_basis"]["main_basis"], 300.0)

    def test_validate_ohlc_cleans_float32_noise(self):
        raw = pd.DataFrame(
            {
                "Open": [10388.0009765625],
                "High": [10412.0009765625],
                "Low": [10350.0009765625],
                "Close": [10388.0009765625],
                "Volume": [100],
                "OpenInterest": [537209],
            },
            index=pd.DatetimeIndex([pd.Timestamp("2026-12-01")]),
        )
        cleaned = _validate_ohlc(raw, price_decimals=_price_decimals_for_symbol("AG0"))
        self.assertEqual(float(cleaned["Close"].iloc[0]), 10388.0)
        self.assertEqual(_price_decimals_for_symbol("T2612"), 3)
        self.assertEqual(_price_decimals_for_symbol("JM0"), 2)


if __name__ == "__main__":
    unittest.main()
