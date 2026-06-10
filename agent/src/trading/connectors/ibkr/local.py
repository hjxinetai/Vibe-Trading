"""通过 TWS / IB Gateway 的本地只读盈透证券连接器。

本模块仅连接到用户自有的本地 TWS 或 IB Gateway 会话。它不处理 IBKR 凭据，
不直接与云券商端点通信，也不暴露任何下单方法。
"""

from __future__ import annotations

import json
import socket
from dataclasses import asdict, dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Iterable, Mapping

from src.config.paths import get_runtime_root

CONFIG_FILENAME = "ibkr-local.json"

DEFAULT_ENDPOINTS: tuple[dict[str, Any], ...] = (
    {"profile": "paper", "label": "TWS Paper", "host": "127.0.0.1", "port": 7497},
    {"profile": "paper", "label": "IB Gateway Paper", "host": "127.0.0.1", "port": 4002},
    {"profile": "live-readonly", "label": "TWS Live", "host": "127.0.0.1", "port": 7496},
    {"profile": "live-readonly", "label": "IB Gateway Live", "host": "127.0.0.1", "port": 4001},
)

PROFILE_DEFAULT_PORTS = {
    "paper": 7497,
    "live-readonly": 7496,
}


class IBKRDependencyError(RuntimeError):
    """当可选的 ``ib_async`` 包未安装时抛出。"""


class IBKRConnectionError(RuntimeError):
    """当无法建立本地 TWS / IB Gateway 连接时抛出。"""


class IBKRProfileMismatchError(RuntimeError):
    """当模拟配置文件似乎连接到了实盘账户时抛出。"""


@dataclass(frozen=True)
class IBKRLocalConfig:
    """本地 TWS / IB Gateway 连接设置。

    参数:
        host: TWS / IB Gateway 监听的本地主机地址。
        port: Socket API 端口。TWS模拟默认为 7497。
        client_id: TWS API 客户端ID。
        profile: ``paper`` 或 ``live-readonly``。
        account: 可选的账户代码，用于过滤请求。
        timeout: 连接超时时间（秒）。
        readonly: 当SDK支持时始终传入 true。
    """

    host: str = "127.0.0.1"
    port: int = 7497
    client_id: int = 77
    profile: str = "paper"
    account: str | None = None
    timeout: float = 8.0
    readonly: bool = True

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None = None) -> "IBKRLocalConfig":
        """从类JSON映射构建配置。

        参数:
            data: 包含配置字段任意子集的映射。

        返回:
            规范化后的配置。
        """
        payload = dict(data or {})
        profile = str(payload.get("profile") or "paper").strip().lower()
        if profile not in PROFILE_DEFAULT_PORTS:
            raise ValueError("profile must be 'paper' or 'live-readonly'")
        default_port = PROFILE_DEFAULT_PORTS[profile]
        return cls(
            host=str(payload.get("host") or "127.0.0.1").strip(),
            port=int(payload.get("port") or default_port),
            client_id=int(payload.get("client_id", payload.get("clientId", 77))),
            profile=profile,
            account=_clean_optional_str(payload.get("account")),
            timeout=float(payload.get("timeout") or 8.0),
            readonly=bool(payload.get("readonly", True)),
        )

    def with_overrides(
        self,
        *,
        host: str | None = None,
        port: int | None = None,
        client_id: int | None = None,
        profile: str | None = None,
        account: str | None = None,
    ) -> "IBKRLocalConfig":
        """返回应用了CLI/工具覆盖项的副本。"""
        payload = asdict(self)
        if profile is not None:
            payload["profile"] = profile
            if port is None:
                payload["port"] = PROFILE_DEFAULT_PORTS[profile]
        if host is not None:
            payload["host"] = host
        if port is not None:
            payload["port"] = port
        if client_id is not None:
            payload["client_id"] = client_id
        if account is not None:
            payload["account"] = account
        return IBKRLocalConfig.from_mapping(payload)


def config_path() -> Path:
    """返回用户级IBKR本地配置路径。"""
    return get_runtime_root() / CONFIG_FILENAME


