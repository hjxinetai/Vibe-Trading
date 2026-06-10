"""影子账户 — 代码生成（规则 → signal_engine.py + config.json）。

输入始终是 ``ShadowProfile``（契约稳定）。输出为:
    * ``signal_engine.py`` 源代码，通过 ``ast.parse`` + 对
      ``class SignalEngine.generate`` 的形状检查进行验证。
    * ``config.json`` 字典，可直接放入run_dir。

此处无外部I/O——调用者（回测器）负责写入文件和启动
``run_backtest``。
"""

from __future__ import annotations

import ast
import json
import math
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.shadow_account.models import ShadowProfile, ShadowRule

_TEMPLATES_DIR = Path(__file__).parent / "templates"
_SIGNAL_ENGINE_TEMPLATE = "signal_engine.py.j2"


def _literal_safe_value(value: Any) -> Any:
    """返回一个可以如实表示为Python字面量的值。"""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Non-finite floats cannot be rendered as Python literals")
        return value
    if isinstance(value, list):
        return [_literal_safe_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_literal_safe_value(item) for item in value)
    if isinstance(value, dict):
        return {
            _literal_safe_value(key): _literal_safe_value(item)
            for key, item in value.items()
        }
    raise TypeError(
        f"Unsupported generated Python literal type: {type(value).__name__}",
    )


def _python_literal(value: Any) -> str:
    """将 ``value`` 渲染为安全Python字面量的源代码文本。"""
    literal = repr(_literal_safe_value(value))
    try:
        ast.literal_eval(literal)
    except (SyntaxError, ValueError) as exc:
        raise ValueError(f"Invalid generated Python literal: {literal!r}") from exc
    return literal


def _env() -> Environment:
    """以模板目录为根的Jinja2环境。"""
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=select_autoescape(enabled_extensions=("html", "xml")),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["py_literal"] = _python_literal
    return env


def _rule_to_context(rule: ShadowRule) -> dict[str, Any]:
    """将ShadowRule展平为模板消费的标量字段。"""
    market = str(rule.entry_condition.get("market", "other"))
    hour = rule.entry_condition.get("entry_hour") or {}
    hold_lo, hold_hi = rule.holding_days_range
    hold_days = max(1, int(round((hold_lo + hold_hi) / 2)))
    return {
        "rule_id": rule.rule_id,
        "market": market,
        "entry_hour_min": int(hour.get("min", 0)),
        "entry_hour_max": int(hour.get("max", 23)),
        "hold_days": hold_days,
        "weight": float(rule.weight),
    }


def render_signal_engine(profile: ShadowProfile) -> str:
    """为配置文件渲染SignalEngine Python源代码。

    参数:
        profile: 携带要回放规则的ShadowProfile。

    返回:
        Python源代码字符串。调用者应在写入磁盘前
        ``validate_generated``。
    """
    template = _env().get_template(_SIGNAL_ENGINE_TEMPLATE)
    return template.render(
        shadow_id=profile.shadow_id,
        profitable_roundtrips=profile.profitable_roundtrips,
        date_range=list(profile.date_range),
        preferred_markets=list(profile.preferred_markets),
        rules=[_rule_to_context(r) for r in profile.rules],
    )


def validate_generated(source: str) -> tuple[bool, str]:
    """静态检查生成的signal_engine源代码。

    检查:
        1. ``ast.parse`` 成功。
        2. 模块定义了 ``class SignalEngine``。
        3. ``SignalEngine`` 有一个 ``generate`` 方法，
           除self外接受一个位置参数。

    返回:
        (是否通过, 错误消息)。成功时 ``error_msg`` 为空。
    """
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return False, f"SyntaxError: {exc}"

    signal_cls: ast.ClassDef | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "SignalEngine":
            signal_cls = node
            break
    if signal_cls is None:
        return False, "class SignalEngine not found"

    generate: ast.FunctionDef | None = None
    for node in signal_cls.body:
        if isinstance(node, ast.FunctionDef) and node.name == "generate":
            generate = node
            break
    if generate is None:
        return False, "SignalEngine.generate method not found"

    non_self_args = [a for a in generate.args.args if a.arg != "self"]
    if len(non_self_args) < 1:
        return False, "SignalEngine.generate must accept a data_map argument"
    return True, ""


def render_config(
    profile: ShadowProfile,
    *,
    codes: list[str],
    start_date: str,
    end_date: str,
    source: str = "auto",
    initial_capital: float = 1_000_000.0,
    interval: str = "1D",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建影子回测运行的 ``config.json`` 字典。

    参数:
        profile: ShadowProfile（仅用于元数据，不用于引擎逻辑）。
        codes: 要回测的标的代码。
        start_date / end_date: ISO日期。
        source: 加载器来源；``auto`` 按标的后缀路由。
        initial_capital: 起始资金。
        interval: K线大小（默认日线）。
        extra: 最后合并的任意覆盖项。
    """
    cfg: dict[str, Any] = {
        "source": source,
        "codes": codes,
        "start_date": start_date,
        "end_date": end_date,
        "interval": interval,
        "initial_capital": initial_capital,
        "engine": "daily",
        "shadow_id": profile.shadow_id,
    }
    if extra:
        cfg.update(extra)
    return cfg


def write_run_dir(
    profile: ShadowProfile,
    run_dir: Path,
    *,
    codes: list[str],
    start_date: str,
    end_date: str,
    source: str = "auto",
    initial_capital: float = 1_000_000.0,
) -> Path:
    """实例化完整的run_dir，包含 ``code/signal_engine.py`` + ``config.json``。

    异常:
        ValueError: 生成的signal_engine未通过静态验证。
    """
    run_dir = Path(run_dir)
    (run_dir / "code").mkdir(parents=True, exist_ok=True)

    source_code = render_signal_engine(profile)
    ok, err = validate_generated(source_code)
    if not ok:
        raise ValueError(f"Generated signal_engine failed validation: {err}")

    (run_dir / "code" / "signal_engine.py").write_text(source_code, encoding="utf-8")
    cfg = render_config(
        profile,
        codes=codes,
        start_date=start_date,
        end_date=end_date,
        source=source,
        initial_capital=initial_capital,
    )
    (run_dir / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    return run_dir
