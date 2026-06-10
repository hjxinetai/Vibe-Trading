---
name: social-media-intelligence
description: "社交媒体情报：从 Twitter/X、Telegram、Discord 和 Reddit 提取金融信号，用于情绪驱动的交易策略。"
category: tool
---

# 社交媒体情报

> 本 skill 整合了 Twitter/X、Telegram、Discord 和 Reddit 上的金融情报收集方法和量化应用。
> 灵感来自 `himself65/finance-skills` 模块，如 `discord-reader`、`telegram-reader` 和 `twitter-reader`。

---

## 1. 四大金融社交平台概览

### 1.1 Twitter/X — FinTwit 生态

**核心角色**

| 角色类型 | 代表性账号特征 | 信号价值 |
|---------|------------|---------|
| 卖方分析师 | 机构背景，财报季密集发帖 | 中等，略有滞后 |
| 基金经理 | 持仓观点，行业判断 | 高，但夹杂主观意见 |
| 宏观评论员 | 美联储解读，宏观数据反应 | 高，良好的情绪晴雨表 |
| 加密KOL | 链上解读，项目背书 | 波动极大，操纵风险高 |
| 散户噪音 | Meme传播，羊群情绪 | 极端时具有逆向信号价值 |

**核心 FinTwit 圈子**
- `$TICKER` cashtag 系统直接将讨论映射到资产
- 财报季前后情绪模式
- 对政策/宏观事件的实时反应速度，通常领先传统媒体15-60分钟

---

### 1.2 Telegram — 加密情报核心阵地

**频道类型**

| 频道类型 | 内容特征 | 使用方式 |
|---------|---------|---------|
| 信号频道 | 具体买卖点位，止损/止盈 | 作为情绪温度计使用，不要盲目跟单 |
| 研究推送频道 | 机构PDF报告，链上数据 | 汇总信息，提取关键数字 |
| 宏观快讯频道 | FOMC、CPI等实时解读 | 事件驱动信号 |
| 项目官方频道 | 代币经济学更新，合作公告 | 潜在alpha，但需要过滤 |
| 巨鲸警报频道 | 大额链上转账提醒 | 资金流向信号 |

---

### 1.3 Discord — 量化社区与项目生态

**重要社区类型**
- 量化/DeFi研究社区，如 Degen Spartan 和 Messari Research
- 加密项目官方 Discord，包含治理讨论和开发进展
- 专注于期权流和链上分析的交社区
- NFT/GameFi 项目，包含地板价提醒和活动监控

**Discord 的独特价值**
- 社区活跃度直接反映项目健康度
- 开发者频道如 `#dev` 和 `#build` 展示实现活动
- 治理参与度表明代币持有者继续参与的意愿

---

### 1.4 Reddit — 散户情绪晴雨表

**核心子版块**

| 子版块 | 核心用户群 | 主要信号 |
|-------|---------|---------|
| r/wallstreetbets | 散户期权交易者 | Meme股热度，异常期权讨论 |
| r/investing | 价值导向散户投资者 | 长期情绪，ETF资金流 |
| r/cryptocurrency | 加密散户 | BTC/ETH周期情绪 |
| r/stocks | 一般股票讨论者 | 财报季情绪 |
| r/options | 期权策略社区 | 异常IV相关话题 |

---

## 2. 数据收集方法

### 2.1 Twitter/X 数据收集

**工具选项**

```python
# 选项A：官方 API v2（付费，基础层起价 $100/月）
# 适用于：合规优先的生产环境
from tweepy import Client

client = Client(bearer_token=os.getenv("TWITTER_BEARER_TOKEN"))

# 搜索过去7天讨论某个cashtag的推文
def fetch_cashtag_tweets(ticker: str, max_results: int = 100) -> list[dict]:
    """收集指定ticker的Twitter讨论数据。

    Args:
        ticker: 股票代码，如 AAPL 或 BTC
        max_results: 返回推文最大数量，10到100之间

    Returns:
        推文列表，每条包含 id / text / created_at / public_metrics
    """
    query = f"${ticker} -is:retweet lang:en"
    tweets = client.search_recent_tweets(
        query=query,
        max_results=max_results,
        tweet_fields=["created_at", "public_metrics", "author_id"],
    )
    return [t.data for t in tweets.data or []]


# 选项B：ntscraper（非官方，免费，有频率限制）
# 适用于：研究/历史回测
# pip install ntscraper
from ntscraper import Nitter

scraper = Nitter()
tweets = scraper.get_tweets("$AAPL", mode="term", number=50)
```

**数据模式（Twitter JSON Schema）**

```json
{
  "platform": "twitter",
  "collected_at": "2026-03-29T08:00:00Z",
  "query": "$AAPL",
  "items": [
    {
      "id": "tweet_id_string",
      "text": "tweet text",
      "created_at": "ISO8601 timestamp",
      "author": {
        "id": "user_id",
        "username": "handle",
        "followers_count": 50000,
        "verified": false
      },
      "metrics": {
        "like_count": 120,
        "retweet_count": 45,
        "reply_count": 23,
        "quote_count": 8
      },
      "sentiment_score": null,
      "tags": ["$AAPL", "#earnings"]
    }
  ]
}
```

