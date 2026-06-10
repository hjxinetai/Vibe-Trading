#!/usr/bin/env python3
"""Vibe-Trading MCP 服务器 — 将金融研究工具暴露给任意 MCP 客户端。

兼容 OpenClaw、Claude Desktop、Cursor 以及任何兼容 MCP 的客户端。
港股/美股/加密货币研究市场零 API Key 要求（yfinance、OKX、
AKShare 均免费）。交易连接器工具按配置文件划分，需要所选
连接器自身的本地应用或 OAuth 设置。

用法：
    python mcp_server.py                    # stdio 传输（默认）
    python mcp_server.py --transport sse    # SSE 传输，用于 Web 客户端

OpenClaw 配置 (~/.openclaw/config.yaml)：
    skills:
      - name: vibe-trading
        command: python /path/to/agent/mcp_server.py

Claude Desktop 配置：
    {
      "mcpServers": {
        "vibe-trading": {
          "command": "python",
          "args": ["/path/to/agent/mcp_server.py"]
        }
      }
    }
"""

from __future__ import annotations

# ruff: noqa: E402

import json
import logging
import math
import os
import re
import sys
from pathlib import Path
from typing import Any

# 确保 agent/ 在 sys.path 上
AGENT_DIR = Path(__file__).resolve().parent
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from fastmcp import Context, FastMCP

mcp = FastMCP("Vibe-Trading")

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 延迟加载单例
# ---------------------------------------------------------------------------

_skills_loader = None
_registry = None
_goal_store = None
_include_shell_tools = True


def _env_shell_tools_enabled() -> bool:
    """返回网络 MCP 是否显式启用了 shell 工具。"""
    return os.getenv("VIBE_TRADING_ENABLE_SHELL_TOOLS", "").strip().lower() in {"1", "true", "yes", "on"}


def _get_skills_loader():
    global _skills_loader
    if _skills_loader is None:
        from src.agent.skills import SkillsLoader

        _skills_loader = SkillsLoader()
    return _skills_loader


def _get_registry():
    global _registry
    if _registry is None:
        from src.tools import build_registry

        _registry = build_registry(include_shell_tools=_include_shell_tools)
    return _registry


def _get_goal_store():
    """返回共享的金融目标存储。"""
    global _goal_store
    if _goal_store is None:
        from src.goal import GoalStore

        _goal_store = GoalStore()
    return _goal_store


def _json_ok(**payload: Any) -> str:
    """返回标准 MCP JSON 成功信封。"""
    return json.dumps({"status": "ok", **payload}, ensure_ascii=False, indent=2)


def _json_error(error: str, *, error_type: str = "error") -> str:
    """返回标准 MCP JSON 错误信封。"""
    return json.dumps(
        {"status": "error", "error_type": error_type, "error": error},
        ensure_ascii=False,
        indent=2,
    )


def _default_goal_criteria() -> list[str]:
    """返回 MVP 金融协议检查清单。"""
    from src.goal.context import default_goal_criteria

    return default_goal_criteria()


def _clean_list(value: list[str] | None) -> list[str]:
    """去除 MCP 载荷中的空列表值。"""
    return [item.strip() for item in (value or []) if item and item.strip()]


def _blank_to_none(value: str | None) -> str | None:
    """将空白 MCP 字符串标准化为 None。"""
    if value is None:
        return None
    value = value.strip()
    return value or None


def _audit_rows_from_payload(value: list[dict[str, Any]] | None):
    """解析 MCP 完成审计行。"""
    from src.goal import AuditRow

    rows = []
    for item in value or []:
        criterion_id = str(item.get("criterion_id") or "").strip()
        result = str(item.get("result") or "").strip()
        if not criterion_id or not result:
            raise ValueError("audit rows require criterion_id and result")
        rows.append(
            AuditRow(
                criterion_id=criterion_id,
                result=result,
                evidence_ids=_clean_list(item.get("evidence_ids") or []),
                notes=str(item.get("notes") or ""),
            )
        )
    return rows


def _risk_tier_from_text(value: str):
    """解析并验证目标风险等级。"""
    from src.goal import RiskTier

    risk_tier = RiskTier(value)
    if risk_tier is RiskTier.LIVE_TRADING_OR_EXECUTION:
        raise ValueError("live trading or execution goals are not supported")
    return risk_tier


# ---------------------------------------------------------------------------
# 技能工具
# ---------------------------------------------------------------------------


@mcp.tool
def list_skills() -> str:
    """列出所有可用的金融技能及其名称和描述。

    返回已加载技能的 {name, description} JSON 数组。
    使用 load_skill(name) 获取任意技能的完整文档。
    """
    loader = _get_skills_loader()
    skills = [{"name": s.name, "description": s.description} for s in loader.skills]
    return json.dumps(skills, ensure_ascii=False, indent=2)


