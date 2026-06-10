"""加载器注册表，支持市场级别的回退链。

加载器在模块首次导入时通过 ``@register`` 装饰器自行注册。
``_ensure_registered()`` 辅助函数延迟导入每个已知的加载器模块，
使得 ``resolve_loader`` / ``get_loader_cls_with_fallback`` 的调用者
永远不会看到空的注册表——无论导入顺序如何。
"""

from __future__ import annotations

import logging
from typing import Any, Type

from backtest.loaders.base import NoAvailableSourceError

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 全局注册表: source_name -> 加载器类
# ---------------------------------------------------------------------------

LOADER_REGISTRY: dict[str, Type[Any]] = {}

_registered = False


def register(cls: Type[Any]) -> Type[Any]:
    """类装饰器：将加载器注册到全局注册表。

    被装饰的类必须具有 ``name`` 类属性。
    """
    LOADER_REGISTRY[cls.name] = cls
    return cls


def _ensure_registered() -> None:
    """导入每个已知的加载器模块，使 ``@register`` 装饰器生效。

    可安全多次调用——仅执行一次导入。
    依赖缺失的加载器（例如未安装 ``akshare``）会被静默跳过。
    """
    global _registered
    if _registered:
        return
    _registered = True

    _loader_modules = [
        "backtest.loaders.tushare",
        "backtest.loaders.okx",
        "backtest.loaders.yfinance_loader",
        "backtest.loaders.akshare_loader",
        "backtest.loaders.mootdx_loader",
        "backtest.loaders.ccxt_loader",
        "backtest.loaders.futu",
    ]
    import importlib
    for mod in _loader_modules:
        try:
            importlib.import_module(mod)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 回退链: market_type -> 有序的源名称列表
# ---------------------------------------------------------------------------

FALLBACK_CHAINS: dict[str, list[str]] = {
    "a_share":   ["tushare", "mootdx", "akshare"],
    "us_equity": ["yfinance", "akshare"],
    "hk_equity": ["yfinance", "futu", "akshare"],
    "crypto":    ["okx", "ccxt"],
    "futures":   ["tushare", "akshare"],
    "fund":      ["tushare", "akshare"],
    "macro":     ["akshare", "tushare"],
    "forex":     ["akshare", "yfinance"],
}


def resolve_loader(market: str) -> Any:
    """返回 *market* 的第一个可用加载器实例。

    遍历回退链，返回第一个 ``is_available()`` 返回 ``True`` 的加载器。

    Args:
        market: 市场类型键（例如 ``"a_share"``、``"crypto"``）。

    Returns:
        一个加载器实例。

    Raises:
        NoAvailableSourceError: 如果所有候选源均不可用。
    """
    _ensure_registered()
    chain = FALLBACK_CHAINS.get(market, [])
    tried: list[str] = []
    for name in chain:
        if name not in LOADER_REGISTRY:
            continue
        tried.append(name)
        # Issue #50 — 某些加载器（例如 Tushare）在 __init__ 期间调用
        # SDK 并在缺少凭据时抛出异常。将其视为与
        # is_available()=False 相同，以便回退链继续遍历。
        try:
            loader = LOADER_REGISTRY[name]()
        except Exception as exc:
            logger.debug("loader %s failed to construct: %s", name, exc)
            continue
        if loader.is_available():
            return loader
    raise NoAvailableSourceError(
        f"No available data source for market '{market}'. "
        f"Tried: {tried or chain}. Check network and API token config."
    )


def get_loader_cls_with_fallback(source: str) -> Type[Any]:
    """返回 *source* 的加载器类，不可用时回退。

    Args:
        source: 请求的数据源名称。

    Returns:
        一个 DataLoader 类（非实例）。

    Raises:
        NoAvailableSourceError: 如果该源及所有回退源均不可用。
    """
    _ensure_registered()
    if source not in LOADER_REGISTRY:
        raise NoAvailableSourceError(f"Unknown data source: {source}")

    loader_cls = LOADER_REGISTRY[source]
    try:
        instance = loader_cls()
    except Exception as exc:
        logger.debug("loader %s failed to construct: %s", source, exc)
        instance = None
    if instance is not None and instance.is_available():
        return loader_cls

    # 源不可用 — 尝试同一市场的回退
    for market in loader_cls.markets:
        try:
            fallback = resolve_loader(market)
            logger.warning(
                "%s is unavailable, falling back to %s for market %s",
                source, fallback.name, market,
            )
            return type(fallback)
        except NoAvailableSourceError:
            continue

    raise NoAvailableSourceError(
        f"Data source '{source}' is unavailable and no fallback found."
    )
