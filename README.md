# 合肥与全国新闻

一个可以分享的动态新闻页：合肥·安徽本地新闻 + 全国要闻，每块都有实时讯息和每日热度榜。

- 页面：GitHub Pages 托管，`index.html` 读取 `data.json` 渲染
- 数据：`fetch_news.py` 每2小时由 GitHub Actions 自动运行（`.github/workflows/update-news.yml`），抓取中国新闻网、安徽新闻网等公开来源，计算热度分后写回 `data.json`
- 热度分：时效衰减 + 来源权重 + 热点关键词，仅供参考

本地手动刷新：`python3 fetch_news.py`