@mcp.tool
def load_skill(name: str) -> str:
    """加载指定金融技能的完整文档。

    每个技能是一份综合知识文档，涵盖方法论、代码模板、参数和示例。
    先使用 list_skills() 发现可用技能。

    Args:
        name: 技能名称（如 'strategy-generate'、'risk-analysis'、'technical-basic'）。
    """
    loader = _get_skills_loader()
    content = loader.get_content(name)
    if content.startswith("Error:"):
        return json.dumps({"status": "error", "error": content}, ensure_ascii=False)
    return json.dumps({"status": "ok", "skill": name, "content": content}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 目标工具
# ---------------------------------------------------------------------------


@mcp.tool
def start_research_goal(
    session_id: str,
    objective: str,
    criteria: list[str] | None = None,
    ui_summary: str = "",
    protocol: str = "thesis_review",
    risk_tier: str = "research_general",
    token_budget: int | None = None,
    turn_budget: int | None = None,
    time_budget_seconds: int | None = None,
) -> str:
    """为会话创建或替换当前的金融研究目标。

    这是长时间运行的纯研究金融任务的 MCP 入口点。
    它创建一个带有检查清单标准的可审计目标，并取代同一会话中
    之前的当前目标。

    Args:
        session_id: MCP 客户端拥有的外部对话/会话 ID。
        objective: 纯研究目标，不是交易执行请求。
        criteria: 可选检查清单。默认为 MVP 金融协议。
        ui_summary: 可选的 UI 界面紧凑标签。
        protocol: 研究协议名称。默认为 thesis_review。
        risk_tier: 支持的非执行风险等级之一。
        token_budget: 可选 token 预算。
        turn_budget: 可选轮次预算。
        time_budget_seconds: 可选挂钟时间预算。
    """
    try:
        clean_criteria = _clean_list(criteria) or _default_goal_criteria()
        goal = _get_goal_store().replace_goal(
            session_id=session_id.strip(),
            objective=objective,
            criteria=clean_criteria,
            ui_summary=ui_summary,
            source="mcp",
            protocol=protocol,
            risk_tier=_risk_tier_from_text(risk_tier),
            token_budget=token_budget,
            turn_budget=turn_budget,
            time_budget_seconds=time_budget_seconds,
        )
        snapshot = _get_goal_store().get_goal_snapshot(goal.goal_id)
        return _json_ok(snapshot=snapshot)
    except ValueError as exc:
        return _json_error(str(exc), error_type="validation")


@mcp.tool
def get_research_goal(session_id: str) -> str:
    """返回会话的当前金融研究目标快照。

    Args:
        session_id: MCP 客户端拥有的外部对话/会话 ID。
    """
    try:
        snapshot = _get_goal_store().get_current_snapshot(session_id.strip())
    except ValueError as exc:
        return _json_error(str(exc), error_type="validation")
    if snapshot is None:
        return _json_error("No current goal", error_type="not_found")
    return _json_ok(snapshot=snapshot)


@mcp.tool
def add_goal_evidence(
    session_id: str,
    goal_id: str,
    expected_goal_id: str,
    text: str,
    criterion_id: str | None = None,
    claim_id: str | None = None,
    evidence_type: str = "evidence",
    tool_call_id: str | None = None,
    run_id: str | None = None,
    source_provider: str | None = None,
    source_type: str | None = None,
    source_uri: str | None = None,
    symbol_universe: list[str] | None = None,
    benchmark: list[str] | None = None,
    timeframe: str | None = None,
    method: str | None = None,
    assumptions: dict[str, Any] | None = None,
    artifact_path: str | None = None,
    artifact_hash: str | None = None,
    data_as_of: str | None = None,
    confidence: str | None = None,
    caveat: str | None = None,
    contradicts_claim_ids: list[str] | None = None,
) -> str:
    """向金融研究目标追加可追溯的证据。

    Args:
        session_id: 外部对话/会话 ID。
        goal_id: 正在变更的目标。
        expected_goal_id: 在工具/模型轮次开始前捕获的目标 ID。
        text: 证据备注或结果摘要。
        criterion_id: 此证据满足的可选标准。
        claim_id: 此证据支持或反驳的可选声明。
        evidence_type: 证据类别，默认为 evidence。
        tool_call_id: 用于可追溯性的源工具调用 ID；其本身不验证证据。
        run_id: Vibe-Trading 运行 ID。仅在运行目录存在时验证证据。
        source_provider: 数据/提供商名称，如 yfinance、OKX、tushare。
        source_type: 来源类别，如 market_data、document、backtest。
        source_uri: 可选的来源 URL/路径。
        symbol_universe: 证据覆盖的标的代码。
        benchmark: 证据覆盖的基准标的代码。
        timeframe: 市场时间周期。
        method: 使用的研究方法。
        assumptions: 结构化假设。
        artifact_path: 产物路径。仅在路径策略允许且配对匹配的 sha256 哈希时验证证据。
        artifact_hash: 当 artifact_path 需要验证证据时必需的 sha256。
        data_as_of: 数据时效的 ISO 时间戳/日期。
        confidence: 可选的置信度标签。
        caveat: 可选的限制说明。
        contradicts_claim_ids: 被此证据反驳的声明 ID。
    """
    try:
        from src.goal import EvidenceInput, StaleGoalError

        evidence = _get_goal_store().append_evidence(
            session_id=session_id.strip(),
            goal_id=goal_id.strip(),
            expected_goal_id=expected_goal_id.strip(),
            evidence=EvidenceInput(
                criterion_id=_blank_to_none(criterion_id),
                claim_id=_blank_to_none(claim_id),
                evidence_type=evidence_type,
                text=text,
                tool_call_id=_blank_to_none(tool_call_id),
                run_id=_blank_to_none(run_id),
                source_provider=_blank_to_none(source_provider),
                source_type=_blank_to_none(source_type),
                source_uri=_blank_to_none(source_uri),
                symbol_universe=_clean_list(symbol_universe),
                benchmark=_clean_list(benchmark),
                timeframe=_blank_to_none(timeframe),
                method=_blank_to_none(method),
                assumptions=assumptions or {},
                artifact_path=_blank_to_none(artifact_path),
                artifact_hash=_blank_to_none(artifact_hash),
                data_as_of=_blank_to_none(data_as_of),
                confidence=_blank_to_none(confidence),
                caveat=_blank_to_none(caveat),
                contradicts_claim_ids=_clean_list(contradicts_claim_ids),
            ),
        )
        snapshot = _get_goal_store().get_goal_snapshot(goal_id.strip())
        if snapshot is None:
            return _json_error("Goal snapshot could not be reloaded")
        from dataclasses import asdict

        return _json_ok(evidence=asdict(evidence), snapshot=snapshot)
    except StaleGoalError as exc:
        return _json_error(str(exc), error_type="stale_goal")
    except ValueError as exc:
        return _json_error(str(exc), error_type="validation")


@mcp.tool
def update_research_goal_status(
    session_id: str,
    goal_id: str,
    expected_goal_id: str,
    status: str,
    audit: list[dict[str, Any]] | None = None,
    recap: str | None = None,
) -> str:
    """审计后更新金融研究目标状态。

    使用此工具完成、取消、阻塞、暂停或将当前目标推进其生命周期。
    ``complete`` 要求每个必需标准有一条审计行，且满足的行需有
    已验证的证据。

    Args:
        session_id: 外部对话/会话 ID。
        goal_id: 正在变更的目标。
        expected_goal_id: 在工具/模型轮次开始前捕获的目标 ID。
        status: 目标生命周期状态，如 complete、cancelled、blocked。
        audit: 可选的标准审计行列表。
        recap: 可选的简洁状态摘要。
    """
    try:
        from src.goal import GoalStatus, StaleGoalError

        updated = _get_goal_store().update_status(
            session_id=session_id.strip(),
            goal_id=goal_id.strip(),
            expected_goal_id=expected_goal_id.strip(),
            status=GoalStatus(status),
            audit=_audit_rows_from_payload(audit),
            recap=_blank_to_none(recap),
        )
        snapshot = _get_goal_store().get_goal_snapshot(updated.goal_id)
        if snapshot is None:
            return _json_error("Goal snapshot could not be reloaded")
        return _json_ok(goal=snapshot["goal"], snapshot=snapshot)
    except StaleGoalError as exc:
        return _json_error(str(exc), error_type="stale_goal")
    except ValueError as exc:
        return _json_error(str(exc), error_type="validation")


# ---------------------------------------------------------------------------
# 回测工具
# ---------------------------------------------------------------------------


@mcp.tool
def backtest(run_dir: str) -> str:
    """使用 config.json 和 code/signal_engine.py 运行向量化回测。

    run_dir 必须包含：
    - config.json：回测配置（数据源、标的代码、日期等）
    - code/signal_engine.py：策略信号生成代码

    支持的数据源（在 config.json 的 "source" 字段中设置）：
    - "yfinance"：港股/美股（免费，无需 API Key）
    - "okx"：加密货币（免费，无需 API Key）
    - "tushare"：中国 A 股（需要 TUSHARE_TOKEN 环境变量）
    - "akshare"：A 股、美股、港股、期货、外汇（免费，无需 API Key）
    - "ccxt"：100+ 交易所加密货币（免费，无需 API Key）
    - "auto"：根据标的代码格式自动检测（带回退）

    返回指标（Sharpe、收益率、回撤等）和产物路径。

    Args:
        run_dir: 包含 config.json 和 code/ 的运行目录路径。
    """
    from src.tools.backtest_tool import run_backtest

    return run_backtest(run_dir)


# ---------------------------------------------------------------------------
# 因子分析工具
# ---------------------------------------------------------------------------


@mcp.tool
def factor_analysis(
    codes: list[str],
    factor_name: str,
    start_date: str,
    end_date: str,
    source: str = "auto",
    top_n: int = 10,
    bottom_n: int = 10,
) -> str:
    """计算股票截面的因子 IC/IR 分析和分层回测。

    使用 Spearman 秩 IC、IR（IC/标准差）和头部/底部五分位
    收益差分析因子预测能力。

    Args:
        codes: 股票代码列表（如 ["000001.SZ", "600519.SH"]）。
        factor_name: daily_basic 数据中的因子列名（如 "pe_ttm"、"pb"、"turnover_rate"）。
        start_date: 开始日期（YYYY-MM-DD）。
        end_date: 结束日期（YYYY-MM-DD）。
        source: 数据源（"tushare"、"yfinance"、"auto"）。
        top_n: 每期排名靠前的股票数量。
        bottom_n: 每期排名靠后的股票数量。
    """
    registry = _get_registry()
    return registry.execute(
        "factor_analysis",
        {
            "codes": codes,
            "factor_name": factor_name,
            "start_date": start_date,
            "end_date": end_date,
            "source": source,
            "top_n": top_n,
            "bottom_n": bottom_n,
        },
    )


# ---------------------------------------------------------------------------
# 期权定价工具
# ---------------------------------------------------------------------------


@mcp.tool
def analyze_options(
    spot: float,
    strike: float,
    expiry_days: int,
    risk_free_rate: float = 0.03,
    volatility: float = 0.25,
    option_type: str = "call",
) -> str:
    """计算 Black-Scholes 期权价格和希腊字母（Delta、Gamma、Theta、Vega）。

    Args:
        spot: 标的当前价格。
        strike: 行权价。
        expiry_days: 到期天数。
        risk_free_rate: 年化无风险利率（默认 0.03 = 3%）。
        volatility: 年化波动率（默认 0.25 = 25%）。
        option_type: "call" 或 "put"。
    """
    registry = _get_registry()
    return registry.execute(
        "options_pricing",
        {
            "spot": spot,
            "strike": strike,
            "expiry_days": expiry_days,
            "risk_free_rate": risk_free_rate,
            "volatility": volatility,
            "option_type": option_type,
        },
    )


# ---------------------------------------------------------------------------
# 形态识别工具
# ---------------------------------------------------------------------------


@mcp.tool
def pattern_recognition(run_dir: str) -> str:
    """在 OHLCV 数据中检测技术图表形态（头肩顶/底、双顶/双底、
    三角形、楔形、通道）。

    从 run_dir/artifacts/ohlcv_*.csv 文件读取价格数据。
    可在编码前调用（用于指导策略）或回测后调用（用于分析）。

    Args:
        run_dir: 包含 artifacts/ohlcv_*.csv 的运行目录路径。
    """
    registry = _get_registry()
    return registry.execute("pattern", {"run_dir": run_dir})


# ---------------------------------------------------------------------------
# 网页和文档读取工具
# ---------------------------------------------------------------------------


@mcp.tool
def read_url(url: str) -> str:
    """获取网页并将其转换为干净的 Markdown 文本。

    去除广告、导航和样式。适用于阅读 API 文档、
    金融文章、研究报告和 GitHub README。

    Args:
        url: 目标 URL。
    """
    from src.tools.web_reader_tool import read_url as _read_url

    return _read_url(url)


@mcp.tool
def read_document(file_path: str) -> str:
    """从 PDF 文档提取文本，对扫描页面使用 OCR 回退。

    支持文本型和图片型 PDF。对可提取文本不足的页面
    自动使用 OCR。

    Args:
        file_path: PDF 文件的绝对路径。
    """
    registry = _get_registry()
    return registry.execute("read_document", {"file_path": file_path})


# ---------------------------------------------------------------------------
# 网页搜索工具
# ---------------------------------------------------------------------------


@mcp.tool
def web_search(query: str, max_results: int = 5) -> str:
    """通过 DuckDuckGo 搜索网页并返回热门结果。

    返回标题、URL 和摘要。使用 read_url() 获取任意结果 URL
    的完整内容。免费，无需 API Key。

    Args:
        query: 搜索查询字符串。
        max_results: 最大返回结果数（默认 5，最大 10）。
    """
    registry = _get_registry()
    return registry.execute(
        "web_search",
        {
            "query": query,
            "max_results": min(max_results, 10),
        },
    )


# ---------------------------------------------------------------------------
# 文件 I/O 工具（沙箱限制在工作区内）
# ---------------------------------------------------------------------------


@mcp.tool
def write_file(path: str, content: str) -> str:
    """将内容写入文件。用于创建回测工作流的 config.json 和 signal_engine.py。

    Args:
        path: 文件路径（相对于工作区或绝对路径）。
        content: 要写入的文件内容。
    """
    registry = _get_registry()
    return registry.execute("write_file", {"path": path, "content": content})


@mcp.tool
def read_file(path: str) -> str:
    """读取文件内容。

    Args:
        path: 要读取的文件路径。
    """
    registry = _get_registry()
    return registry.execute("read_file", {"path": path})


# ---------------------------------------------------------------------------
# 交易连接器工具
# ---------------------------------------------------------------------------


def _trading_common_args(
    *,
    connection: str | None = None,
    host: str | None = None,
    port: int | None = None,
    client_id: int | None = None,
    account: str | None = None,
) -> dict[str, Any]:
    """构建共享的可选交易连接器参数。"""
    payload: dict[str, Any] = {}
    if connection:
        payload["connection"] = connection
    if host:
        payload["host"] = host
    if port is not None:
        payload["port"] = port
    if client_id is not None:
        payload["client_id"] = client_id
    if account:
        payload["account"] = account
    return payload


@mcp.tool
def trading_connections() -> str:
    """列出可选择的交易连接器配置文件。

    连接器是一级选择。模拟/实盘是该连接器下每个
    配置文件的属性。
    """
    registry = _get_registry()
    return registry.execute("trading_connections", {})


@mcp.tool
def trading_select_connection(connection: str) -> str:
    """选择后续 trading_* 调用的默认交易连接器配置文件。

    Args:
        connection: 配置文件 ID，如 ``ibkr-paper-local`` 或 ``robinhood-live-mcp``。
    """
    registry = _get_registry()
    return registry.execute("trading_select_connection", {"connection": connection})


@mcp.tool
def trading_check(
    connection: str | None = None,
    host: str | None = None,
    port: int | None = None,
    client_id: int | None = None,
    account: str | None = None,
) -> str:
    """检查交易连接器配置文件是否已配置且可达。

    此工具永远不会下单。对于本地配置文件，它检查用户的本地
    应用/套接字。对于远程 MCP 配置文件，它报告配置和 OAuth 令牌
    存在状态，不返回密钥。

    Args:
        connection: 可选的配置文件 ID。默认为已选择的配置文件。
        host: 可选的本地主机覆盖。
        port: 可选的本地套接字端口覆盖。
        client_id: 可选的本地客户端 ID 覆盖。
        account: 可选的账户代码筛选。
    """
    registry = _get_registry()
    return registry.execute(
        "trading_check",
        _trading_common_args(connection=connection, host=host, port=port, client_id=client_id, account=account),
    )


@mcp.tool
def trading_account(
    connection: str | None = None,
    host: str | None = None,
    port: int | None = None,
    client_id: int | None = None,
    account: str | None = None,
) -> str:
    """从已选择的交易连接器配置文件读取账户数据。

    Args:
        connection: 可选的配置文件 ID。默认为已选择的配置文件。
        host: 可选的本地主机覆盖。
        port: 可选的本地套接字端口覆盖。
        client_id: 可选的本地客户端 ID 覆盖。
        account: 可选的账户代码筛选。
    """
    registry = _get_registry()
    return registry.execute(
        "trading_account",
        _trading_common_args(connection=connection, host=host, port=port, client_id=client_id, account=account),
    )


@mcp.tool
def trading_positions(
    connection: str | None = None,
    host: str | None = None,
    port: int | None = None,
    client_id: int | None = None,
    account: str | None = None,
) -> str:
    """从已选择的交易连接器配置文件读取持仓。

    Args:
        connection: 可选的配置文件 ID。默认为已选择的配置文件。
        host: 可选的本地主机覆盖。
        port: 可选的本地套接字端口覆盖。
        client_id: 可选的本地客户端 ID 覆盖。
        account: 可选的账户代码筛选。
    """
    registry = _get_registry()
    return registry.execute(
        "trading_positions",
        _trading_common_args(connection=connection, host=host, port=port, client_id=client_id, account=account),
    )


@mcp.tool
def trading_orders(
    connection: str | None = None,
    host: str | None = None,
    port: int | None = None,
    client_id: int | None = None,
    account: str | None = None,
    include_executions: bool = False,
) -> str:
    """从已选择的交易连接器配置文件读取未成交订单。

    只读：此工具不会下单、取消、修改或替换订单。

    Args:
        connection: 可选的配置文件 ID。默认为已选择的配置文件。
        host: 可选的本地主机覆盖。
        port: 可选的本地套接字端口覆盖。
        client_id: 可选的本地客户端 ID 覆盖。
        account: 可选的账户代码筛选。
        include_executions: 可用时包含近期成交。
    """
    params = _trading_common_args(connection=connection, host=host, port=port, client_id=client_id, account=account)
    params["include_executions"] = include_executions
    registry = _get_registry()
    return registry.execute("trading_orders", params)


@mcp.tool
def trading_quote(
    symbol: str,
    connection: str | None = None,
    host: str | None = None,
    port: int | None = None,
    client_id: int | None = None,
    account: str | None = None,
    exchange: str = "SMART",
    currency: str = "USD",
    sec_type: str = "STK",
) -> str:
    """从已选择的交易连接器配置文件读取报价快照。

    Args:
        symbol: 标的代码，如 AAPL。
        connection: 可选的配置文件 ID。默认为已选择的配置文件。
        host: 可选的本地主机覆盖。
        port: 可选的本地套接字端口覆盖。
        client_id: 可选的本地客户端 ID 覆盖。
        account: 可选的账户代码筛选。
        exchange: 交易所路由，默认 SMART。
        currency: 合约货币，默认 USD。
        sec_type: 证券类型，默认 STK。
    """
    params = _trading_common_args(connection=connection, host=host, port=port, client_id=client_id, account=account)
    params.update({"symbol": symbol, "exchange": exchange, "currency": currency, "sec_type": sec_type})
    registry = _get_registry()
    return registry.execute("trading_quote", params)


@mcp.tool
def trading_history(
    symbol: str,
    connection: str | None = None,
    host: str | None = None,
    port: int | None = None,
    client_id: int | None = None,
    account: str | None = None,
    exchange: str = "SMART",
    currency: str = "USD",
    sec_type: str = "STK",
    duration: str = "30 D",
    bar_size: str = "1 day",
    what_to_show: str = "TRADES",
    use_rth: bool = True,
) -> str:
    """从已选择的交易连接器配置文件读取历史 K 线。

    Args:
        symbol: 标的代码，如 AAPL。
        connection: 可选的配置文件 ID。默认为已选择的配置文件。
        host: 可选的本地主机覆盖。
        port: 可选的本地套接字端口覆盖。
        client_id: 可选的本地客户端 ID 覆盖。
        account: 可选的账户代码筛选。
        exchange: 交易所路由，默认 SMART。
        currency: 合约货币，默认 USD。
        sec_type: 证券类型，默认 STK。
        duration: IBKR 持续时间字符串，默认 30 D。
        bar_size: IBKR K 线大小，默认 1 day。
        what_to_show: 数据类型，默认 TRADES。
        use_rth: 使用常规交易时段。
    """
    params = _trading_common_args(connection=connection, host=host, port=port, client_id=client_id, account=account)
    params.update(
        {
            "symbol": symbol,
            "exchange": exchange,
            "currency": currency,
            "sec_type": sec_type,
            "duration": duration,
            "bar_size": bar_size,
            "what_to_show": what_to_show,
            "use_rth": use_rth,
        }
    )
    registry = _get_registry()
    return registry.execute("trading_history", params)


# ---------------------------------------------------------------------------
# Swarm 团队工具
# ---------------------------------------------------------------------------


@mcp.tool
def list_swarm_presets() -> str:
    """列出可用的 Swarm 多智能体团队预设。

    每个预定义义了一组专业智能体（如投资委员会、
    量化交易台、风险委员会）协作完成复杂研究任务。
    返回预设名称、描述、智能体数量和所需变量。
    """
    from src.swarm.presets import list_presets

    presets = list_presets()
    return json.dumps(presets, ensure_ascii=False, indent=2)


@mcp.tool
async def run_swarm(
    preset_name: str,
    variables: dict[str, str],
    wait_seconds: int = 3600,
    start_only: bool = False,
    ctx: Context | None = None,
) -> str:
    """运行 Swarm 多智能体团队并向调用方流式传输进度。

    组装一组通过 DAG 工作流协作的专业智能体。
    例如，'investment_committee' 预设按顺序运行多头分析师、
    空头分析师、风险官和投资组合经理。

    使用 list_swarm_presets() 查看可用预设及其所需变量。

    此工具在 Swarm 运行期间通过 ``Context.report_progress`` 保持
    MCP 调用开放，因此调用方可以看到实时的"N/M 任务完成"更新，
    而不是静默超时。仅当 ``wait_seconds`` 耗尽时，工具才会提前
    返回当前的 ``run_id`` —— 之后调用 ``get_run_result`` 获取
    最终报告。

    Args:
        preset_name: Swarm 预设名称（如 'investment_committee'、'quant_strategy_desk'）。
        variables: 预设所需的变量（如 {"target": "AAPL.US", "market": "US"}）。
        wait_seconds: 保持 MCP 调用开放的最大秒数。默认 3600
            （1 小时）；进度通知保活意味着传输在完整预算期间
            保持连接。
        start_only: 如果为 True，启动运行并立即返回
            ``run_id`` + 当前状态。忽略 ``wait_seconds``。
    """
    import asyncio
    import time
    from src.config import load_swarm_agent_config
    from src.swarm.runtime import SwarmRuntime
    from src.swarm.store import SwarmStore, swarm_runs_root

    swarm_dir = swarm_runs_root()
    store = SwarmStore(base_dir=swarm_dir)
    # 启动时/运维信任的配置：从环境变量或磁盘配置解析。
    # MCP 调用方（此工具的调用者）无法影响路径 ——
    # 下面的 ``variables`` 参数是模板数据，绝非配置（R-06）。
    agent_config = load_swarm_agent_config()
    runtime = SwarmRuntime(store=store, agent_config=agent_config)

    try:
        run = runtime.start_run(
            preset_name, variables, include_shell_tools=_include_shell_tools
        )
    except FileNotFoundError as exc:
        return json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False)
    except ValueError as exc:
        return json.dumps({"status": "error", "error": f"DAG validation failed: {exc}"}, ensure_ascii=False)

    if start_only or wait_seconds <= 0:
        return json.dumps(
            _build_run_payload(store, run.id, preset_name, timed_out=False),
            ensure_ascii=False,
            indent=2,
        )

    # 在固定格式的进度消息中立即暴露 run_id，以便传输在运行中
    # 断开（或 MCP 客户端强制执行忽略进度通知的硬性工具调用超时）
    # 的调用方仍可通过 ``get_run_result(run_id)`` 恢复运行。
    # 解析器应按字面匹配 ``swarm_started run_id=<id>``；后续帧为自由格式。
    if ctx is not None:
        try:
            await ctx.report_progress(
                progress=0,
                total=1,
                message=f"swarm_started run_id={run.id} preset={preset_name}",
            )
        except Exception:
            pass

    terminal = {"completed", "failed", "cancelled"}
    started_at = time.monotonic()
    deadline = started_at + wait_seconds
    while True:
        payload = _build_run_payload(store, run.id, preset_name, timed_out=False)
        if payload["status"] == "error":
            return json.dumps(payload, ensure_ascii=False)
        if payload["status"] in terminal:
            return json.dumps(payload, ensure_ascii=False, indent=2)

        # 每次循环都发出一个进度帧，而非仅在状态变更时 —— MCP
        # 客户端将其用作传输保活。一个 30 分钟不转换状态的长时间
        # 任务仍然需要心跳，否则客户端会超时。
        # ``elapsed`` 使消息内容保持新鲜，以便按消息去重的
        # 客户端仍能看到更新。
        if ctx is not None:
            tasks = payload.get("tasks") or []
            total = max(1, len(tasks))
            done = sum(1 for t in tasks if t.get("status") in terminal)
            elapsed = int(time.monotonic() - started_at)
            try:
                await ctx.report_progress(
                    progress=done,
                    total=total,
                    message=f"{done}/{total} tasks complete · {elapsed}s elapsed (run {run.id})",
                )
            except Exception:
                pass

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            payload = _build_run_payload(store, run.id, preset_name, timed_out=True)
            return json.dumps(payload, ensure_ascii=False, indent=2)
        await asyncio.sleep(min(5.0, remaining))


