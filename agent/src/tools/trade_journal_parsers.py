"""交易日志格式适配器。

每个解析器将一种券商导出格式标准化为 TradeRecord 列表。
支持：同花顺 (Tonghuashun)、东方财富 (Eastmoney)、富途 (Futu)、通用 CSV。

CSV 编码回退顺序：utf-8 → utf-8-sig → gbk → gb2312。
Excel (.xlsx/.xls) 通过 openpyxl/xlrd 内部始终以 utf-8 打开。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pandas as pd

FormatName = str  # "tonghuashun" | "eastmoney" | "futu" | "generic" | "unknown"

_A_SHARE_EXCHANGE_MAP = {
    # 前缀 → 后缀；沪市主板 + 科创板、深市主板 + 中小板 + 创业板、北交所
    ("6",): ".SH",
    ("0", "3"): ".SZ",
    ("4", "8"): ".BJ",
}

_BUY_TOKENS = {"buy", "b", "买入", "证券买入", "融资买入", "做多", "long"}
_SELL_TOKENS = {"sell", "s", "卖出", "证券卖出", "融券卖出", "做空", "short"}


@dataclass(frozen=True)
class TradeRecord:
    """标准化交易记录（不可变）。

    Attributes:
        datetime: ISO8601 时间戳，例如 "2026-01-15 09:35:00"。
        symbol: 交易所限定代码，例如 "600519.SH" / "AAPL" / "BTC-USDT"。
        name: 可读的品种名称。
        side: "buy" 或 "sell"。
        quantity: 成交数量。
        price: 成交价格。
        amount: 总金额（quantity * price，不含手续费）。
        fee: 总费用（佣金 + 印花税 + 过户费）。
        market: "china_a" / "us" / "hk" / "crypto" / "other"。
    """

    datetime: str
    symbol: str
    name: str
    side: str
    quantity: float
    price: float
    amount: float
    fee: float
    market: str


# ---------------- 文件加载 ----------------

def load_dataframe(path: str | Path) -> pd.DataFrame:
    """以编码回退方式将 CSV/Excel 文件加载为 DataFrame。

    Args:
        path: 文件路径（.csv/.xlsx/.xls）。

    Returns:
        解析后的 DataFrame，保留原始列名（未标准化）。

    Raises:
        FileNotFoundError: 文件不存在。
        ValueError: 不支持的扩展名或所有编码均失败。
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {p}")

    ext = p.suffix.lower()
    if ext in {".xlsx", ".xls"}:
        return pd.read_excel(p, dtype=str)
    if ext != ".csv":
        raise ValueError(f"Unsupported extension: {ext}")

    last_err: Exception | None = None
    for enc in ("utf-8", "utf-8-sig", "gbk", "gb2312"):
        try:
            return pd.read_csv(p, dtype=str, encoding=enc)
        except UnicodeDecodeError as exc:
            last_err = exc
    raise ValueError(f"Failed to decode CSV with utf-8/gbk/gb2312: {last_err}")


# ---------------- 格式检测 ----------------

def detect_format(df: pd.DataFrame) -> FormatName:
    """根据列名签名检测券商格式。

    Args:
        df: 从 load_dataframe 获取的原始 DataFrame。

    Returns:
        格式标识符；无匹配时返回 "unknown"（调用方仍可尝试 GenericCSVParser）。
    """
    cols = set(df.columns.astype(str))

    if {"成交时间", "证券代码", "操作"}.issubset(cols):
        return "tonghuashun"
    if {"买卖标志", "股票代码"}.issubset(cols) or {"买卖标志", "成交均价"}.issubset(cols):
        return "eastmoney"
    if {"Date", "Symbol", "Side"}.issubset(cols) or {"Date", "Symbol", "Direction"}.issubset(cols):
        return "futu"

    # 通用格式：包含时间/标的/方向提示的任意子集
    lowered = {c.lower() for c in cols}
    if any(c in lowered for c in ("datetime", "time", "date")) and any(
        c in lowered for c in ("symbol", "ticker", "code")
    ):
        return "generic"
    return "unknown"


# ---------------- 解析器 ----------------

def _normalize_side(raw: Any) -> str:
    """返回 'buy'/'sell'，默认回退为 'buy'。"""
    s = str(raw).strip().lower()
    if s in _SELL_TOKENS or any(tok in s for tok in _SELL_TOKENS):
        return "sell"
    return "buy"


