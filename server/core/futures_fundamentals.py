"""Domestic futures fundamentals via AkShare: position ranks, warehouse receipts, and spot basis."""
from __future__ import annotations

import datetime as dt
import logging
import math
import re
from zoneinfo import ZoneInfo

import akshare as ak
import pandas as pd

from .tq_provider import EXCHANGES
from .tdx_provider import fetch_tdx_contracts

logger = logging.getLogger(__name__)

ROOT_TO_CN = {
    "JM": "焦煤", "J": "焦炭", "I": "铁矿石", "RB": "螺纹钢", "HC": "热轧卷板",
    "FU": "燃料油", "LU": "低硫燃料油", "SC": "原油", "BU": "沥青", "MA": "甲醇",
    "EG": "乙二醇", "EB": "苯乙烯", "PP": "聚丙烯", "L": "塑料", "V": "PVC",
    "TA": "PTA", "PF": "短纤", "FG": "玻璃", "SA": "纯碱", "UR": "尿素",
    "P": "棕榈油", "Y": "豆油", "OI": "菜油", "M": "豆粕", "RM": "菜粕",
    "A": "豆一", "C": "玉米", "CF": "棉花", "SR": "白糖", "AP": "苹果",
    "CU": "沪铜", "AL": "沪铝", "ZN": "沪锌", "NI": "沪镍", "SN": "沪锡",
    "AU": "沪金", "AG": "沪银", "LC": "碳酸锂", "SI": "工业硅", "EC": "集运欧线",
}


SHFE_RECEIPT_NAMES = {
    "CU": "铜", "AL": "铝", "ZN": "锌", "PB": "铅", "NI": "镍", "SN": "锡",
    "AU": "黄金", "AG": "白银", "AO": "氧化铝", "AD": "铸造铝合金",
    "RU": "天然橡胶", "BR": "丁二烯橡胶", "SP": "纸浆", "OP": "胶版印刷纸",
    "BU": "石油沥青", "WR": "线材", "SS": "不锈钢", "SC": "中质含硫原油",
    "NR": "20号胶", "BC": "铜(BC)",
}


def _resolve_exchange(root: str) -> str:
    return next((ex for ex, products in EXCHANGES.items() if root in products.split()), "")


def _instrument(symbol: str, now: dt.datetime) -> tuple[str, str, str]:
    match = re.fullmatch(r"(?:([A-Z]+)\.)?([A-Z]+)(\d*)", symbol.strip().upper())
    if not match:
        raise ValueError("无效的期货品种或合约代码")
    prefix, root, suffix = match.groups()
    exchange = _resolve_exchange(root)
    if not exchange or (prefix and prefix != exchange):
        raise ValueError("期货品种或交易所无效")
    if suffix in ("", "0"):
        return root, exchange, f"{root}0"
    if exchange == "CZCE" and len(suffix) == 3:
        # 郑商所原生 YMM 转接口使用的 YYMM，按最近的交割年份处理跨十年。
        year = now.year + ((int(suffix[0]) - now.year + 4) % 10 - 4)
        suffix = f"{year % 100:02d}{suffix[1:]}"
    if not re.fullmatch(r"\d{2}(0[1-9]|1[0-2])", suffix):
        raise ValueError("合约月份无效，请使用四位年月，例如 JM2610")
    return root, exchange, f"{root}{suffix}"


def _number(value) -> float | None:
    try:
        number = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _resolve_active_contract(root: str, now: dt.datetime) -> str | None:
    month = now.strftime("%y%m")
    choices = [item for item in fetch_tdx_contracts(f"{root}0") if item["value"] >= month]
    latest = max((item.get("quote_date") or "" for item in choices), default="")
    candidates = []
    for item in choices:
        interest = _number(item.get("open_interest"))
        if (item.get("quote_date") or "") == latest and interest is not None and interest > 0:
            candidates.append((interest, item["value"], item["symbol"]))
    if not candidates:
        return None
    # 同一天的实时持仓量才可比，排除已经停止报价的到期合约。持仓相同优先近月。
    return min(candidates, key=lambda entry: (-entry[0], entry[1]))[2]


def _rank_side(frame, name, position, change, label):
    if frame is None or frame.empty:
        return None
    rank = pd.to_numeric(frame["rank"] if "rank" in frame else frame["名次"], errors="coerce")
    top = frame.loc[rank.between(1, 20), [name, position, change]].copy()
    top.columns = ["会员简称", label, "比上交易增减"]
    for column in (label, "比上交易增减"):
        top[column] = top[column].map(_number)
    top = top.dropna(subset=["会员简称", label])
    if top.empty:
        return None
    changes = top["比上交易增减"].dropna()
    movers = top.loc[changes.abs().nlargest(3).index]
    return int(top[label].sum()), int(changes.sum()), movers.to_dict(orient="records")