def load_config() -> IBKRLocalConfig:
    """从 ``~/.vibe-trading/ibkr-local.json`` 加载本地IBKR设置。"""
    path = config_path()
    if not path.exists():
        return IBKRLocalConfig()
    try:
        return IBKRLocalConfig.from_mapping(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid IBKR local config at {path}: {exc}") from exc


def save_config(config: IBKRLocalConfig) -> Path:
    """持久化本地IBKR设置。

    参数:
        config: 要写入的设置。

    返回:
        配置文件路径。
    """
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


def ib_async_available() -> bool:
    """返回可选的 ``ib_async`` SDK 是否可导入。"""
    try:
        _require_ib_async()
        return True
    except IBKRDependencyError:
        return False


def check_local_status(
    config: IBKRLocalConfig | None = None,
    *,
    scan: bool = True,
) -> dict[str, Any]:
    """检查本地端口和SDK就绪状态。

    参数:
        config: 可选的目标配置。
        scan: 是否扫描默认的本地端口。

    返回:
        可JSON序列化的健康报告。
    """
    cfg = config or load_config()
    report: dict[str, Any] = {
        "status": "ok",
        "config": asdict(cfg),
        "sdk": {"package": "ib_async", "installed": ib_async_available()},
    }
    if scan:
        report["ports"] = scan_default_ports()

    target_open = tcp_port_open(cfg.host, cfg.port)
    report["target"] = {
        "host": cfg.host,
        "port": cfg.port,
        "open": target_open,
    }
    if not target_open:
        report["status"] = "error"
        report["error"] = (
            f"No TWS / IB Gateway socket is listening at {cfg.host}:{cfg.port}. "
            "Open TWS or IB Gateway, log in, and enable API socket clients."
        )
        return report

    if not report["sdk"]["installed"]:
        report["status"] = "error"
        report["error"] = "Optional dependency missing: install with `pip install ib_async>=2.0`."
        return report

    try:
        account = get_account_snapshot(config=cfg)
    except Exception as exc:  # noqa: BLE001 - 健康端点应干净地报告
        report["status"] = "error"
        report["error"] = str(exc)
        return report

    report["account"] = {
        "accounts": account.get("accounts", []),
        "profile": cfg.profile,
    }
    return report


def scan_default_ports(timeout: float = 0.35) -> list[dict[str, Any]]:
    """扫描标准的本地IBKR Socket端口。"""
    return [
        {
            **endpoint,
            "open": tcp_port_open(str(endpoint["host"]), int(endpoint["port"]), timeout=timeout),
        }
        for endpoint in DEFAULT_ENDPOINTS
    ]


def tcp_port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    """返回TCP Socket是否接受连接。"""
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def get_account_snapshot(config: IBKRLocalConfig | None = None) -> dict[str, Any]:
    """获取账户代码和账户摘要值。"""
    cfg = config or load_config()
    ib = _connect(cfg)
    try:
        accounts = _managed_accounts(ib)
        summary = [_account_value_to_dict(item) for item in _account_summary(ib, cfg.account)]
        accounts = sorted(set(accounts) | {str(item.get("account")) for item in summary if item.get("account")})
        _assert_profile(cfg, accounts)
        return {
            "status": "ok",
            "profile": cfg.profile,
            "accounts": accounts,
            "summary": summary,
        }
    finally:
        _disconnect(ib)


def get_positions(config: IBKRLocalConfig | None = None) -> dict[str, Any]:
    """获取当前IBKR持仓。"""
    cfg = config or load_config()
    ib = _connect(cfg)
    try:
        accounts = _managed_accounts(ib)
        _assert_profile(cfg, accounts)
        rows = []
        for item in _call(ib, "positions"):
            account = str(_obj_get(item, "account", ""))
            if cfg.account and account and account != cfg.account:
                continue
            contract = _obj_get(item, "contract")
            rows.append(
                {
                    "account": account,
                    "symbol": _obj_get(contract, "symbol"),
                    "local_symbol": _obj_get(contract, "localSymbol"),
                    "sec_type": _obj_get(contract, "secType"),
                    "exchange": _obj_get(contract, "exchange"),
                    "currency": _obj_get(contract, "currency"),
                    "con_id": _obj_get(contract, "conId"),
                    "position": _obj_get(item, "position"),
                    "avg_cost": _obj_get(item, "avgCost"),
                }
            )
        return {"status": "ok", "profile": cfg.profile, "positions": rows}
    finally:
        _disconnect(ib)


def get_open_orders(config: IBKRLocalConfig | None = None, *, include_executions: bool = False) -> dict[str, Any]:
    """获取未成交订单，可选包含最近的成交记录。"""
    cfg = config or load_config()
    ib = _connect(cfg)
    try:
        accounts = _managed_accounts(ib)
        _assert_profile(cfg, accounts)
        trades = _safe_call(ib, "openTrades") or []
        orders = [_trade_to_dict(trade) for trade in trades]
        if not orders:
            orders = [_order_to_dict(order) for order in (_safe_call(ib, "openOrders") or [])]
        result: dict[str, Any] = {"status": "ok", "profile": cfg.profile, "open_orders": orders}
        if include_executions:
            result["executions"] = [_execution_to_dict(item) for item in _executions(ib)]
        return result
    finally:
        _disconnect(ib)


def get_quote(
    symbol: str,
    *,
    config: IBKRLocalConfig | None = None,
    exchange: str = "SMART",
    currency: str = "USD",
    sec_type: str = "STK",
) -> dict[str, Any]:
    """获取最优买卖报价快照。"""
    cfg = config or load_config()
    ib = _connect(cfg)
    try:
        accounts = _managed_accounts(ib)
        _assert_profile(cfg, accounts)
        contract = _make_contract(symbol, exchange=exchange, currency=currency, sec_type=sec_type)
        _qualify_contract(ib, contract)
        ticker = ib.reqMktData(contract, "", False, False)
        _sleep(ib, 2.0)
        try:
            ib.cancelMktData(contract)
        except Exception:
            pass
        return {
            "status": "ok",
            "symbol": symbol.upper(),
            "exchange": exchange,
            "currency": currency,
            "quote": {
                "bid": _obj_get(ticker, "bid"),
                "ask": _obj_get(ticker, "ask"),
                "last": _obj_get(ticker, "last"),
                "close": _obj_get(ticker, "close"),
                "volume": _obj_get(ticker, "volume"),
                "time": str(_obj_get(ticker, "time", "")),
            },
        }
    finally:
        _disconnect(ib)


def get_historical_bars(
    symbol: str,
    *,
    config: IBKRLocalConfig | None = None,
    exchange: str = "SMART",
    currency: str = "USD",
    sec_type: str = "STK",
    duration: str = "30 D",
    bar_size: str = "1 day",
    what_to_show: str = "TRADES",
    use_rth: bool = True,
) -> dict[str, Any]:
    """从本地 TWS / IB Gateway 获取历史K线。"""
    cfg = config or load_config()
    ib = _connect(cfg)
    try:
        accounts = _managed_accounts(ib)
        _assert_profile(cfg, accounts)
        contract = _make_contract(symbol, exchange=exchange, currency=currency, sec_type=sec_type)
        _qualify_contract(ib, contract)
        bars = ib.reqHistoricalData(
            contract,
            endDateTime="",
            durationStr=duration,
            barSizeSetting=bar_size,
            whatToShow=what_to_show,
            useRTH=use_rth,
            formatDate=1,
        )
        return {
            "status": "ok",
            "symbol": symbol.upper(),
            "duration": duration,
            "bar_size": bar_size,
            "bars": [_bar_to_dict(bar) for bar in bars],
        }
    finally:
        _disconnect(ib)


def _connect(config: IBKRLocalConfig):
    if not tcp_port_open(config.host, config.port):
        raise IBKRConnectionError(
            f"No TWS / IB Gateway socket is listening at {config.host}:{config.port}. "
            "Open TWS or IB Gateway, log in, and enable API socket clients."
        )
    module = _require_ib_async()
    ib = module.IB()
    try:
        ib.connect(
            config.host,
            config.port,
            clientId=config.client_id,
            timeout=config.timeout,
            readonly=config.readonly,
            account=config.account or "",
        )
    except TypeError:
        ib.connect(config.host, config.port, clientId=config.client_id, timeout=config.timeout)
    except Exception as exc:
        raise IBKRConnectionError(f"Could not connect to TWS / IB Gateway at {config.host}:{config.port}: {exc}") from exc
    return ib


def _disconnect(ib: Any) -> None:
    try:
        ib.disconnect()
    except Exception:
        pass


def _require_ib_async() -> ModuleType:
    try:
        import ib_async  # type: ignore
    except ModuleNotFoundError as exc:
        raise IBKRDependencyError("ib_async is not installed; run `pip install ib_async>=2.0`.") from exc
    return ib_async


def _managed_accounts(ib: Any) -> list[str]:
    accounts = _safe_call(ib, "managedAccounts") or []
    if isinstance(accounts, str):
        return [item.strip() for item in accounts.split(",") if item.strip()]
    return [str(item) for item in accounts if str(item)]


def _account_summary(ib: Any, account: str | None) -> list[Any]:
    try:
        if account:
            return list(ib.accountSummary(account))
        return list(ib.accountSummary())
    except TypeError:
        return list(ib.accountSummary())


def _assert_profile(config: IBKRLocalConfig, accounts: Iterable[str]) -> None:
    account_list = [account for account in accounts if account]
    if config.profile != "paper":
        return
    has_paper = any(account.upper().startswith("DU") for account in account_list)
    has_live = any(account.upper().startswith("U") and not account.upper().startswith("DU") for account in account_list)
    if account_list and (not has_paper or has_live):
        raise IBKRProfileMismatchError(
            "Configured profile is paper, but connected accounts do not look like IBKR paper accounts. "
            "Use `vibe-trading connector configure ibkr-live-local-readonly` only if you intend "
            "read-only live-account access."
        )


def _make_contract(symbol: str, *, exchange: str, currency: str, sec_type: str) -> Any:
    module = _require_ib_async()
    clean_symbol = symbol.strip().upper()
    clean_type = sec_type.strip().upper()
    if clean_type == "STK" and hasattr(module, "Stock"):
        return module.Stock(clean_symbol, exchange, currency)
    contract = module.Contract()
    contract.symbol = clean_symbol
    contract.secType = clean_type
    contract.exchange = exchange
    contract.currency = currency
    return contract


def _qualify_contract(ib: Any, contract: Any) -> None:
    try:
        ib.qualifyContracts(contract)
    except Exception:
        pass


def _sleep(ib: Any, seconds: float) -> None:
    if hasattr(ib, "sleep"):
        ib.sleep(seconds)


def _call(obj: Any, name: str) -> Any:
    return getattr(obj, name)()


def _safe_call(obj: Any, name: str) -> Any:
    fn = getattr(obj, name, None)
    if fn is None:
        return None
    return fn()


def _executions(ib: Any) -> list[Any]:
    for name in ("executions", "fills", "reqExecutions"):
        result = _safe_call(ib, name)
        if result:
            return list(result)
    return []


def _obj_get(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _clean_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _account_value_to_dict(item: Any) -> dict[str, Any]:
    return {
        "account": _obj_get(item, "account"),
        "tag": _obj_get(item, "tag"),
        "value": _obj_get(item, "value"),
        "currency": _obj_get(item, "currency"),
        "model_code": _obj_get(item, "modelCode"),
    }


def _trade_to_dict(trade: Any) -> dict[str, Any]:
    return {
        "contract": _contract_to_dict(_obj_get(trade, "contract")),
        "order": _order_to_dict(_obj_get(trade, "order")),
        "status": _order_status_to_dict(_obj_get(trade, "orderStatus")),
    }


def _order_to_dict(order: Any) -> dict[str, Any]:
    return {
        "order_id": _obj_get(order, "orderId"),
        "action": _obj_get(order, "action"),
        "order_type": _obj_get(order, "orderType"),
        "total_quantity": _obj_get(order, "totalQuantity"),
        "limit_price": _obj_get(order, "lmtPrice"),
        "aux_price": _obj_get(order, "auxPrice"),
        "tif": _obj_get(order, "tif"),
        "account": _obj_get(order, "account"),
    }


def _order_status_to_dict(status: Any) -> dict[str, Any]:
    return {
        "status": _obj_get(status, "status"),
        "filled": _obj_get(status, "filled"),
        "remaining": _obj_get(status, "remaining"),
        "avg_fill_price": _obj_get(status, "avgFillPrice"),
    }


def _execution_to_dict(item: Any) -> dict[str, Any]:
    execution = _obj_get(item, "execution", item)
    contract = _obj_get(item, "contract")
    return {
        "contract": _contract_to_dict(contract),
        "exec_id": _obj_get(execution, "execId"),
        "account": _obj_get(execution, "acctNumber"),
        "side": _obj_get(execution, "side"),
        "shares": _obj_get(execution, "shares"),
        "price": _obj_get(execution, "price"),
        "time": str(_obj_get(execution, "time", "")),
    }


def _contract_to_dict(contract: Any) -> dict[str, Any]:
    return {
        "symbol": _obj_get(contract, "symbol"),
        "local_symbol": _obj_get(contract, "localSymbol"),
        "sec_type": _obj_get(contract, "secType"),
        "exchange": _obj_get(contract, "exchange"),
        "currency": _obj_get(contract, "currency"),
        "con_id": _obj_get(contract, "conId"),
    }


def _bar_to_dict(bar: Any) -> dict[str, Any]:
    return {
        "date": str(_obj_get(bar, "date", "")),
        "open": _obj_get(bar, "open"),
        "high": _obj_get(bar, "high"),
        "low": _obj_get(bar, "low"),
        "close": _obj_get(bar, "close"),
        "volume": _obj_get(bar, "volume"),
        "average": _obj_get(bar, "average"),
        "bar_count": _obj_get(bar, "barCount"),
    }
