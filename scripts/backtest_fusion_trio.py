"""运行 Keep Simple 融合策略回测（默认基于通达信行情，聚焦焦煤 / 沪银 / 燃油）。

项目根目录执行示例:
  python -m scripts.backtest_fusion_trio --output-dir results/fusion_trio
  python -m scripts.backtest_fusion_trio --mode both --provider tdx --output-dir results/fusion_trio
  python -m scripts.backtest_fusion_trio --mode s1-be --start 2025-01-02 --end 2026-12-01 --by-year --output-dir results/s1_be
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from scripts.backtest_keep_simple_v2 import PRODUCTS as BASE_PRODUCTS, provider_inputs, write_csv
from server.core.constants import DEFAULT_FIXED_LOTS, get_multiplier
from server.core.keep_simple_fusion import FUSION_MODES, fusion_metrics, replay_fusion
from server.core.keep_simple_v2 import prepare
from server.core.tdx_provider import tdx_symbol
from server.core.tq_provider import tq_symbol

DEFAULT_PRODUCTS = ("JM", "AG", "FU")
PRODUCTS = {
    **BASE_PRODUCTS,
    "CU": "沪铜",
    "AL": "沪铝",
    "V": "PVC",
    "SF": "硅铁",
    "EC": "集运欧线",
}


def run_backtest(
    *,
    start: pd.Timestamp,
    cutoff: pd.Timestamp,
    products: tuple[str, ...] | list[str] = DEFAULT_PRODUCTS,
    provider: str = "tdx",
    modes: tuple[str, ...] = ("s1",),
    data_dir: Path | None = None,
    entry_lots: int | None = DEFAULT_FIXED_LOTS,
    by_year: bool = False,
) -> tuple[list[dict], list[dict], dict]:
    """执行多品种、多模式融合策略回测并返回明细、汇总与组合合计。"""
    summary: list[dict] = []
    all_trades: list[dict] = []
    portfolio_totals = {
        m: {"mode": m, "mode_name": FUSION_MODES[m]["name"], "net_rmb": 0.0, "intraday_max_dd_rmb": 0.0}
        for m in modes
    }
    if entry_lots is None and "s1-be" in modes:
        entry_lots = DEFAULT_FIXED_LOTS

    unique_products = list(dict.fromkeys(products))
    for product, daily, quarter in provider_inputs(data_dir, unique_products, provider, start, cutoff.normalize()):
        execution_quarters = {} if "s1-be" in modes else None
        hourly, market_info = prepare(
            daily, quarter, product, start, cutoff,
            strict_oi_match=(provider != "tdx"), execution_quarters=execution_quarters,
        )
        multiplier = float(get_multiplier(product) or 1.0)
        prov_sym = (
            tdx_symbol(product + "0", "weighted")[2]
            if provider == "tdx"
            else tq_symbol(product + "0", "weighted")
        )
        samples = {"full": hourly}
        if by_year:
            samples.update({str(year): frame for year, frame in hourly.groupby(hourly.index.year)})
        money_per_point = multiplier * (entry_lots or 1)
        for sample, bars in samples.items():
            for mode in modes:
                trades, mark, trace = replay_fusion(
                    bars, mode=mode, entry_lots=entry_lots, execution_quarters=execution_quarters,
                )
                stats = fusion_metrics(trades, mark, trace, multiplier=money_per_point)
                positions = trades + ([mark] if mark is not None else [])
                row = {
                    "product": product,
                    "name": PRODUCTS.get(product, product),
                    "sample": sample,
                    "mode": mode,
                    "mode_name": FUSION_MODES[mode]["name"],
                    "multiplier": multiplier,
                    "entry_lots": entry_lots,
                    "open_lots": mark["remaining_lots"] if mark else 0,
                    "half_exits": sum(t["half_cut_done"] for t in positions),
                    "provider": provider,
                    "provider_symbol": prov_sym,
                    **market_info,
                    "first_bar": bars.index[0],
                    "last_bar": bars.index[-1],
                    "sample_daily_bars": int((bars.index.strftime("%H:%M") == "15:00").sum()),
                    "sample_hourly_bars": len(bars),
                    **stats,
                }
                summary.append(row)
                if sample == "full":
                    total = portfolio_totals[mode]
                    for key in ("net_rmb", "intraday_max_dd_rmb"):
                        total[key] = round(total[key] + stats[key], 2)
                all_trades.extend(
                    {"product": product, "sample": sample, "mode": mode, **t,
                     "pnl_rmb": round(t["pnl_points"] * money_per_point, 2)}
                    for t in positions
                )
                print(json.dumps(row, ensure_ascii=False, default=str), flush=True)

    for tot in portfolio_totals.values():
        dd = tot["intraday_max_dd_rmb"]
        tot["return_dd_ratio"] = round(tot["net_rmb"] / dd, 2) if dd > 0 else None

    return summary, all_trades, portfolio_totals


def main() -> None:
    """解析命令行参数、执行融合回测并导出 CSV / JSON 报表。"""
    now = pd.Timestamp.now(tz="Asia/Shanghai").tz_localize(None)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=pd.Timestamp, default=now.normalize().replace(month=1, day=1))
    parser.add_argument("--end", type=pd.Timestamp, default=now.normalize(), help="北京时间截止日期（含当日）")
    parser.add_argument("--products", nargs="+", choices=PRODUCTS, default=DEFAULT_PRODUCTS)
    parser.add_argument("--provider", choices=("tdx", "tqsdk"), default="tdx")
    parser.add_argument("--mode", choices=(*FUSION_MODES, "both"), default="s1",
                        help="s1=融合守盈；s1-be=保本后减半；s2=融合奔跑；both=原版 S1 与 S2")
    parser.add_argument("--lots", type=int, default=DEFAULT_FIXED_LOTS,
                        help="每次开仓的整数手数，默认 %(default)s 手。S1 和 S1-BE 须为偶数。")
    parser.add_argument("--by-year", action="store_true", help="追加逐年从空仓开始的回测结果")
    parser.add_argument("--data-dir", type=Path, help="离线回放本地 <PRODUCT>_daily.csv 与 _15m.csv")
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    start = args.start.normalize()
    cutoff = min(now, args.end.normalize() + pd.Timedelta(days=1, nanoseconds=-1))
    if start > cutoff:
        parser.error("开始日期必须不晚于数据截止时间")
    if args.lots < 1 or (args.mode != "s2" and args.lots % 2):
        parser.error("开仓手数须为正整数，S1 须使用偶数手以精确减半")

    modes = ("s1", "s2") if args.mode == "both" else (args.mode,)
    entry_lots = args.lots
    summary, all_trades, totals = run_backtest(
        start=start,
        cutoff=cutoff,
        products=args.products,
        provider=args.provider,
        modes=modes,
        data_dir=args.data_dir,
        entry_lots=entry_lots,
        by_year=args.by_year,
    )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(args.output_dir / "fusion_trio_summary.csv", summary)
    write_csv(args.output_dir / "fusion_trio_trades.csv", all_trades)
    (args.output_dir / "fusion_trio_summary.json").write_text(
        json.dumps(
            {"start": start, "cutoff": cutoff, "entry_lots": entry_lots,
             "totals": list(totals.values()), "products": summary},
            ensure_ascii=False,
            default=str,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(json.dumps({"totals": list(totals.values())}, ensure_ascii=False, default=str), flush=True)


if __name__ == "__main__":
    main()