**建议采集频率**
- 财报季/重大事件：实时，每5分钟轮询
- 常规监控：每小时
- 历史回填：每日批量

---

### 2.2 Telegram 数据收集

**工具**

```python
# Telethon — 官方 MTProto 客户端，需要 API_ID + API_HASH
# pip install telethon
from telethon.sync import TelegramClient
from telethon import functions

API_ID = int(os.getenv("TELEGRAM_API_ID"))
API_HASH = os.getenv("TELEGRAM_API_HASH")

async def fetch_channel_messages(
    channel_username: str,
    limit: int = 200,
    offset_date: datetime | None = None,
) -> list[dict]:
    """从Telegram频道收集历史消息。

    Args:
        channel_username: 频道用户名（不含@），如 "whale_alert"
        limit: 最大消息数
        offset_date: 回溯起始时间

    Returns:
        消息列表，包含 id / text / date / views / forwards
    """
    async with TelegramClient("session", API_ID, API_HASH) as client:
        messages = []
        async for msg in client.iter_messages(
            channel_username, limit=limit, offset_date=offset_date
        ):
            if msg.text:
                messages.append({
                    "id": msg.id,
                    "text": msg.text,
                    "date": msg.date.isoformat(),
                    "views": getattr(msg, "views", 0),
                    "forwards": getattr(msg, "forwards", 0),
                })
        return messages
```

**数据模式（Telegram JSON Schema）**

```json
{
  "platform": "telegram",
  "channel": "whale_alert",
  "collected_at": "2026-03-29T08:00:00Z",
  "items": [
    {
      "id": 12345,
      "text": "message text",
      "date": "ISO8601 timestamp",
      "views": 85000,
      "forwards": 320,
      "has_media": false,
      "reply_to_msg_id": null,
      "sentiment_score": null
    }
  ]
}
```

**建议采集频率**
- 巨鲸警报/快讯频道：实时推送，webhook模式
- 信号频道：每30分钟
- 研究频道：每日

---

### 2.3 Discord 数据收集

**工具**

```python
# discord.py — 官方 Bot API，需要 Bot Token + 服务器邀请权限
# pip install discord.py
import discord
from discord.ext import commands

async def fetch_channel_history(
    channel_id: int,
    limit: int = 500,
    after: datetime | None = None,
) -> list[dict]:
    """从Discord频道收集消息历史。

    Args:
        channel_id: Discord频道ID
        limit: 最大消息数，每次请求上限500
        after: 回溯起始时间戳

    Returns:
        消息列表，包含 id / content / timestamp / author / reactions
    """
    bot = commands.Bot(command_prefix="!")
    messages = []

    @bot.event
    async def on_ready():
        channel = bot.get_channel(channel_id)
        async for msg in channel.history(limit=limit, after=after):
            messages.append({
                "id": str(msg.id),
                "content": msg.content,
                "timestamp": msg.created_at.isoformat(),
                "author": {
                    "id": str(msg.author.id),
                    "name": msg.author.name,
                    "bot": msg.author.bot,
                },
                "reaction_count": sum(r.count for r in msg.reactions),
                "attachments": len(msg.attachments),
            })
        await bot.close()

    await bot.start(os.getenv("DISCORD_BOT_TOKEN"))
    return messages
```

**数据模式（Discord JSON Schema）**

```json
{
  "platform": "discord",
  "guild_id": "server_id_string",
  "channel_id": "channel_id_string",
  "channel_name": "general-trading",
  "collected_at": "2026-03-29T08:00:00Z",
  "items": [
    {
      "id": "message_id_string",
      "content": "message text",
      "timestamp": "ISO8601 timestamp",
      "author": {
        "id": "user_id_string",
        "name": "username#1234",
        "roles": ["Member", "Whale"],
        "bot": false
      },
      "reaction_count": 42,
      "thread_count": 3,
      "sentiment_score": null
    }
  ]
}
```

**建议采集频率**
- 活跃交易社区：每小时
- 项目官方频道：每4小时
- 治理频道：每日

---

### 2.4 Reddit 数据收集

**工具**

```python
# PRAW — 官方 Reddit Python 封装，免费API
# pip install praw
import praw

def fetch_subreddit_posts(
    subreddit_name: str,
    mode: str = "hot",
    limit: int = 100,
    time_filter: str = "day",
) -> list[dict]:
    """从子版块收集热门帖子及相关元数据。

    Args:
        subreddit_name: 子版块名称，如 "wallstreetbets"
        mode: 排序模式："hot" / "new" / "top" / "rising"
        limit: 最大帖子数
        time_filter: top模式的时间过滤器，如 "hour" / "day" / "week"

    Returns:
        帖子列表，包含 id / title / score / comments / created_utc
    """
    reddit = praw.Reddit(
        client_id=os.getenv("REDDIT_CLIENT_ID"),
        client_secret=os.getenv("REDDIT_CLIENT_SECRET"),
        user_agent="vibe-trading/1.0",
    )
    subreddit = reddit.subreddit(subreddit_name)
    posts = []

    fetch_fn = {
        "hot": subreddit.hot,
        "new": subreddit.new,
        "top": lambda limit: subreddit.top(time_filter=time_filter, limit=limit),
        "rising": subreddit.rising,
    }[mode]

    for post in fetch_fn(limit=limit):
        posts.append({
            "id": post.id,
            "title": post.title,
            "selftext": post.selftext[:500],  # 截断正文
            "score": post.score,
            "upvote_ratio": post.upvote_ratio,
            "num_comments": post.num_comments,
            "created_utc": post.created_utc,
            "url": post.url,
            "flair": post.link_flair_text,
        })
    return posts
```

