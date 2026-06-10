"""Tushare 基本面数据提供者，具有时点安全保护。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Iterable

import pandas as pd

TUSHARE_TOKEN_PLACEHOLDERS = {"", "your-tushare-token"}


class DataProviderError(Exception):
    """基本面提供者失败的基础错误。"""


class UnknownTableError(DataProviderError):
    """当请求的基本面表不受支持时抛出。"""


class SchemaValidationError(DataProviderError):
    """当提供者输出缺少必需列时抛出。"""


@dataclass(frozen=True)
class ColumnSchema:
    """提供者表的机器可读列元数据。"""

    name: str
    dtype: str
    required: bool = False


@dataclass(frozen=True)
class TableSchema:
    """Tushare 基本面表的机器可读元数据。"""

    name: str
    api_name: str
    point_in_time_column: str
    columns: tuple[ColumnSchema, ...]

    @property
    def required_columns(self) -> tuple[str, ...]:
        return tuple(column.name for column in self.columns if column.required)


_SCHEMAS: dict[str, TableSchema] = {
    "balancesheet": TableSchema(
        name="balancesheet",
        api_name="balancesheet",
        point_in_time_column="f_ann_date",
        columns=(
            ColumnSchema("ts_code", "str", required=True),
            ColumnSchema("ann_date", "date", required=True),
            ColumnSchema("f_ann_date", "date", required=False),
            ColumnSchema("end_date", "date", required=True),
            ColumnSchema("total_assets", "float"),
            ColumnSchema("total_liab", "float"),
            ColumnSchema("total_hldr_eqy_exc_min_int", "float"),
        ),
    ),
    "cashflow": TableSchema(
        name="cashflow",
        api_name="cashflow",
        point_in_time_column="f_ann_date",
        columns=(
            ColumnSchema("ts_code", "str", required=True),
            ColumnSchema("ann_date", "date", required=True),
            ColumnSchema("f_ann_date", "date", required=False),
            ColumnSchema("end_date", "date", required=True),
            ColumnSchema("net_profit", "float"),
            ColumnSchema("n_cashflow_act", "float"),
            ColumnSchema("c_cash_equ_end_period", "float"),
        ),
    ),
    "fina_indicator": TableSchema(
        name="fina_indicator",
        api_name="fina_indicator",
        point_in_time_column="ann_date",
        columns=(
            ColumnSchema("ts_code", "str", required=True),
            ColumnSchema("ann_date", "date", required=True),
            ColumnSchema("end_date", "date", required=True),
            ColumnSchema("eps", "float"),
            ColumnSchema("grossprofit_margin", "float"),
            ColumnSchema("netprofit_margin", "float"),
            ColumnSchema("roe", "float"),
            ColumnSchema("debt_to_assets", "float"),
        ),
    ),
    "income": TableSchema(
        name="income",
        api_name="income",
        point_in_time_column="f_ann_date",
        columns=(
            ColumnSchema("ts_code", "str", required=True),
            ColumnSchema("ann_date", "date", required=True),
            ColumnSchema("f_ann_date", "date", required=False),
            ColumnSchema("end_date", "date", required=True),
            ColumnSchema("total_revenue", "float"),
            ColumnSchema("revenue", "float"),
            ColumnSchema("operate_profit", "float"),
            ColumnSchema("n_income", "float"),
        ),
    ),
}


class TushareFundamentalProvider:
    """Tushare 财务报表表的小型 DataProvider 契约。"""

    def __init__(self, api: Any | None = None) -> None:
        if api is None:
            import tushare as ts

            token = os.getenv("TUSHARE_TOKEN", "").strip()
            if token in TUSHARE_TOKEN_PLACEHOLDERS:
                token = ""
            api = ts.pro_api(token)
        self.api = api

    def list_tables(self) -> list[str]:
        """以稳定顺序返回支持的基本面表。"""
        return sorted(_SCHEMAS)

    def describe_table(self, table: str) -> TableSchema:
        """返回支持的表的元数据模式。"""
        try:
            return _SCHEMAS[table]
        except KeyError as exc:
            raise UnknownTableError(f"Unsupported Tushare fundamental table: {table}") from exc

    def query_fundamentals(
        self,
        table: str,
        codes: Iterable[str],
        *,
        as_of: str | pd.Timestamp,
        periods: Iterable[str] | None = None,
        fields: Iterable[str] | None = None,
    ) -> pd.DataFrame:
        """查询基本面表并过滤掉在 ``as_of`` 之前未发布的行。"""
        schema = self.describe_table(table)
        requested_periods = set(periods or [])
        frames: list[pd.DataFrame] = []

        api_method = getattr(self.api, schema.api_name, None)
        if api_method is None:
            raise DataProviderError(f"Tushare API object has no method: {schema.api_name}")

        for code in codes:
            frame = api_method(ts_code=code, period=None)
            if frame is not None and not frame.empty:
                frames.append(frame.copy())

        if not frames:
            return self._empty_frame(schema, fields)

        result = pd.concat(frames, ignore_index=True)
        self._validate_schema(schema, result)

        if requested_periods:
            result = result[result["end_date"].astype(str).isin(requested_periods)]

        pit_column = schema.point_in_time_column
        if pit_column not in result.columns or result[pit_column].isna().all():
            pit_column = "ann_date"
        as_of_date = _parse_tushare_date(as_of)
        pit_values = result[pit_column]
        if pit_column != "ann_date" and "ann_date" in result.columns:
            pit_values = pit_values.where(pit_values.notna(), result["ann_date"])
        pit_dates = pit_values.map(_parse_tushare_date)
        result = result[pit_dates <= as_of_date]

        output_columns = self._output_columns(schema, result, fields)
        result = result.loc[:, output_columns].sort_values(["ts_code", "end_date"]).reset_index(drop=True)
        return result

    def _validate_schema(self, schema: TableSchema, frame: pd.DataFrame) -> None:
        missing = [column for column in schema.required_columns if column not in frame.columns]
        if missing:
            raise SchemaValidationError(f"{schema.name} missing required columns: {', '.join(missing)}")

    def _output_columns(
        self,
        schema: TableSchema,
        frame: pd.DataFrame,
        fields: Iterable[str] | None,
    ) -> list[str]:
        identity = ["ts_code", "end_date", "ann_date"]
        if schema.point_in_time_column in frame.columns and schema.point_in_time_column not in identity:
            identity.append(schema.point_in_time_column)
        wanted = identity + list(fields or [])
        return [column for column in dict.fromkeys(wanted) if column in frame.columns]

    def _empty_frame(self, schema: TableSchema, fields: Iterable[str] | None) -> pd.DataFrame:
        columns = self._output_columns(schema, pd.DataFrame(columns=[c.name for c in schema.columns]), fields)
        return pd.DataFrame(columns=columns)


def _parse_tushare_date(value: str | pd.Timestamp) -> pd.Timestamp:
    """解析 Tushare 的 YYYYMMDD 字符串及常见的时间戳/日期字符串。"""
    if isinstance(value, pd.Timestamp):
        return value.normalize()
    text = str(value)
    if len(text) == 8 and text.isdigit():
        return pd.to_datetime(text, format="%Y%m%d")
    return pd.to_datetime(text).normalize()


def enrich_price_frames_with_fundamentals(
    data_map: dict[str, pd.DataFrame],
    provider: TushareFundamentalProvider,
    fields_by_table: dict[str, Iterable[str]],
    *,
    as_of: str | pd.Timestamp,
    periods: Iterable[str] | None = None,
) -> dict[str, pd.DataFrame]:
    """将时点安全的基本面快照附加到日线价格数据帧。

    基本面列以其表名为前缀，例如 ``income_total_revenue`` 和
    ``fina_indicator_roe``。每行数据仅在其公告/披露日期
    及之后才可见。
    """
    if not data_map or not fields_by_table:
        return data_map

    enriched = {code: frame.copy() for code, frame in data_map.items()}
    codes = list(enriched)

    for table, fields in fields_by_table.items():
        field_list = list(fields or [])
        fundamentals = provider.query_fundamentals(
            table,
            codes,
            as_of=as_of,
            periods=periods,
            fields=field_list,
        )
        if fundamentals.empty:
            continue

        schema = provider.describe_table(table)
        pit_column = schema.point_in_time_column
        if pit_column not in fundamentals.columns or fundamentals[pit_column].isna().all():
            pit_column = "ann_date"

        for code, frame in enriched.items():
            rows = fundamentals[fundamentals["ts_code"] == code].copy()
            if rows.empty or frame.empty:
                continue

            pit_values = rows[pit_column]
            if pit_column != "ann_date" and "ann_date" in rows.columns:
                pit_values = pit_values.where(pit_values.notna(), rows["ann_date"])
            rows["_pit_date"] = pit_values.map(_parse_tushare_date)
            rows = rows.dropna(subset=["_pit_date"]).sort_values("_pit_date")
            if rows.empty:
                continue

            value_columns = [column for column in rows.columns if column not in {"ts_code", "_pit_date"}]
            right = rows[["_pit_date", *value_columns]].rename(
                columns={column: f"{table}_{column}" for column in value_columns}
            )

            left = frame.copy()
            original_index = left.index
            left["_trade_date"] = pd.to_datetime(left.index).normalize()
            left["_original_order"] = range(len(left))

            merged = pd.merge_asof(
                left.sort_values("_trade_date"),
                right.sort_values("_pit_date"),
                left_on="_trade_date",
                right_on="_pit_date",
                direction="backward",
            )
            merged = merged.sort_values("_original_order").drop(
                columns=["_trade_date", "_original_order", "_pit_date"]
            )
            merged.index = original_index
            enriched[code] = merged

    return enriched