def _qualify_a_share(code: str) -> str:
    """为裸 A 股代码追加 .SH/.SZ/.BJ 后缀。"""
    code = str(code).strip().zfill(6)
    if "." in code:
        return code.upper()
    first = code[0]
    for prefixes, suffix in _A_SHARE_EXCHANGE_MAP.items():
        if first in prefixes:
            return code + suffix
    return code


def _to_float(val: Any, default: float = 0.0) -> float:
    """安全转换为浮点数；失败时返回默认值。"""
    if val is None:
        return default
    try:
        s = str(val).replace(",", "").strip()
        return float(s) if s else default
    except (ValueError, TypeError):
        return default


def parse_tonghuashun(df: pd.DataFrame) -> list[TradeRecord]:
    """解析同花顺导出文件。

    预期列：成交时间、证券代码、证券名称、操作、成交数量、成交价格、
    成交金额、手续费、印花税、过户费。
    """
    records: list[TradeRecord] = []
    for _, row in df.iterrows():
        qty = _to_float(row.get("成交数量"))
        price = _to_float(row.get("成交价格"))
        amount = _to_float(row.get("成交金额")) or qty * price
        fee = _to_float(row.get("手续费")) + _to_float(row.get("印花税")) + _to_float(row.get("过户费"))
        records.append(TradeRecord(
            datetime=str(row.get("成交时间", "")).strip(),
            symbol=_qualify_a_share(row.get("证券代码", "")),
            name=str(row.get("证券名称", "")).strip(),
            side=_normalize_side(row.get("操作")),
            quantity=qty,
            price=price,
            amount=amount,
            fee=fee,
            market="china_a",
        ))
    return records


def parse_eastmoney(df: pd.DataFrame) -> list[TradeRecord]:
    """解析东方财富导出文件。

    预期列：成交日期 (YYYYMMDD)、成交时间 (HH:MM:SS)、股票代码、
    股票名称、买卖标志 (B/S)、成交数量、成交均价、成交金额、佣金、印花税。
    """
    records: list[TradeRecord] = []
    for _, row in df.iterrows():
        raw_date = str(row.get("成交日期", "")).strip()
        raw_time = str(row.get("成交时间", "")).strip()
        if len(raw_date) == 8 and raw_date.isdigit():
            iso_date = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
        else:
            iso_date = raw_date
        dt = f"{iso_date} {raw_time}".strip()
        qty = _to_float(row.get("成交数量"))
        price = _to_float(row.get("成交均价"))
        amount = _to_float(row.get("成交金额")) or qty * price
        fee = _to_float(row.get("佣金")) + _to_float(row.get("印花税"))
        records.append(TradeRecord(
            datetime=dt,
            symbol=_qualify_a_share(row.get("股票代码", "")),
            name=str(row.get("股票名称", "")).strip(),
            side=_normalize_side(row.get("买卖标志")),
            quantity=qty,
            price=price,
            amount=amount,
            fee=fee,
            market="china_a",
        ))
    return records


def _futu_market(symbol: str, market_hint: str) -> str:
    """从标的/市场列推断市场。"""
    hint = market_hint.strip().lower()
    if hint in {"hk", "us", "cn"}:
        return {"hk": "hk", "us": "us", "cn": "china_a"}[hint]
    if symbol.endswith(".HK"):
        return "hk"
    if symbol.isalpha() or "." not in symbol:
        return "us"
    return "other"


def parse_futu(df: pd.DataFrame) -> list[TradeRecord]:
    """解析富途导出文件（英文表头，港股+美股混合）。

    预期列：Date、Time、Symbol、Name、Side、Quantity、Price、
    Amount、Commission、Platform Fee、Market（可选）。
    """
    records: list[TradeRecord] = []
    for _, row in df.iterrows():
        date = str(row.get("Date", "")).strip()
        time = str(row.get("Time", "")).strip()
        dt = f"{date} {time}".strip()
        symbol = str(row.get("Symbol", "")).strip().upper()
        qty = _to_float(row.get("Quantity"))
        price = _to_float(row.get("Price"))
        amount = _to_float(row.get("Amount")) or qty * price
        fee = _to_float(row.get("Commission")) + _to_float(row.get("Platform Fee"))
        records.append(TradeRecord(
            datetime=dt,
            symbol=symbol,
            name=str(row.get("Name", "")).strip(),
            side=_normalize_side(row.get("Side") if "Side" in df.columns else row.get("Direction")),
            quantity=qty,
            price=price,
            amount=amount,
            fee=fee,
            market=_futu_market(symbol, str(row.get("Market", ""))),
        ))
    return records