**数据模式（Reddit JSON Schema）**

```json
{
  "platform": "reddit",
  "subreddit": "wallstreetbets",
  "collected_at": "2026-03-29T08:00:00Z",
  "items": [
    {
      "id": "post_id",
      "title": "post title",
      "selftext": "body summary (500 chars)",
      "score": 12500,
      "upvote_ratio": 0.94,
      "num_comments": 847,
      "created_utc": 1743206400.0,
      "flair": "YOLO",
      "mentioned_tickers": ["GME", "AMC"],
      "sentiment_score": null
    }
  ]
}
```

**建议采集频率**
- r/wallstreetbets 开盘前后：每30分钟
- r/investing / r/stocks：每4小时
- r/cryptocurrency：每小时

---

### 2.5 合规与隐私注意事项

**必须遵守**
- Twitter API 条款：不得将数据转售给第三方；遵守频率限制，如基础层每月500,000条推文限额
- Telegram 私人消息不得收集；仅公开频道/群组在范围内
- Discord 必须通过官方 Bot API 访问；自建 bot 违反 ToS，可能被封禁
- Reddit PRAW 频率限制：认证用户60次请求/分钟

**数据存储规则**
- 用户ID以哈希等掩码形式存储；不保留原始用户名
- 原始文本仅本地存储，不通过公共API暴露
- 定期清除30天以上的原始数据，仅保留聚合指标

---

## 3. 情绪量化方法论

### 3.1 文本情绪评分

#### 选项A：VADER（轻量级，英文，适合短社交帖子）

```python
# pip install vaderSentiment
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

def vader_score(text: str) -> dict:
    """使用VADER对社交媒体文本进行情绪评分。

    Args:
        text: 原始社交媒体文本，如推文、帖子或消息

    Returns:
        {'pos': float, 'neg': float, 'neu': float, 'compound': float}
        compound 在 [-1, 1] 范围内，> 0.05 为正面，< -0.05 为负面
    """
    analyzer = SentimentIntensityAnalyzer()
    return analyzer.polarity_scores(text)
```

**特点**：无需GPU，适合高频批处理；对金融俚语如"bull"或"moon"的理解较弱。

#### 选项B：FinBERT（金融专用 BERT）

```python
# pip install transformers torch
from transformers import pipeline

_finbert = None

def get_finbert():
    """延迟加载FinBERT模型。首次调用大约需要1-2秒。"""
    global _finbert
    if _finbert is None:
        _finbert = pipeline(
            "text-classification",
            model="ProsusAI/finbert",
            tokenizer="ProsusAI/finbert",
        )
    return _finbert

def finbert_score(text: str) -> dict:
    """使用FinBERT对金融文本进行情绪分类。

    Args:
        text: 金融相关文本，截断至512个token

    Returns:
        {'label': 'positive'|'negative'|'neutral', 'score': float}
    """
    result = get_finbert()(text[:512])[0]
    score_map = {"positive": 1.0, "neutral": 0.0, "negative": -1.0}
    return {
        "label": result["label"],
        "score": score_map[result["label"]] * result["score"],
    }
```

**特点**：对金融术语如 earnings、guidance、beat/miss 的理解更强；大批量处理建议使用GPU加速。

#### 选项C：基于LLM（精度最高，最适合长篇复杂文本）

```python
def llm_sentiment(text: str, ticker: str | None = None) -> dict:
    """使用LLM分析复杂金融文本的情绪。

    Args:
        text: 原始文本，如报告摘要或Discord讨论串
        ticker: 相关资产代码（如有）

    Returns:
        {'score': float[-1,1], 'label': str, 'reason': str}

    Note:
        每次调用大约消耗500个token。
        仅在VADER/FinBERT置信度低于0.6的样本上使用。
    """
    context = f"Ticker: {ticker}\n" if ticker else ""
    prompt = f"""{context}分析以下金融文本的情绪并返回JSON：
{{"score": <-1到1的浮点数>, "label": <"bullish"|"bearish"|"neutral">, "reason": <一句话解释>}}

文本：{text[:1000]}"""
    # 调用当前agent的LLM接口
    from src.providers.base import get_llm
    response = get_llm().invoke(prompt)
    import json
    return json.loads(response.content)
```

**按场景推荐**

| 场景 | 推荐方法 | 原因 |
|-----|---------|------|
| 实时Twitter/Reddit批处理 | VADER | 低延迟，无需GPU |
| 财报相关文本 | FinBERT | 金融术语理解强 |
| Telegram研究摘要 | 基于LLM | 长文本和细微含义处理更好 |
| 多轮Discord讨论 | FinBERT + LLM | 精度与成本的良好平衡 |

