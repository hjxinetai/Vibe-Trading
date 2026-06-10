"""共享脱敏辅助函数（CWE-209/497，P10）。

两个独立的关注点在此处：

1. ``redact_internal_paths`` — 将内部根路径前缀替换为
   ``'<redacted>'`` 占位符，保留相对尾部。调用方提供的或外部的
   绝对路径保持不变以便诊断；仅隐藏我们自身的拓扑结构。
   幂等且不使用正则（零 ReDoS 攻击面）。
2. ``redact_payload`` / ``is_sensitive_arg`` — 在结构化工具调用载荷
   到达任何事件流、追踪或实盘审计账本之前，递归擦除敏感键。
   擦除两类键：凭据键（OAuth 令牌、``api_key``、``authorization``、
   密钥）按精确名称或 ``*token*`` 风格标记匹配，以及一组精选的
   精确账户/PII 字段名（``account_number``、``ssn``、
   ``routing_number`` 等）。不透明的 ``account_ref`` 来源字段
   被刻意保留（SPEC §5 问责链）。
   从 swarm worker 的私有副本 (#142) 提升而来，使 swarm worker、
   实盘操作审计、主 Agent 循环和模拟交易界面都使用同一共享实现。
"""

from __future__ import annotations

import sys
import sysconfig
from functools import cache
from pathlib import Path
from typing import Any

_SENTINEL = "<redacted>"

_REDACTED = "[redacted]"

#: 精选的精确匹配 PII / 账户标识符字段名（SPEC 授权 §5 / §8 #2）。
#: 这些在凭据标记键之外额外擦除。
#: 匹配是精确的（标准化后），这是有意为之：宽泛的 ``"account"`` 子字符串
#: 标记会过度擦除无害的代码库字段（账户余额、账户配置等），而且 —
#: 关键的是 — 会破坏审计记录自身的 ``account_ref`` 来源字段，
#: 这是一个不透明的券商引用，SPEC §5 刻意保留为授权→同意问责链。
#: ``account_ref`` 刻意不在此集合中，因此它能保留。
_PII_EXACT_KEYS = {
    # 通用券商账户标识符。
    "account_number",
    "account_id",
    "account_no",
    "account_num",
    "brokerage_account_number",
    "brokerage_account_id",
    # Robinhood 风格的账户字段（原始券商请求/响应载荷）。
    "account_url",
    "rhs_account_number",
    # 政府 / 税务标识符。
    "ssn",
    "social_security_number",
    "tax_id",
    "taxpayer_id",
    "tin",
    # 银行路由 / 账户。
    "routing_number",
    "bank_account_number",
}

_SENSITIVE_ARG_KEYS = {
    "api_key",
    "authorization",
    "content",
    "env",
    "headers",
    "passphrase",
    "password",
    "secret",
    "token",
} | _PII_EXACT_KEYS

_SENSITIVE_ARG_MARKERS = ("api_key", "authorization", "password", "secret", "token")


def _fold_key(name: str) -> str:
    """将键名折叠为其字母数字核心（小写，去除分隔符）。

    将 snake_case、camelCase、kebab-case 和空格变体折叠为一种形式，
    使 ``account_number``、``accountNumber``、``account-number`` 和
    ``Account Number`` 都匹配同一个精选条目 — 而无需使用宽泛的
    ``"account"`` 子字符串导致过度擦除。不使用正则（零 ReDoS 攻击面），
    与本模块其余部分一致。

    Args:
        name: 原始键名。

    Returns:
        ``name`` 的小写、仅字母数字折叠形式。
    """
    return "".join(ch for ch in name.lower() if ch.isalnum())


#: 敏感键 + 标记的分隔符折叠形式，与折叠后的候选键匹配，
#: 以捕获 camelCase/kebab 变体。
_SENSITIVE_ARG_KEYS_FOLDED = frozenset(_fold_key(k) for k in _SENSITIVE_ARG_KEYS)
_SENSITIVE_ARG_MARKERS_FOLDED = tuple(_fold_key(m) for m in _SENSITIVE_ARG_MARKERS)