def parse_generic(df: pd.DataFrame) -> list[TradeRecord]:
    """解析使用小写英文表头的通用 CSV。

    列名匹配不区分大小写。预期（括号内为别名）：
        datetime (time/date+time)、symbol (ticker/code)、name、side (direction)、
        quantity (qty/size)、price、amount (value/notional)、fee (commission)。
    """
    colmap: dict[str, str] = {}
    for col in df.columns:
        key = str(col).strip().lower()
        colmap[key] = col

    def pick(*names: str) -> str | None:
        for n in names:
            if n in colmap:
                return colmap[n]
        return None

    dt_col = pick("datetime", "time")
    date_col = pick("date")
    sym_col = pick("symbol", "ticker", "code")
    name_col = pick("name", "instrument")
    side_col = pick("side", "direction", "action")
    qty_col = pick("quantity", "qty", "size", "volume")
    price_col = pick("price")
    amount_col = pick("amount", "value", "notional")
    fee_col = pick("fee", "commission", "fees")

    records: list[TradeRecord] = []
    for _, row in df.iterrows():
        if dt_col:
            dt = str(row.get(dt_col, "")).strip()
        elif date_col:
            dt = str(row.get(date_col, "")).strip()
        else:
            dt = ""
        symbol = str(row.get(sym_col, "")).strip() if sym_col else ""
        qty = _to_float(row.get(qty_col)) if qty_col else 0.0
        price = _to_float(row.get(price_col)) if price_col else 0.0
        amount = _to_float(row.get(amount_col)) if amount_col else qty * price
        fee = _to_float(row.get(fee_col)) if fee_col else 0.0
        market = _infer_market_from_symbol(symbol)
        records.append(TradeRecord(
            datetime=dt,
            symbol=symbol.upper(),
            name=str(row.get(name_col, "")).strip() if name_col else "",
            side=_normalize_side(row.get(side_col) if side_col else "buy"),
            quantity=qty,
            price=price,
            amount=amount or qty * price,
            fee=fee,
            market=market,
        ))
    return records


def _infer_market_from_symbol(symbol: str) -> str:
    """从标的字符串尽力推断市场。"""
    s = symbol.upper()
    if s.endswith(".HK"):
        return "hk"
    if s.endswith(".SH") or s.endswith(".SZ") or s.endswith(".BJ"):
        return "china_a"
    if "-" in s and any(quote in s for quote in ("USDT", "USDC", "BTC", "USD")):
        return "crypto"
    if s.isalpha():
        return "us"
    return "other"


_PARSERS = {
    "tonghuashun": parse_tonghuashun,
    "eastmoney": parse_eastmoney,
    "futu": parse_futu,
    "generic": parse_generic,
}


def parse_file(path: str | Path) -> tuple[FormatName, list[TradeRecord]]:
    """端到端：加载文件、检测格式、解析。

    Args:
        path: 文件路径。

    Returns:
        (format_name, records)。检测为 unknown 但列可解析时回退到 generic；
        否则抛出 ValueError。

    Raises:
        ValueError: 未知格式且无可用列。
    """
    df = load_dataframe(path)
    fmt = detect_format(df)
    if fmt == "unknown":
        try:
            records = parse_generic(df)
            if records and records[0].symbol:
                return "generic", records
        except Exception:
            pass
        raise ValueError(f"Unrecognized trade journal format. Columns: {list(df.columns)}")
    return fmt, _PARSERS[fmt](df)


def records_to_dataframe(records: list[TradeRecord]) -> pd.DataFrame:
    """将记录转换为标准化 DataFrame（datetime 列已解析）。"""
    if not records:
        return pd.DataFrame(columns=[f.name for f in TradeRecord.__dataclass_fields__.values()])
    df = pd.DataFrame([asdict(r) for r in records])
    df["datetime"] = pd.to_datetime(df["datetime"], errors="coerce")
    return df.sort_values("datetime").reset_index(drop=True)