---

### 3.2 讨论热度指标

```python
import pandas as pd
import numpy as np

def compute_buzz_metrics(df: pd.DataFrame, window: str = "1H") -> pd.DataFrame:
    """计算时序讨论热度指标。

    Args:
        df: 包含 timestamp / platform / ticker 列的消息 DataFrame
        window: 聚合窗口，如 "1H" / "4H" / "1D"

    Returns:
        时序 DataFrame，包含：
        - msg_count: 消息量
        - unique_authors: 不同活跃用户数
        - topic_freq: 话题频率，即ticker消息量/总消息量
        - engagement_score: 加权互动数
        - buzz_zscore: 消息量Z分数，用于异常检测
    """
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.set_index("timestamp").sort_index()

    result = df.resample(window).agg(
        msg_count=("text", "count"),
        unique_authors=("author_id", "nunique"),
        total_engagement=("engagement", "sum"),
    )

    # 话题频率，即相对热度。
    total = df.resample(window)["text"].count()
    result["topic_freq"] = result["msg_count"] / total.replace(0, np.nan)

    # 使用30窗口滚动基线的Z分数异常检测。
    roll_mean = result["msg_count"].rolling(30, min_periods=5).mean()
    roll_std = result["msg_count"].rolling(30, min_periods=5).std()
    result["buzz_zscore"] = (result["msg_count"] - roll_mean) / roll_std.replace(0, np.nan)

    return result
```

**关键热度指标**
- `msg_count`：原始消息数，衡量绝对关注度
- `unique_authors`：不同用户数，减少bot/垃圾信息干扰
- `buzz_zscore > 2.0`：异常热度，触发警报
- `topic_freq`：相对热度，控制全市场情绪放大效应

---

### 3.3 情绪极端值（恐惧/贪婪指标）

```python
def compute_fear_greed_index(
    sentiment_series: pd.Series,
    buzz_series: pd.Series,
    lookback: int = 30,
) -> pd.Series:
    """构建CNN风格的恐惧与贪婪指数。

    Args:
        sentiment_series: 日均情绪值，范围 [-1, 1]
        buzz_series: 日消息量序列
        lookback: 用于百分位排名的历史窗口天数

    Returns:
        恐惧与贪婪指数，范围 [0, 100]
        0-20: 极度恐惧
        20-40: 恐惧
        40-60: 中性
        60-80: 贪婪
        80-100: 极度贪婪

    Note:
        极度贪婪（>80）通常是短期顶部信号。
        极度恐惧（<20）通常是短期底部信号。
    """
    # 按百分位排名标准化情绪。
    sentiment_rank = sentiment_series.rolling(lookback).rank(pct=True) * 100

    # 按百分位排名标准化热度。
    buzz_rank = buzz_series.rolling(lookback).rank(pct=True) * 100

    # 加权组合：60%情绪 + 40%热度。
    fear_greed = 0.6 * sentiment_rank + 0.4 * buzz_rank

    return fear_greed.clip(0, 100)
```

**极端情绪阈值**

| 范围 | 状态 | 历史含义 | 交易解读 |
|---------|-----|---------|---------|
| 0-20 | 极度恐惧 | 恐慌抛售，流动性压力 | 逆向做多候选 |
| 20-40 | 恐惧 | 悲观蔓延 | 等待企稳观察 |
| 40-60 | 中性 | 情绪平衡 | 让基本面主导 |
| 60-80 | 贪婪 | 乐观主导 | 减仓降险候选 |
| 80-100 | 极度贪婪 | FOMO驱动的散户涌入 | 逆向做空候选 |

---

### 3.4 散户 vs 机构情绪

```python
def classify_author_type(author: dict) -> str:
    """使用画像特征将账号分类为散户/机构/KOL。

    Args:
        author: 包含 followers_count / verified / account_age_days /
                tweet_count / following_count 的字典

    Returns:
        'institutional': 机构账号
        'kol': 高影响力KOL
        'retail': 散户用户
        'bot_risk': 疑似bot

    Note:
        机构情绪权重应高于KOL，
        KOL权重应高于散户。散户极端值通常具有逆向价值。
    """
    followers = author.get("followers_count", 0)
    verified = author.get("verified", False)
    age_days = author.get("account_age_days", 0)
    tweet_count = author.get("tweet_count", 0)

    # Bot风险检测
    if age_days < 30 and tweet_count > 1000:
        return "bot_risk"
    if tweet_count > 0 and (tweet_count / max(age_days, 1)) > 50:
        return "bot_risk"

    # 机构特征：已认证且受众大
    if verified and followers > 100_000:
        return "institutional"

    # KOL：粉丝多但不一定已认证
    if followers > 10_000:
        return "kol"

    return "retail"


def weighted_sentiment(
    df: pd.DataFrame,
    weights: dict | None = None,
) -> pd.Series:
    """按作者类别计算加权情绪。

    Args:
        df: 包含 sentiment_score / author_type / timestamp 的 DataFrame
        weights: 可选的类别权重，默认 institutional:3, kol:2, retail:1

    Returns:
        日加权情绪时间序列
    """
    if weights is None:
        weights = {"institutional": 3.0, "kol": 2.0, "retail": 1.0, "bot_risk": 0.0}

    df["weight"] = df["author_type"].map(weights).fillna(1.0)
    df["weighted_sentiment"] = df["sentiment_score"] * df["weight"]

    return (
        df.groupby(df["timestamp"].dt.date)
        .apply(lambda g: g["weighted_sentiment"].sum() / g["weight"].sum())
        .rename("weighted_sentiment")
    )
```