@cache
def _internal_roots() -> list[str]:
    # AGENT_DIR 的派生方式与 agent/src/providers/llm.py:90 相同
    # (Path(__file__).resolve().parents[2])；redaction.py 位于 agent/src/tools/
    # 因此 parents[2] == agent/ 目录。锚点跟踪布局，非硬编码。
    agent_dir = Path(__file__).resolve().parents[2]
    cands = [
        Path.home(),
        Path.cwd(),
        agent_dir,
        agent_dir.parent,
        Path(sys.prefix),
        Path(sys.base_prefix),
        Path(sysconfig.get_paths().get("purelib", "")),
        Path(sysconfig.get_paths().get("platlib", "")),
    ]
    roots: set[str] = set()
    for c in cands:
        s = str(c)
        if len(s) > 3 and s not in (".", "/", "\\"):
            roots.add(s)
            roots.add(s.replace("\\", "/"))
            roots.add(s.replace("/", "\\"))
    return sorted(roots, key=len, reverse=True)


def redact_internal_paths(text: object) -> str:
    """将内部根路径前缀替换为 '<redacted>'，保留相对尾部。"""
    if text is None:
        return ""
    s = text if isinstance(text, str) else str(text)
    if not s:
        return s
    for root in _internal_roots():
        if root in s:
            s = s.replace(root, _SENTINEL)
    return s


def is_sensitive_arg(name: str) -> bool:
    """判断工具参数 / 载荷键名是否应被脱敏。

    当键的标准化（去空格、小写）形式满足以下条件时为敏感键：

    * 精确匹配已知凭据键（``api_key`` …）或精选的账户/PII 字段
      （``account_number``、``ssn``、``routing_number`` … 参见
      :data:`_PII_EXACT_KEYS`），或
    * 包含凭据标记子字符串（因此 ``api_token``、``access_token``、
      ``x-authorization`` 都会被脱敏）。

    账户/PII 匹配刻意仅精确匹配 — 不使用宽泛的 ``"account"`` 子字符串 —
    因此无害字段不会被过度脱敏，审计记录的不透明 ``account_ref`` 来源字段
    （授权→同意问责链，SPEC §5）被保留。

    Args:
        name: 要分类的参数或载荷键名。

    Returns:
        当键持有凭据、账号或其他 PII 值且其值必须在暴露前
        替换为 ``'[redacted]'`` 时返回 ``True``。
    """
    normalized = name.strip().lower()
    if normalized in _SENSITIVE_ARG_KEYS or any(
        marker in normalized for marker in _SENSITIVE_ARG_MARKERS
    ):
        return True
    # 分隔符折叠匹配捕获 camelCase / kebab / 空格变体
    # (accountNumber, account-number, socialSecurityNumber)，
    # 这些精确 snake_case 集合会遗漏的，而无需宽泛子字符串过度脱敏。
    folded = _fold_key(name)
    return folded in _SENSITIVE_ARG_KEYS_FOLDED or any(
        marker in folded for marker in _SENSITIVE_ARG_MARKERS_FOLDED
    )


def redact_payload(obj: Any) -> Any:
    """递归脱敏结构化载荷中的敏感键。

    遍历字典和列表；任何键经 :func:`is_sensitive_arg` 判定为敏感的
    字典值会被替换为 ``'[redacted]'`` 占位符。非容器值原样通过。
    用于事件预览字符串化之前和将券商请求/响应载荷写入实盘审计账本之前。

    擦除两类键（参见 :func:`is_sensitive_arg`）：凭据键
    （OAuth 令牌、``api_key``、``authorization``、``password``/``secret``、
    以及任何 ``*token*`` 风格标记）和一组精选的精确账户/PII 字段名
    （``account_number``、``ssn``、``routing_number`` 等）。
    它不会脱敏审计记录的不透明 ``account_ref`` 来源字段，
    该字段为授权→同意问责链而保留（SPEC §5）。

    Args:
        obj: 要擦除的任意载荷（dict / list / 标量）。

    Returns:
        敏感值被替换后的同形新结构。输入永远不会被修改。
    """
    if isinstance(obj, dict):
        return {
            key: _REDACTED if is_sensitive_arg(str(key)) else redact_payload(item)
            for key, item in obj.items()
        }
    if isinstance(obj, list):
        return [redact_payload(item) for item in obj]
    return obj
