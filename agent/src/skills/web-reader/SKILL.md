---
name: web-reader
description: 读取网页、文章和文档链接，将 URL 转换为 Markdown 文本。直接使用 `read_url` 工具，无需 bash。将完整 URL 发送给第三方 Jina Reader（r.jina.ai）。
category: tool
---
# 网页阅读

## 用途

将任意 URL 转换为干净的 Markdown 文本，去除广告、导航、样式等干扰内容。适用于：
- 阅读 API 文档（`tushare`、`OKX`、`yfinance` 等）
- 阅读技术文章和博客
- 获取研究报告和公告
- 阅读 GitHub README / Wiki 页面

## 用法

**直接调用 `read_url` 工具（不要使用 bash + requests，直接调用工具）：**

```
read_url(url="https://tushare.pro/document/2?doc_id=27")
```

返回 JSON：
```json
{
  "status": "ok",
  "title": "页面标题",
  "url": "原始 URL",
  "content": "Markdown 格式的页面内容",
  "length": 12345
}
```

## 注意事项

- 超过 8000 字符的内容将被截断，末尾注明总长度
- 动态渲染的 SPA 页面可能只返回骨架 HTML
- 正常支持中文内容

## 隐私与时效性

- **第三方依赖**：`read_url` 将完整目标 URL（包括查询字符串）转发给外部 Jina Reader 服务（`r.jina.ai`）。**不要**传递包含凭据、令牌或私有/内部地址的 URL — 它们会离开本机。
- **缓存/时效性**：结果可能是缓存快照，而非实时数据。当数据过期时，JSON 中会包含 `"cached": true`；传入 `no_cache=true` 可强制获取最新数据（较慢 — 仅在需要最新数据时使用）。
- **Bash 回退注意事项**：如果网站阻止了阅读器（如 HTTP 451），可以手动使用 `bash + requests` 获取，但这**绕过了本工具的 URL 安全防护和 Jina 层** — 请谨慎使用，且绝不要用于内部/需认证的 URL。

## 常见用法

### 阅读 API 文档
```
read_url(url="https://tushare.pro/document/2?doc_id=27")
```

### 阅读技术文章
```
read_url(url="https://blog.example.com/quantitative-trading-guide")
```

### 获取 GitHub 项目信息
```
read_url(url="https://github.com/PaddlePaddle/PaddleOCR")
```