---

## 4. 将社交信号用作因子

### 4.1 社交情绪因子构建与 IC / ICIR 检验

```python
import pandas as pd
import numpy as np
from scipy.stats import spearmanr

def compute_ic(
    factor_series: pd.Series,
    forward_return: pd.Series,
    method: str = "spearman",
) -> float:
    """计算单期因子IC（信息系数）。

    Args:
        factor_series: 截面因子值，如同日按ticker的情绪
        forward_return: 对应的前向N日收益
        method: "spearman" 为秩相关或 "pearson"

    Returns:
        IC在[-1, 1]范围内。|IC| > 0.05 有用，> 0.1 为强。
    """
    aligned = pd.concat([factor_series, forward_return], axis=1).dropna()
    if len(aligned) < 5:
        return np.nan

    if method == "spearman":
        ic, _ = spearmanr(aligned.iloc[:, 0], aligned.iloc[:, 1])
    else:
        ic = aligned.iloc[:, 0].corr(aligned.iloc[:, 1])
    return ic


def compute_icir(ic_series: pd.Series) -> float:
    """计算ICIR，即IC的信息比率。

    Args:
        ic_series: IC值的时间序列

    Returns:
        ICIR = mean(IC) / std(IC)，> 0.5 有用，> 1.0 为强
    """
    return ic_series.mean() / ic_series.std() if ic_series.std() > 0 else np.nan


# 示例因子构建工作流
def build_sentiment_factor(
    raw_data: pd.DataFrame,
    forward_days: int = 5,
) -> dict:
    """构建完整的社交情绪因子并检验其有效性。

    Args:
        raw_data: 包含 date / ticker / sentiment_score / author_type 的原始数据
        forward_days: 前向收益天数

    Returns:
        {'factor': DataFrame, 'ic_series': Series, 'icir': float}
    """
    # 1. 截面标准化
    factor = (
        raw_data.groupby("date")["sentiment_score"]
        .transform(lambda x: (x - x.mean()) / (x.std() + 1e-8))
    )

    # 2. 逐期计算IC
    ic_list = []
    dates = raw_data["date"].unique()
    for date in sorted(dates)[:-forward_days]:
        fwd_date = dates[dates > date][:forward_days][-1]
        f = raw_data[raw_data["date"] == date].set_index("ticker")["sentiment_norm"]
        r = raw_data[raw_data["date"] == fwd_date].set_index("ticker")["return"]
        ic_list.append((date, compute_ic(f, r)))

    ic_series = pd.Series(dict(ic_list))
    return {
        "factor": factor,
        "ic_series": ic_series,
        "ic_mean": ic_series.mean(),
        "icir": compute_icir(ic_series),
    }
```

**IC / ICIR 评级**

| 指标 | 弱 | 有用 | 强 |
|-----|----|----|---|
| \|IC\| | < 0.03 | 0.03-0.08 | > 0.08 |
| ICIR | < 0.3 | 0.3-0.8 | > 0.8 |
| IC正率 | < 50% | 50-60% | > 60% |

---

### 4.2 对传统因子正交化

```python
def orthogonalize_sentiment(
    sentiment_factor: pd.Series,
    traditional_factors: pd.DataFrame,
) -> pd.Series:
    """将情绪因子对传统因子正交化。

    Args:
        sentiment_factor: 截面标准化后的原始情绪因子
        traditional_factors: 传统因子矩阵，如规模/动量/估值

    Returns:
        去除共有成分后的纯情绪因子，即残差

    Note:
        正交化通常会降低IC，但提高因子独立性
        并减少多因子组合中的重复计算。
    """
    from sklearn.linear_model import LinearRegression
    import numpy as np

    # 对传统因子回归并保留残差。
    X = traditional_factors.fillna(0).values
    y = sentiment_factor.fillna(0).values

    reg = LinearRegression(fit_intercept=True).fit(X, y)
    residual = y - reg.predict(X)

    return pd.Series(residual, index=sentiment_factor.index)
```

---

### 4.3 跨平台情绪聚合权重

```python
PLATFORM_WEIGHTS = {
    # 权重依据：历史IC贡献 + 信息质量
    "twitter_institutional": 0.35,
    "twitter_kol": 0.20,
    "telegram_signal": 0.15,
    "telegram_research": 0.15,
    "discord_community": 0.10,
    "reddit_wsb": 0.05,
}

def aggregate_platform_sentiment(platform_scores: dict[str, float]) -> float:
    """使用权重聚合多平台情绪得分。

    Args:
        platform_scores: {平台key: 情绪得分} 的字典，得分在 [-1, 1] 范围内

    Returns:
        聚合情绪得分，在 [-1, 1] 范围内
    """
    total_weight = 0.0
    weighted_sum = 0.0

    for platform, score in platform_scores.items():
        weight = PLATFORM_WEIGHTS.get(platform, 0.05)
        weighted_sum += score * weight
        total_weight += weight

    return weighted_sum / total_weight if total_weight > 0 else 0.0
```

