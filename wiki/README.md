# Vibe-Trading Wiki

`https://vibetrading.wiki` 的静态源码。

## 本地预览

```bash
cd wiki
python3 -m http.server 8088
```

打开 `http://localhost:8088/home/` 查看首页及以下 Wiki 板块：

- `http://localhost:8088/docs/`
- `http://localhost:8088/tutorials/`
- `http://localhost:8088/alpha-library/`
- `http://localhost:8088/research-lab/`

直接的文档 URL（如 `/docs/latest/getting-started/vibe-trading-overview`）由 Cloudflare Pages 通过 `_redirects` 处理。简单的 Python 预览服务器不会应用这些重写规则，因此请在本地使用 `/docs/` 作为入口。

## Cloudflare Pages

- 项目根目录：`wiki`
- 构建命令：留空
- 输出目录：`.`
- 自定义域名：`vibetrading.wiki`

该站点为纯静态站点。无需服务器、数据库或构建步骤。
