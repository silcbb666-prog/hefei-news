#!/usr/bin/env python3
"""Fetch Hefei/Anhui local news + national news, rank by heat, write data.json.

Sources: Bing News RSS search feeds (no API key needed) plus a few direct
Chinese news RSS feeds. Heat score = recency decay + source weight + keyword
boost. Pure stdlib so GitHub Actions can run it without installs.
"""
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

CST = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}

BING = "https://www.bing.com/news/search?q={q}&format=rss&setlang=zh-CN&cc=CN"

LOCAL_QUERIES = ["合肥 新闻", "安徽 新闻", "合肥 天气 交通", "安徽 政策 民生"]
NATIONAL_QUERIES = ["中国 新闻 今日", "国务院 政策", "全国 要闻"]

DIRECT_FEEDS = [
    # (url, scope, source name)
    ("https://www.chinanews.com.cn/rss/scroll-news.xml", "national", "中国新闻网"),
    ("https://www.chinanews.com.cn/rss/china.xml", "national", "中国新闻网"),
    ("https://www.chinanews.com.cn/rss/finance.xml", "national", "中国新闻网"),
]

LOCAL_KEYWORDS = ["合肥", "安徽", "芜湖", "蚌埠", "淮南", "马鞍山", "淮北", "铜陵",
                  "安庆", "黄山", "滁州", "阜阳", "宿州", "六安", "亳州", "池州", "宣城"]

SOURCE_WEIGHT = {
    "新华社": 30, "新华网": 30, "人民日报": 28, "人民网": 26, "央视": 26,
    "中国新闻网": 22, "中新网": 22, "安徽日报": 24, "中安在线": 24,
    "合肥日报": 24, "合肥晚报": 20, "安徽商报": 18, "新安晚报": 18,
    "澎湃新闻": 16, "财联社": 14, "界面新闻": 12,
}

HOT_KEYWORDS = ["预警", "应急", "发布", "通知", "政策", "会议", "开通", "降雪",
                "暴雨", "高温", "地震", "事故", "救援", "高考", "中考", "考研",
                "医保", "社保", "房价", "地铁", "高铁", "机场", "消费", "补贴"]


def fetch(url, timeout=20, retries=2):
    last = None
    for _ in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
            if b"<rss" in body[:2000] or b"<?xml" in body[:200]:
                return body
            last = ValueError("not rss")
        except Exception as e:
            last = e
    raise last if last else ValueError("fetch failed")


def scrape_anhuinews():
    """安徽新闻网 homepage headline list (HTML scrape, no RSS available)."""
    items = []
    try:
        req = urllib.request.Request("https://www.anhuinews.com/", headers=UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            html = r.read().decode("utf-8", "ignore")
    except Exception as e:
        print(f"anhuinews scrape failed: {e}", file=sys.stderr)
        return items
    pat = re.compile(r'href="(https?://[^"]*anhuinews\.com/[^"]*t(\d{8})_\d+\.s?html[^"]*)"[^>]*>([^<]{8,60})<')
    junk = ["举报", "专区", "整治", "通道", "关于我们", "联系我们", "广告", "订阅"]
    today = datetime.now(CST)
    for url, ymd, title in pat.findall(html):
        title = re.sub(r"\s+", " ", title).strip()
        if len(title) < 10 or any(j in title for j in junk):
            continue
        try:
            d = datetime.strptime(ymd, "%Y%m%d").replace(tzinfo=CST)
        except ValueError:
            continue
        if (today - d).days > 2:
            continue
        scope = "local" if ("ah.anhuinews.com" in url or
                            any(k in title for k in LOCAL_KEYWORDS)) else "national"
        items.append({"title": title, "url": url, "desc": "",
                      "pub": d.strftime("%a, %d %b %Y %H:%M:%S +0800"),
                      "source": "安徽新闻网", "scope": scope})
    return items


def parse_rss(raw, scope, fallback_source):
    items = []
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return items
    for it in root.iter("item"):
        def txt(tag):
            el = it.find(tag)
            return (el.text or "").strip() if el is not None else ""
        title = re.sub(r"\s+", " ", txt("title"))
        link = txt("link")
        desc = re.sub(r"<[^>]+>", "", txt("description")).strip()
        pub = txt("pubDate")
        source = fallback_source
        src_el = it.find("source")
        if src_el is not None and src_el.text:
            source = src_el.text.strip()
        # Bing wraps the real URL in a redirect; keep as-is (works in browser)
        if not title or not link:
            continue
        items.append({
            "title": title, "url": link, "desc": desc[:160],
            "pub": pub, "source": source, "scope": scope,
        })
    return items


def parse_time(pub):
    for fmt in ("%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            dt = datetime.strptime(pub.strip(), fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(CST)
        except (ValueError, AttributeError):
            continue
    return None


def heat(item, now):
    score = 10.0
    dt = parse_time(item["pub"])
    if dt:
        age_h = max(0.0, (now - dt).total_seconds() / 3600)
        score += max(0.0, 60.0 - age_h * 2.5)  # freshest ~70, fades over ~24h
        item["time"] = dt.strftime("%m-%d %H:%M")
        item["ts"] = int(dt.timestamp())
    else:
        item["time"] = ""
        item["ts"] = 0
    for name, w in SOURCE_WEIGHT.items():
        if name in item["source"]:
            score += w
            break
    for kw in HOT_KEYWORDS:
        if kw in item["title"]:
            score += 4
    return round(min(score, 100.0), 1)


def dedupe(items):
    seen, out = set(), []
    for it in items:
        key = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]", "", it["title"])[:24]
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def collect():
    now = datetime.now(CST)
    local, national = [], []
    for q in LOCAL_QUERIES:
        try:
            raw = fetch(BING.format(q=urllib.parse.quote(q)))
            local += parse_rss(raw, "local", "综合")
        except Exception as e:
            print(f"local query {q} failed: {e}", file=sys.stderr)
    for q in NATIONAL_QUERIES:
        try:
            raw = fetch(BING.format(q=urllib.parse.quote(q)))
            national += parse_rss(raw, "national", "综合")
        except Exception as e:
            print(f"national query {q} failed: {e}", file=sys.stderr)
    for it in scrape_anhuinews():
        (local if it["scope"] == "local" else national).append(it)
    for url, scope, name in DIRECT_FEEDS:
        try:
            raw = fetch(url)
            got = parse_rss(raw, scope, name)
            for g in got:
                if any(k in g["title"] or k in g["desc"] for k in LOCAL_KEYWORDS):
                    g["scope"] = "local"
                    local.append(g)
                else:
                    national.append(g)
        except Exception as e:
            print(f"feed {url} failed: {e}", file=sys.stderr)

    def finish(items):
        items = dedupe(items)
        for it in items:
            it["heat"] = heat(it, now)
        items.sort(key=lambda x: x["ts"], reverse=True)
        return items[:30]

    local = finish(local)
    national = finish(national)

    def summary(items, label):
        top = sorted(items, key=lambda x: x["heat"], reverse=True)[:3]
        if not top:
            return f"{label}暂时没有抓到新闻，稍后再看。"
        heads = "；".join(t["title"][:28] for t in top)
        return f"今日{label}热点：{heads}。"

    return {
        "updated_at": now.strftime("%Y-%m-%d %H:%M"),
        "local": local,
        "national": national,
        "summary_local": summary(local, "本地"),
        "summary_national": summary(national, "全国"),
    }


if __name__ == "__main__":
    data = collect()
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"local={len(data['local'])} national={len(data['national'])}")