---

### 4.4 情绪反转信号

```python
def detect_sentiment_reversal(
    fg_index: pd.Series,
    price_series: pd.Series,
    extreme_threshold: float = 80.0,
    fear_threshold: float = 20.0,
    confirmation_days: int = 3,
) -> pd.DataFrame:
    """从情绪极端值检测反转信号。

    Args:
        fg_index: 恐惧与贪婪指数，范围 [0, 100]
        price_series: 对应的价格序列
        extreme_threshold: 极度贪婪阈值，默认80
        fear_threshold: 极度恐惧阈值，默认20
        confirmation_days: 确认所需天数

    Returns:
        包含 signal / direction / strength 的 DataFrame
        signal = 1: 持续极度贪婪导致的做空信号
        signal = -1: 持续极度恐惧导致的做多信号
        signal = 0: 无信号

    Note:
        情绪反转通常滞后于精确顶部或底部，
        但仍可领先约3-10个交易日。
        与价格动量或成交量异常结合使用。
    """
    signals = pd.DataFrame(index=fg_index.index)
    signals["fg"] = fg_index
    signals["signal"] = 0
    signals["direction"] = ""
    signals["strength"] = 0.0

    # 持续极度贪婪 → 做空信号
    greed_mask = (fg_index > extreme_threshold).rolling(confirmation_days).sum() == confirmation_days
    signals.loc[greed_mask, "signal"] = 1
    signals.loc[greed_mask, "direction"] = "short"
    signals.loc[greed_mask, "strength"] = (fg_index - extreme_threshold).clip(0) / 20

    # 持续极度恐惧 → 做多信号
    fear_mask = (fg_index < fear_threshold).rolling(confirmation_days).sum() == confirmation_days
    signals.loc[fear_mask, "signal"] = -1
    signals.loc[fear_mask, "direction"] = "long"
    signals.loc[fear_mask, "strength"] = (fear_threshold - fg_index).clip(0) / 20

    return signals
```

---

## 5. 平台专项分析

### 5.1 Twitter：KOL影响力追踪 + 财报情绪

**KOL影响力量化**

```python
def compute_kol_influence_score(author: dict, recent_tweets: list[dict]) -> float:
    """量化Twitter KOL的市场影响力。

    Args:
        author: 账号元数据，包括粉丝数、认证状态和账号年龄
        recent_tweets: 最近20条推文，包括互动指标

    Returns:
        影响力得分，范围 [0, 100]

    Note:
        得分超过70的KOL发帖后通常会使相关资产的
        1小时已实现波动率提升约15%。
    """
    # 粉丝质量得分，使用对数粉丝数
    follower_score = min(np.log10(max(author["followers_count"], 1)) / 7, 1.0) * 40

    # 互动率 = 近期平均互动 / 粉丝数
    avg_engagement = np.mean([
        t["metrics"]["like_count"] + t["metrics"]["retweet_count"] * 2
        for t in recent_tweets
    ])
    engagement_rate = avg_engagement / max(author["followers_count"], 1)
    engagement_score = min(engagement_rate * 1000, 1.0) * 30

    # 账号年龄可信度得分
    age_score = min(author["account_age_days"] / 1825, 1.0) * 20  # 5年满分

    # 认证加成
    verified_bonus = 10 if author["verified"] else 0

    return follower_score + engagement_score + age_score + verified_bonus
```

**财报前后情绪变化**

```python
def analyze_earnings_sentiment_shift(
    ticker: str,
    earnings_date: str,
    sentiment_df: pd.DataFrame,
    window_days: int = 5,
) -> dict:
    """分析Twitter在财报前后的情绪变化。

    Args:
        ticker: 股票代码
        earnings_date: 财报日期，格式 YYYY-MM-DD
        sentiment_df: 包含 date / sentiment_score 的日时间序列
        window_days: 财报日期两侧的观察窗口

    Returns:
        {
          'pre_sentiment': float,
          'post_sentiment': float,
          'shift': float,
          'signal': str  # 'beat_expected' / 'miss_expected' / 'neutral'
        }
    """
    ed = pd.Timestamp(earnings_date)
    pre = sentiment_df[
        (sentiment_df.index >= ed - pd.Timedelta(days=window_days)) &
        (sentiment_df.index < ed)
    ]["sentiment_score"].mean()
    post = sentiment_df[
        (sentiment_df.index > ed) &
        (sentiment_df.index <= ed + pd.Timedelta(days=window_days))
    ]["sentiment_score"].mean()

    shift = post - pre
    signal = "neutral"
    if shift > 0.2:
        signal = "beat_expected"
    elif shift < -0.2:
        signal = "miss_expected"

    return {"pre_sentiment": pre, "post_sentiment": post, "shift": shift, "signal": signal}
```