def _exchange_ranks(contract, root, exchange, day):
    if exchange == "CZCE":
        ranks = ak.get_rank_table_czce(date=day)
        symbols = (contract, root + contract[-3:])
    else:
        method = {
            "SHFE": ak.get_shfe_rank_table, "INE": ak.get_shfe_rank_table,
            "DCE": ak.futures_dce_position_rank, "CFFEX": ak.get_cffex_rank_table,
            "GFEX": ak.futures_gfex_position_rank,
        }.get(exchange)
        if method is None:
            return None, None
        ranks = method(date=day, vars_list=[root])
        symbols = (contract,)
    if not isinstance(ranks, dict):
        return None, None
    frame = next((data for key, data in ranks.items() if str(key).upper() in symbols), None)
    return (
        _rank_side(frame, "long_party_name", "long_open_interest", "long_open_interest_chg", "多单持仓"),
        _rank_side(frame, "short_party_name", "short_open_interest", "short_open_interest_chg", "空单持仓"),
    )


def _fetch_position_rank(contract: str, now_dt: dt.datetime) -> dict | None:
    match = re.fullmatch(r"([A-Z]+)\d{2}(0[1-9]|1[0-2])", contract)
    if not match:
        return None
    root = match[1]
    exchange = _resolve_exchange(root)
    for back in range(6):
        day = (now_dt - dt.timedelta(days=back)).date()
        if day.weekday() >= 5:
            continue
        d_str = day.strftime("%Y%m%d")
        long = short = None
        try:
            long, short = _exchange_ranks(contract, root, exchange, d_str)
        except Exception:
            logger.debug("交易所席位数据不可用 %s %s", contract, d_str, exc_info=True)
        if long is None or short is None:
            try:
                long, short = (
                    _rank_side(ak.futures_hold_pos_sina(symbol=label, contract=contract, date=d_str),
                               "会员简称", label, "比上交易增减", label)
                    for label in ("多单持仓", "空单持仓")
                )
            except Exception:
                logger.debug("新浪席位数据不可用 %s %s", contract, d_str, exc_info=True)
        if long is not None and short is not None:
            return {
                "contract": contract, "date": d_str,
                "top20_long": long[0], "top20_long_chg": long[1],
                "top20_short": short[0], "top20_short_chg": short[1],
                "net_long": long[0] - short[0], "net_long_chg": long[1] - short[1],
                "top3_long_movers": long[2], "top3_short_movers": short[2],
            }
    return None


def _czce_receipt(report: dict, root: str) -> dict | None:
    frame = report.get("PTA" if root == "TA" and "PTA" in report else root)
    if frame is None or frame.empty:
        return None
    id_column = next((col for col in ("仓库编号", "厂库编号") if col in frame), None)
    if not id_column:
        return None
    totals = frame.loc[frame[id_column].astype(str).str.strip() == "总计"]
    if len(totals) != 1:
        return None
    row = totals.iloc[0]
    if "仓单数量" in row:
        inventory = _number(row["仓单数量"])
    else:
        # 甲醇、PTA 的总计行分别列示两种税态，表尾还可能附有注释行。
        amounts = [_number(row.get(key)) for key in ("仓单数量(完税)", "仓单数量(保税)")]
        inventory = sum(amounts) if None not in amounts else None
    if inventory is None:
        return None
    return {"inventory": inventory, "change": _number(row.get("当日增减")),
            "valid_forecast": _number(row.get("有效预报"))}


def _shfe_receipt(report: dict, product_name: str) -> dict | None:
    # 交易所按品种分表，部分品种将仓库、厂库拆为两表。
    names = [product_name] if product_name in report else [
        key for key in (product_name + "仓库", product_name + "厂库") if key in report
    ]
    quantities, changes = [], []
    for name in names:
        frame = report[name]
        if frame.empty:
            return None
        status = frame["ROWSTATUS"].astype(str)
        totals = frame[(status == "2") & (frame["WHABBRNAME"].str.strip() == "总计")]
        rows = totals if len(totals) == 1 else frame[status == "0"]
        if rows.empty:
            return None
        quantities.extend(_number(value) for value in rows["WRTWGHTS"])
        changes.extend(_number(value) for value in rows["WRTCHANGE"])
    if not quantities or None in quantities:
        return None
    return {"inventory": sum(quantities), "change": sum(changes) if None not in changes else None}


