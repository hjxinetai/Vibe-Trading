"""授权令数据模型——不可变的有界自主性合约。

冻结数据类（无 Pydantic）：授权令在启动时读取一次且永不修改，
因此普通冻结数据类提供了最强的不可变性保证，且零验证面可供代理利用。
参见 ``docs/live-trading/SPEC.md`` 授权令 §1。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

MANDATE_SCHEMA_VERSION = 1


class InstrumentType(str, Enum):
    """券商可能报告或接受的工具类别。"""

    EQUITY = "equity"
    ETF = "etf"
    OPTION = "option"
    CRYPTO = "crypto"


class AssetClass(str, Enum):
    """用户可能许可的全域级别资产类别桶。"""

    US_EQUITY = "us_equity"
    US_ETF = "us_etf"
    CRYPTO = "crypto"


@dataclass(frozen=True)
class HardCaps:
    """层 (a)：用户设定的数量上限。

    资金由券商侧执行（Robinhood 专用代理账户余额），是代理物理上无法超过的
    绝对上限；此处仅镜像用于纵深防御的交易前计算，从不作为主要保证。
    其他每个字段由 Vibe 侧在门控中执行。

    Attributes:
        account_funding_usd: 专用代理账户中的隔离余额，USD。券商执行的上限；
            镜像用于本地计算。
        max_order_notional_usd: Vibe 执行的单笔订单最大名义金额，USD。
        max_total_exposure_usd: Vibe 执行的所有持仓交易后总市值上限，USD。
        max_leverage: Vibe 执行的总杠杆倍数。1.0 == 纯现金。
        allowed_instruments: Vibe 执行的可交易工具类型白名单。空 == 拒绝所有
            （故障闭合）。
        max_trades_per_day: Vibe 执行的每个 UTC 日历日允许下单次数。
            计数器与授权令一起持久化。
    """

    account_funding_usd: float
    max_order_notional_usd: float
    max_total_exposure_usd: float
    max_leverage: float
    allowed_instruments: tuple[InstrumentType, ...]
    max_trades_per_day: int


@dataclass(frozen=True)
class UniverseConstraint:
    """层 (b)：用户设定的代理在其中选择符号的全域。

    不是股票白名单——那会扼杀代理的发现能力。代理自由选择个别符号，
    只要每个符号都通过这些结构性过滤器。

    Attributes:
        asset_classes: 许可的资产类别桶。空 == 拒绝所有。
        min_market_cap_usd: 市值下限，USD。``None`` == 无下限。
        min_avg_daily_volume_usd: 流动性下限，以滞后平均日成交额计，USD。
            ``None`` == 无下限。
        exclude_symbols: 硬性每符号拒绝列表（标准化大写，
            例如加密货币用 ``BTC-USDT`` 风格）。优先于所有其他全域规则。
    """

    asset_classes: tuple[AssetClass, ...]
    min_market_cap_usd: float | None
    min_avg_daily_volume_usd: float | None
    exclude_symbols: tuple[str, ...]


@dataclass(frozen=True)
class ConsentMeta:
    """证明用户（而非代理）编写了此授权令的来源信息。

    Attributes:
        created_at: 用户提交授权令的 ISO-8601 UTC 时间戳。
        consent_token_sha256: 授权 UX 部分发出的授权工件的哈希，
            将此文件绑定到明确的人类批准。
        broker: 券商标识，例如 ``"robinhood"``。
        account_ref: 不透明的券商账户标识符（不是凭证）。
        expires_at: ISO-8601 UTC 时间戳，此后授权令失效，
            门控故障闭合直到用户重新授权。默认有效期
            为 ``created_at`` 起 30 天（每次提交可配置）。
            实盘授权令不得永久有效——参见 §9 决策 2。
    """

    created_at: str
    consent_token_sha256: str
    broker: str
    account_ref: str
    expires_at: str


@dataclass(frozen=True)
class Mandate:
    """一个实盘券商通道的不可变有界自主性授权令。

    在会话启动时从用户侧受保护存储只读加载。代理循环没有此对象的
    构造函数或写入路径（参见 §2）。

    Attributes:
        schema_version: 写入时的 ``MANDATE_SCHEMA_VERSION``；门控拒绝
            操作未知未来版本（故障闭合）。
        hard_caps: 层 (a) 数量上限。
        universe: 层 (b) 发现全域。
        consent: 来源/授权元数据。
        flatten_on_halt: 紧急停止触发时是否应平仓（提交平仓订单）
            而不仅仅是取消挂起订单。``False``（默认值，也是缺少此字段的
            旧 ``mandate.json`` 加载的值）表示仅取消——安全的默认值。
            ``True`` 是用户在提交时做出的每授权令显式选择。
            由 ``src.live.runtime.flatten`` 在停止触发时读取
            （SPEC §7.5 #6 "可选地，按授权令"）。
    """

    schema_version: int
    hard_caps: HardCaps
    universe: UniverseConstraint
    consent: ConsentMeta
    flatten_on_halt: bool = False