---

### 5.2 Telegram：加密项目Alpha + 空投/IDO热度

**Alpha信号质量过滤**

加密Telegram频道的信号质量参差不齐。使用如下规则过滤：

```python
ALPHA_QUALITY_RULES = {
    # 直接过滤的低质量信号
    "spam_patterns": [
        r"100x guaranteed",
        r"private sale",
        r"limited spots",
        r"DM me",
        r"pump incoming",
    ],
    # 值得额外加权的高质量信号
    "quality_signals": [
        r"on-chain data",
        r"tokenomics analysis",
        r"team background",
        r"audit report",
        r"TVL growing",
    ],
}

def score_telegram_alpha(message: str) -> dict:
    """对Telegram加密频道消息中的alpha质量进行评分。

    Args:
        message: 原始频道消息

    Returns:
        {'quality_score': int[0-10], 'is_spam': bool, 'alpha_type': str}
    """
    import re
    text_lower = message.lower()

    # 垃圾信息检测
    for pattern in ALPHA_QUALITY_RULES["spam_patterns"]:
        if re.search(pattern, text_lower):
            return {"quality_score": 0, "is_spam": True, "alpha_type": "spam"}

    # 质量评分
    score = 5
    for pattern in ALPHA_QUALITY_RULES["quality_signals"]:
        if re.search(pattern, text_lower):
            score += 1

    alpha_type = "research" if score >= 7 else "signal" if score >= 5 else "noise"
    return {"quality_score": min(score, 10), "is_spam": False, "alpha_type": alpha_type}
```

**空投/IDO热度追踪**

- 监控 `#airdrop`、`#IDO` 和 `#whitelist` 等标签的关键词频率
- 话题频率超过基线3倍的热度峰值通常领先代币价格走势2-5天
- 重要提醒：高热度IDO通常面临参与者快速获利的首日重抛压

---

### 5.3 Discord：社区活跃度 → 项目健康度

**项目健康指数**

```python
def compute_project_health_index(
    discord_stats: dict,
    lookback_days: int = 30,
) -> dict:
    """从Discord统计数据构建项目社区健康指数。

    Args:
        discord_stats: {
            'daily_messages': list[int],
            'daily_active_users': list[int],
            'new_members': list[int],
            'dev_commits': list[int],
        }
        lookback_days: 用作基线的历史窗口

    Returns:
        {
            'health_score': float[0-100],
            'trend': 'growing'|'stable'|'declining',
            'flags': list[str]
        }
    """
    msgs = np.array(discord_stats["daily_messages"][-lookback_days:])
    users = np.array(discord_stats["daily_active_users"][-lookback_days:])
    members = np.array(discord_stats["new_members"][-lookback_days:])

    # 分项得分
    msg_trend = np.polyfit(range(len(msgs)), msgs, 1)[0]
    user_trend = np.polyfit(range(len(users)), users, 1)[0]

    msg_score = min(50 + msg_trend / max(msgs.mean(), 1) * 500, 100)
    user_score = min(50 + user_trend / max(users.mean(), 1) * 500, 100)
    retention = (users.mean() / max(members[-7:].sum(), 1)) * 20

    health_score = 0.4 * msg_score + 0.4 * user_score + 0.2 * min(retention, 100)

    # 警告标志
    flags = []
    if msgs[-7:].mean() < msgs[-30:].mean() * 0.5:
        flags.append("消息量崩溃：7日均值低于30日均值的50%")
    if users[-3:].mean() < users[-30:].mean() * 0.3:
        flags.append("活跃用户骤降：可能的项目放弃警告")

    trend = "growing" if msg_trend > 0 and user_trend > 0 else \
            "declining" if msg_trend < 0 and user_trend < 0 else "stable"

    return {"health_score": health_score, "trend": trend, "flags": flags}
```

**巨鲸讨论监控**

- 监控 `#whale-watch` 和 `#large-transactions` 等频道
- 关注关键词：`whale alert`、`large transfer`、`moved X BTC`
- 与 Whale Alert Telegram bot 数据交叉验证

---

### 5.4 Reddit：WSB Meme股热度 + 期权流异常

**Meme股动量检测**