def _fetch_warehouse_inventory(root: str, cn_name: str | None, exchange: str, now_dt: dt.datetime) -> dict | None:
    inventory = None
    code = root if exchange in ("CZCE", "CFFEX") else root.lower()
    for candidate in (code, cn_name):
        if not candidate:
            continue
        try:
            frame = ak.futures_inventory_em(symbol=candidate)
            if frame is not None and not frame.empty:
                last = frame.iloc[-1]
                amount = _number(last["库存"])
                if amount is not None and pd.notna(last["日期"]):
                    inventory = {"source": "eastmoney_inventory", "date": str(last["日期"]),
                                 "inventory": amount, "change": _number(last["增减"])}
                    break
        except Exception:
            logger.debug("库存接口不可用 %s", candidate, exc_info=True)

    if exchange == "CZCE":
        receipt_source = "czce_receipt"
        receipt_fn = ak.futures_warehouse_receipt_czce
        parse, key = _czce_receipt, root
    elif exchange in ("SHFE", "INE") and (root in SHFE_RECEIPT_NAMES or cn_name):
        receipt_source = "shfe_receipt"
        receipt_fn = ak.futures_shfe_warehouse_receipt
        parse, key = _shfe_receipt, SHFE_RECEIPT_NAMES.get(root, cn_name)
    else:
        return inventory

    for back in range(5):
        day = (now_dt - dt.timedelta(days=back)).date()
        if inventory and day.isoformat() < inventory["date"]:
            break
        if day.weekday() >= 5:
            continue
        try:
            values = parse(receipt_fn(date=day.strftime("%Y%m%d")), key)
            if values is not None:
                return {"source": receipt_source, "date": day.isoformat(), **values}
        except Exception:
            logger.debug("仓单日报不可用 %s %s", root, day, exc_info=True)
    return inventory


def _fetch_spot_basis(cn_name: str | None) -> dict | None:
    if not cn_name:
        return None
    fn = getattr(ak, "futures_spot_sys", None)
    if fn is None:
        return None
    try:
        df_b = fn(symbol=cn_name, indicator="主力基差")
        if df_b is None or df_b.dropna().empty:
            return None
        valid_b = df_b.dropna().tail(5)
        last_b = valid_b.iloc[-1]
        basis_res = {
            "latest_date": str(last_b["日期"]),
            "main_basis": round(float(last_b["主力基差"]), 2),
            "recent_5": valid_b.to_dict(orient="records"),
        }
    except Exception:
        logger.debug("主力基差不可用 %s", cn_name, exc_info=True)
        return None
    try:
        df_m = fn(symbol=cn_name, indicator="市场价格")
        if df_m is not None and not df_m.dropna().empty:
            last_m = df_m.dropna().iloc[-1]
            basis_res["spot_price"] = float(last_m["现货价格"])
            basis_res["main_price"] = float(last_m["主力合约"])
            basis_res["near_price"] = float(last_m["最近合约"])
            basis_res["spot_date"] = str(last_m["日期"])
    except Exception:
        logger.debug("期现价格不可用 %s", cn_name, exc_info=True)
    return basis_res


def fetch_futures_fundamentals(symbol: str, contract: str | None = None) -> dict:
    """获取国内期货前20席位多空持仓、仓单/库存及期现基差快照。"""
    now_dt = dt.datetime.now(ZoneInfo("Asia/Shanghai"))
    root, exchange, selected = _instrument(symbol, now_dt)
    if contract is not None and contract.strip():
        requested = contract.strip()
        contract_root, _, selected = _instrument(f"{root}{requested}" if requested.isdigit() else requested, now_dt)
        if contract_root != root or selected == f"{root}0":
            raise ValueError("具体合约须与所选品种一致，例如 JM0 与 JM2610")

    reasons = {}
    active_contract = selected
    if selected == f"{root}0":
        try:
            active_contract = _resolve_active_contract(root, now_dt)
            if not active_contract:
                reasons["position_rank"] = "未找到有最新持仓量的具体合约"
        except (ValueError, OSError):
            logger.debug("通达信合约列表不可用 %s", root, exc_info=True)
            active_contract = None
            reasons["position_rank"] = "通达信合约行情暂不可用"
    cn_name = ROOT_TO_CN.get(root)
    result = {
        "symbol": symbol,
        "root": root,
        "name": cn_name,
        "exchange": exchange,
        "active_contract": active_contract,
        "position_rank": _fetch_position_rank(active_contract, now_dt) if active_contract else None,
        "warehouse_inventory": _fetch_warehouse_inventory(root, cn_name, exchange, now_dt),
        "spot_basis": _fetch_spot_basis(cn_name),
    }
    if result["position_rank"] is None:
        reasons.setdefault("position_rank", "近期未取得该合约的多空席位数据")
    if result["warehouse_inventory"] is None:
        reasons["warehouse_inventory"] = "未取得该品种的库存或仓单日报"
    if result["spot_basis"] is None:
        reasons["spot_basis"] = "未取得该品种的现货基差" if cn_name else "尚未配置该品种的现货基差名称"
    return {**result, "unavailable_reasons": reasons}