# ---------------------------------------------------------------------------
# 市场数据工具
# ---------------------------------------------------------------------------

DEFAULT_MAX_ROWS = 250

_SOURCE_PATTERNS = [
    (re.compile(r"^\d{6}\.(SZ|SH|BJ)$", re.I), "tushare"),
    (re.compile(r"^[A-Z]+\.US$", re.I), "yfinance"),
    (re.compile(r"^\d{3,5}\.HK$", re.I), "yfinance"),
    (re.compile(r"^[A-Z]+-USDT$", re.I), "okx"),
    (re.compile(r"^[A-Z]+/USDT$", re.I), "ccxt"),
]


def _detect_source(code: str) -> str:
    for pattern, source in _SOURCE_PATTERNS:
        if pattern.match(code):
            return source
    return "tushare"


def _get_loader(source: str):
    """通过注册表获取加载器类，支持回退。"""
    from backtest.loaders.registry import get_loader_cls_with_fallback

    return get_loader_cls_with_fallback(source)


def _cap_rows(records: list, max_rows: int) -> list | dict[str, object]:
    """限制每个标的的行列表，使 MCP 载荷保持在预算内。

    max_rows==0 禁用上限（完整列表，形状不变）。负值
    max_rows 无效，将强制使用默认上限（永不无限制）。
    否则超限标的将进行*均匀步长采样* —— 每隔 step 条取一条，
    最后一条固定 —— 因此返回的序列覆盖完整范围
    （无头尾间隙，无合成的 ``_gap`` 哨兵）。在上限内的
    标的原样返回（普通列表）—— 小查询字节完全一致。
    """
    n = len(records)
    if max_rows < 0:
        max_rows = DEFAULT_MAX_ROWS  # 负值无效 -> 强制上限，永不无限制
    if max_rows == 0 or n <= max_rows:
        return records
    step = math.ceil(n / max_rows)
    sampled = records[::step]
    if sampled[-1] is not records[-1]:
        sampled = sampled + [records[-1]]
    return {
        "rows": n,
        "returned": len(sampled),
        "truncated": True,
        "policy": f"every-{step}th-row (even stride; last bar pinned)",
        "hint": "narrow the date range, coarsen interval, or set max_rows=0 for all rows",
        "data": sampled,
    }