```python
def detect_meme_stock_momentum(
    wsb_posts: list[dict],
    top_n: int = 10,
) -> pd.DataFrame:
    """在WSB上检测meme股动量并识别逼空候选标的。

    Args:
        wsb_posts: 通过PRAW收集的WSB帖子列表
        top_n: 返回的热门ticker数量

    Returns:
        包含 ticker / mention_count / avg_score / option_buzz 的 DataFrame

    Note:
        一天内 mention_count > 200 且情绪 > 0.5 是早期逼空预警条件之一。
        完整的逼空形态仍需要空头利率高于20%。
    """
    import re
    from collections import defaultdict

    ticker_stats = defaultdict(lambda: {"count": 0, "scores": [], "option_buzz": 0})

    # 常见美股ticker正则：2-5个大写字母
    ticker_pattern = re.compile(r"\b([A-Z]{2,5})\b")
    option_keywords = ["calls", "puts", "options", "IV", "yolo", "FDs"]

    for post in wsb_posts:
        text = f"{post['title']} {post['selftext']}"
        tickers_found = ticker_pattern.findall(text)

        # 过滤常见非ticker词
        stop_words = {"THE", "FOR", "AND", "BUT", "NOT", "ARE", "YOU", "ALL", "CAN"}
        tickers_found = [t for t in tickers_found if t not in stop_words]

        has_options = any(kw.lower() in text.lower() for kw in option_keywords)

        for ticker in set(tickers_found):
            ticker_stats[ticker]["count"] += 1
            ticker_stats[ticker]["scores"].append(post["score"])
            if has_options:
                ticker_stats[ticker]["option_buzz"] += 1

    rows = []
    for ticker, stats in ticker_stats.items():
        rows.append({
            "ticker": ticker,
            "mention_count": stats["count"],
            "avg_score": np.mean(stats["scores"]),
            "option_buzz": stats["option_buzz"],
        })

    df = pd.DataFrame(rows).sort_values("mention_count", ascending=False)
    return df.head(top_n)
```

**WSB逼空清单**

| 条件 | 数据源 | 阈值 |
|-----|---------|-----|
| WSB提及数 | Reddit PRAW | 每日 > 200 |
| WSB期权讨论热度 | Reddit PRAW | option_buzz > 30% |
| 空头利率（SI） | Finviz / IEX | > 20% |
| 借券紧张度 | 证券借贷数据 | CTB > 5% |
| 异常期权持仓量 | 期权链数据 | OI日环比变化 > 50% |

---

## 6. 数据管道集成

### 6.1 统一数据收集接口

```python
# 参考实现：agent/src/tools/social_media_tool.py

from dataclasses import dataclass
from enum import Enum

class Platform(str, Enum):
    TWITTER = "twitter"
    TELEGRAM = "telegram"
    DISCORD = "discord"
    REDDIT = "reddit"

@dataclass
class SocialMediaQuery:
    """社交媒体查询参数。"""
    platform: Platform
    query: str
    limit: int = 100
    start_time: str | None = None
    include_sentiment: bool = True

def collect_social_signals(query: SocialMediaQuery) -> dict:
    """社交媒体数据收集统一入口。

    Args:
        query: 查询参数，包括平台、关键词、时间窗口和限制

    Returns:
        标准化JSON数据，包含 platform / items / metadata

    Raises:
        ValueError: 不支持的平台或无效参数
        RuntimeError: API调用失败，附带重试指引
    """
    collectors = {
        Platform.TWITTER: _collect_twitter,
        Platform.TELEGRAM: _collect_telegram,
        Platform.DISCORD: _collect_discord,
        Platform.REDDIT: _collect_reddit,
    }
    collector = collectors.get(query.platform)
    if not collector:
        raise ValueError(f"不支持的平台：{query.platform}")

    raw_data = collector(query)

    if query.include_sentiment:
        raw_data = _enrich_with_sentiment(raw_data)

    return raw_data
```

### 6.2 环境变量

```bash
# 将以下内容添加到 .env
TWITTER_BEARER_TOKEN=xxx
TELEGRAM_API_ID=xxx
TELEGRAM_API_HASH=xxx
DISCORD_BOT_TOKEN=xxx
REDDIT_CLIENT_ID=xxx
REDDIT_CLIENT_SECRET=xxx

# 情绪模型选择：vader / finbert / llm
SENTIMENT_MODEL=finbert
```

### 6.3 因子存储模式

```sql
-- 社交情绪因子表（DuckDB / SQLite）
CREATE TABLE social_sentiment_factors (
    date        DATE NOT NULL,
    ticker      VARCHAR(20) NOT NULL,
    platform    VARCHAR(20) NOT NULL,
    sentiment   FLOAT,           -- [-1, 1]
    buzz_zscore FLOAT,           -- 热度Z分数
    fear_greed  FLOAT,           -- [0, 100]
    msg_count   INTEGER,
    author_type VARCHAR(20),     -- institutional / kol / retail
    PRIMARY KEY (date, ticker, platform)
);
```

---

## 7. 注意事项与局限性

1. **领先价值有限**：社交情绪对宽基指数的IC通常在0.03-0.06左右。最好作为辅助因子使用，而非主因子。
2. **操纵风险**：加密领域的Telegram和Discord信号频道包含大量付费信号群和拉盘团伙。来源质量评分是必须的。
3. **语言偏差**：VADER和FinBERT主要针对英文构建。中文社交平台如雪球或股吧需要单独的模型适配。
4. **API成本控制**：Twitter API v2基础层每月允许500,000条推文，从$100升级到$5000/月会显著改变经济性。明确预算采集量。
5. **延迟与质量权衡**：实时采集噪声更大，而日聚合给出更干净的信号。根据策略周期选择。
6. **因子衰减**：随着更多市场参与者利用相同信号，社交情绪因子有效性会衰减。定期重新测试IC。

---

*版本：v1.0 | 创建日期：2026-03-29 | 范围：量化研究/因子挖掘（不用于直接实盘交易信号）*