@mcp.tool
def get_market_data(
    codes: list[str],
    start_date: str,
    end_date: str,
    source: str = "auto",
    interval: str = "1D",
    max_rows: int = DEFAULT_MAX_ROWS,
) -> str:
    """获取股票、加密货币或混合标的的 OHLCV 市场数据。

    支持的数据源：
    - "yfinance"：港股/美股（免费，如 AAPL.US、700.HK）
    - "okx"：加密货币（免费，如 BTC-USDT、ETH-USDT）
    - "tushare"：中国 A 股（需要 TUSHARE_TOKEN，如 000001.SZ）
    - "akshare"：A 股、美股、港股、期货、外汇（免费，如 000001.SZ、AAPL.US）
    - "ccxt"：100+ 交易所加密货币（免费，如 BTC/USDT）
    - "auto"：根据标的代码格式自动检测（带回退）

    Args:
        codes: 标的代码列表（如 ["AAPL.US", "BTC-USDT", "000001.SZ"]）。
        start_date: 开始日期（YYYY-MM-DD）。
        end_date: 结束日期（YYYY-MM-DD）。
        source: 数据源（"auto"、"yfinance"、"okx"、"tushare"、"akshare"、"ccxt"）。
        interval: K 线大小（1m/5m/15m/30m/1H/4H/1D，默认 "1D"）。
        max_rows: 每个标的的行数上限（默认 250），使响应保持在
            MCP token 预算内。超限标的返回均匀步长降采样
            （每隔 step 条取一条，最后一条固定）加截断元数据。
            设置 max_rows=0 获取所有行（无限制，旧行为）。
    """
    results = {}

    if source == "auto":
        groups: dict[str, list[str]] = {}
        for code in codes:
            src = _detect_source(code)
            groups.setdefault(src, []).append(code)
    else:
        groups = {source: list(codes)}

    for src, src_codes in groups.items():
        loader_cls = _get_loader(src)
        loader = loader_cls()
        try:
            data_map = loader.fetch(src_codes, start_date, end_date, interval=interval)
        except Exception:
            # 某组加载器崩溃不能丢失已解析的标的，也不能暴露为
            # 不透明的 MCP 错误；这些代码将落入下方的 _unresolved（P05）。
            logger.exception("market-data loader %r failed for %s; codes fall through to _unresolved", src, src_codes)
            data_map = {}
        for symbol, df in data_map.items():
            records = df.reset_index().to_dict(orient="records")
            for r in records:
                for k, v in r.items():
                    if hasattr(v, "isoformat"):
                        r[k] = v.isoformat()
                    elif hasattr(v, "item"):
                        r[k] = v.item()
            results[symbol] = _cap_rows(records, max_rows)

    # P05：拼写错误/后缀错误/已退市/无数据的标的以前会静默消失
    # （字典只包含成功的），与"无数据"无法区分。
    # 将每个未产出结果的请求代码显示在保留键下。
    # 增量设计：当所有代码都解析成功时完全省略，因此正常路径
    # 载荷与之前字节完全一致。
    unresolved = [c for c in codes if c not in results]
    if unresolved:
        results["_unresolved"] = unresolved

    return json.dumps(results, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Swarm 状态和历史工具
# ---------------------------------------------------------------------------


def _get_swarm_store():
    from src.swarm.store import SwarmStore, swarm_runs_root

    swarm_dir = swarm_runs_root()
    swarm_dir.mkdir(parents=True, exist_ok=True)
    return SwarmStore(base_dir=swarm_dir)


def _run_to_dict(run, *, timed_out: bool = False, is_stale: bool = False) -> dict:
    """:class:`SwarmRun` 的公共投影（实时水合）。

    ``timed_out`` 仅在 ``run_swarm`` 等待预算路径中翻转。它不会
    改变运行的实际状态 —— 调用方仍可看到 ``running`` 并稍后通过
    :func:`get_run_result` 获取最终报告。

    ``is_stale`` 是只读信号：``True`` 表示运行仍为 ``running`` 但其
    events.jsonl 已沉默超过每次运行阈值。设置此标志不会改变任何
    磁盘状态 —— 显式的 :func:`reap_stale_runs` 工具才是最终化
    过期运行的操作。
    """
    from src.swarm.serialization import run_level_error, serialize_task

    return {
        "run_id": run.id,
        "status": run.status.value,
        "preset": run.preset_name,
        "created_at": run.created_at,
        "completed_at": run.completed_at,
        "error": run_level_error(run),
        "tasks": [serialize_task(t) for t in run.tasks],
        "final_report": run.final_report,
        "total_input_tokens": run.total_input_tokens,
        "total_output_tokens": run.total_output_tokens,
        "timed_out": timed_out,
        "is_stale": is_stale,
    }


def _build_run_payload(store, run_id: str, preset_name: str | None, *, timed_out: bool) -> dict:
    """为 MCP 响应协调 + 投影运行。

    由 ``run_swarm``（轮询 + start_only）使用。成功时返回正常载荷，
    当运行记录消失（运行中目录被清除/沙箱回收）时返回
    ``{"status": "error", ...}`` 信封。
    """
    run = store.load_run(run_id)
    if run is None:
        return {"status": "error", "error": "Run record lost", "run_id": run_id}
    reconciled = store.reconcile_run(run, write=True)
    payload = _run_to_dict(
        reconciled,
        timed_out=timed_out,
        is_stale=store.is_run_stale(reconciled),
    )
    if preset_name:
        payload["preset"] = preset_name
    return payload


@mcp.tool
def get_swarm_status(run_id: str) -> str:
    """获取 Swarm 运行的当前状态。

    返回指定运行的状态、任务进度、token 使用量和 ``is_stale`` 标志。
    使用此工具轮询长时间运行的 Swarm 而不阻塞。

    Args:
        run_id: 由 run_swarm 返回的运行 ID。
    """
    store = _get_swarm_store()
    run = store.load_run(run_id)
    if run is None:
        return json.dumps({"status": "error", "error": f"Run {run_id} not found"}, ensure_ascii=False)
    reconciled = store.reconcile_run(run, write=True)
    return json.dumps(
        _run_to_dict(reconciled, is_stale=store.is_run_stale(reconciled)),
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool
def get_run_result(run_id: str) -> str:
    """获取 Swarm 运行的最终报告和任务摘要。

    读取时协调运行：宿主进程已退出但状态仍为 ``running`` 的孤立运行
    将被转换为真实的终态（从任务状态推导的 ``completed`` / ``failed``
    / ``cancelled``），因此调用方永远不会看到永久僵尸。

    Args:
        run_id: 由 run_swarm 返回的运行 ID。
    """
    store = _get_swarm_store()
    run = store.load_run(run_id)
    if run is None:
        return json.dumps({"status": "error", "error": f"Run {run_id} not found"}, ensure_ascii=False)
    reconciled = store.reconcile_run(run, write=True)
    payload = _run_to_dict(reconciled, is_stale=store.is_run_stale(reconciled))
    payload["ready"] = payload["status"] in {"completed", "failed", "cancelled"}
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool
def list_runs(limit: int = 20) -> str:
    """列出按创建时间排序的近期 Swarm 运行（最新优先）。

    每行包含任务计数和 ``is_stale`` 标志，调用方无需
    额外状态调用即可发现废弃运行。

    Args:
        limit: 最大返回运行数（默认 20）。
    """
    store = _get_swarm_store()
    runs = store.list_runs(limit=limit)
    items = []
    for run in runs:
        # write=True 使与活跃运行并列的僵尸运行被最终化；
        # 成本受 ``limit``（默认 20）限制，且大多数行已是
        # 终态 —— 对它们协调是无操作。
        reconciled = store.reconcile_run(run, write=True)
        counts = {"total": len(reconciled.tasks)}
        for t in reconciled.tasks:
            counts[t.status.value] = counts.get(t.status.value, 0) + 1
        items.append(
            {
                "run_id": reconciled.id,
                "preset": reconciled.preset_name,
                "status": reconciled.status.value,
                "is_stale": store.is_run_stale(reconciled),
                "created_at": reconciled.created_at,
                "completed_at": reconciled.completed_at,
                "task_counts": counts,
                "total_input_tokens": reconciled.total_input_tokens,
                "total_output_tokens": reconciled.total_output_tokens,
            }
        )
    return json.dumps(items, ensure_ascii=False, indent=2)


@mcp.tool
def reap_stale_runs() -> str:
    """将宿主进程已死亡的每个 ``running`` 运行标记为 ``failed``。

    遍历 Swarm 存储，应用每次运行的过期阈值，并最终化
    任何已沉默超过阈值的运行（写入 ``run.json`` +
    ``tasks/*.json`` + 追加 ``run_reaped`` 事件）。
    已终态的运行和仍活跃的运行不受影响。

    Returns:
        已回收运行 ID 的 JSON 列表（无过期时为空）。
    """
    store = _get_swarm_store()
    reaped = store.reap_stale_running_runs()
    return json.dumps({"reaped": reaped}, ensure_ascii=False, indent=2)


@mcp.tool
def retry_run(run_id: str) -> str:
    """重试失败、过期或已取消的 Swarm 运行。

    使用与原始运行相同的预设和变量重新启动一个全新运行；
    原始运行作为记录保留不变。在通过 ``list_runs`` 发现
    ``failed`` 或过期运行后使用此工具。仍在 ``running`` 的
    运行无法重试 —— 请先取消或回收。

    Args:
        run_id: 要重试的运行 ID（来自 ``list_runs`` / ``get_swarm_status``）。

    Returns:
        新创建运行的 JSON 载荷（``run_id`` / ``status`` /
        ``preset`` …），或运行缺失/活跃时的 ``error`` 对象。
    """
    from src.config import load_swarm_agent_config
    from src.swarm.models import RunStatus
    from src.swarm.runtime import SwarmRuntime

    store = _get_swarm_store()
    loaded = store.load_run(run_id)
    if loaded is None:
        return json.dumps({"status": "error", "error": f"Run {run_id} not found"}, ensure_ascii=False)

    # 先协调，使宿主已死亡的僵尸 "running" 运行被降级，
    # 然后我们再基于状态门控；只有真正活跃的运行才会阻止重试。
    reconciled = store.reconcile_run(loaded, write=True)
    if reconciled.status == RunStatus.running:
        return json.dumps(
            {"status": "error", "error": "Cannot retry a running run. Cancel or reap it first."},
            ensure_ascii=False,
        )

    agent_config = load_swarm_agent_config()
    runtime = SwarmRuntime(store=store, agent_config=agent_config)
    try:
        new_run = runtime.start_run(
            reconciled.preset_name,
            reconciled.user_vars or {},
            include_shell_tools=_include_shell_tools,
        )
    except FileNotFoundError as exc:
        return json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False)
    except ValueError as exc:
        return json.dumps({"status": "error", "error": f"DAG validation failed: {exc}"}, ensure_ascii=False)

    return json.dumps(
        _build_run_payload(store, new_run.id, new_run.preset_name, timed_out=False),
        ensure_ascii=False,
        indent=2,
    )


# ---------------------------------------------------------------------------
# 交易日志工具
# ---------------------------------------------------------------------------


@mcp.tool
def analyze_trade_journal(
    file_path: str,
    analysis_type: str = "full",
    filter_expr: str = "",
) -> str:
    """分析用户的交易日志（CSV/Excel 券商导出）并返回
    交易画像和行为诊断。

    解析 同花顺 / 东方财富 / 富途 / 通用格式（编码自动检测）。
    输出（JSON）：
      - profile：持仓天数、频率、胜率、盈亏比、热门标的、
                 市场分布、小时分布
      - behaviors：处置效应、过度交易、追涨、
                   锚定效应（每项含严重程度 + 数值证据）

    Args:
        file_path: 上传的 CSV/Excel 文件的绝对路径。
        analysis_type: "full" | "profile" | "behavior" | "strategy"。
        filter_expr: 可选筛选器（如 "2026-01 to 2026-03"、
                     "symbol=600519.SH"、"market=china_a"）。
    """
    registry = _get_registry()
    return registry.execute(
        "analyze_trade_journal",
        {
            "file_path": file_path,
            "analysis_type": analysis_type,
            "filter_expr": filter_expr,
        },
    )


# ---------------------------------------------------------------------------
# 影子账户工具（4 个）
# ---------------------------------------------------------------------------


@mcp.tool
def extract_shadow_strategy(
    journal_path: str,
    min_support: int = 3,
    max_rules: int = 5,
) -> str:
    """从用户交易日志中的盈利往返交易中提取影子账户画像
    （3-5 条人类可读的 if-then 规则）。

    如果日志尚未解析，请先运行 `analyze_trade_journal`。
    返回 shadow_id + 规则预览。画像持久化到
    ~/.vibe-trading/shadow_accounts/。

    Args:
        journal_path: CSV/Excel 券商导出文件的路径。
        min_support: 支持一条规则所需的最少盈利往返交易数。
        max_rules: 最大返回规则数（通常 3-5）。
    """
    registry = _get_registry()
    return registry.execute(
        "extract_shadow_strategy",
        {
            "journal_path": journal_path,
            "min_support": min_support,
            "max_rules": max_rules,
        },
    )


@mcp.tool
def run_shadow_backtest(
    shadow_id: str,
    window_start: str = "",
    window_end: str = "",
    markets: list[str] | None = None,
    journal_path: str = "",
) -> str:
    """对影子账户画像运行多市场回测（A 股/港股/美股/加密货币）
    并计算与用户实际交易的增量 PnL 归因。

    需要先运行 `extract_shadow_strategy`。

    Args:
        shadow_id: 由 extract_shadow_strategy 返回的 ID。
        window_start: ISO 日期，默认今天-1年。
        window_end: ISO 日期，默认今天。
        markets: ["china_a", "hk", "us", "crypto"] 的子集，默认全部四个。
        journal_path: 原始日志路径（启用归因），可选。
    """
    registry = _get_registry()
    params: dict[str, Any] = {"shadow_id": shadow_id}
    if window_start:
        params["window_start"] = window_start
    if window_end:
        params["window_end"] = window_end
    if markets:
        params["markets"] = markets
    if journal_path:
        params["journal_path"] = journal_path
    return registry.execute("run_shadow_backtest", params)


@mcp.tool
def render_shadow_report(
    shadow_id: str,
    include_today_signals: bool = True,
    window_start: str = "",
    window_end: str = "",
    journal_path: str = "",
) -> str:
    """渲染影子账户 HTML/PDF 报告（8 个章节 + 图表）。
    如果没有缓存回测，则自动运行一次。

    Args:
        shadow_id: 影子账户 ID。
        include_today_signals: 包含今日市场扫描章节。
        window_start: 可选的回测窗口覆盖。
        window_end: 可选的回测窗口覆盖。
        journal_path: 原始日志路径（用于归因），可选。
    """
    registry = _get_registry()
    params: dict[str, Any] = {
        "shadow_id": shadow_id,
        "include_today_signals": include_today_signals,
    }
    if window_start:
        params["window_start"] = window_start
    if window_end:
        params["window_end"] = window_end
    if journal_path:
        params["journal_path"] = journal_path
    return registry.execute("render_shadow_report", params)


@mcp.tool
def scan_shadow_signals(
    shadow_id: str,
    date: str = "",
    per_market: int = 3,
) -> str:
    """列出今日符合影子账户入场节奏的标的
    （仅供研究使用 —— 非交易建议）。

    Args:
        shadow_id: 影子账户 ID。
        date: ISO YYYY-MM-DD 目标日期，默认今天。
        per_market: 每个市场的最大信号数。
    """
    registry = _get_registry()
    params: dict[str, Any] = {"shadow_id": shadow_id, "per_market": per_market}
    if date:
        params["date"] = date
    return registry.execute("scan_shadow_signals", params)


# ---------------------------------------------------------------------------
# 入口点
# ---------------------------------------------------------------------------


def main():
    """`vibe-trading-mcp` CLI 命令的入口点。"""
    global _include_shell_tools, _registry
    import argparse

    parser = argparse.ArgumentParser(description="Vibe-Trading MCP Server")
    parser.add_argument("--transport", choices=["stdio", "sse"], default="stdio", help="MCP transport (default: stdio)")
    parser.add_argument("--port", type=int, default=8900, help="SSE port (only used with --transport sse)")
    args = parser.parse_args()
    _include_shell_tools = True if args.transport == "stdio" else _env_shell_tools_enabled()
    _registry = None
    _get_registry()  # 预热：避免首次 tools/call 在 FastMCP 工作线程内延迟初始化时死锁

    if args.transport == "sse":
        mcp.run(transport="sse", port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
