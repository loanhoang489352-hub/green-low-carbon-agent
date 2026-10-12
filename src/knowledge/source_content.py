"""Source-grounded extraction shared by knowledge and policy synchronization."""
from __future__ import annotations

from datetime import datetime
import json
import re
from urllib.parse import urljoin, urlparse


def normalize_publication_date(value: str | None) -> str | None:
    """Accept a complete source date; never invent a date from fetch time."""
    match = re.search(r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})", str(value or ""))
    if not match:
        return None
    try:
        date = datetime(*map(int, match.groups())).date()
        if date > datetime.now().date() or date.year < 1950:
            return None
        return date.isoformat()
    except ValueError:
        return None


def extract_publication_date(html: str) -> str | None:
    """Use publication metadata or explicitly labelled publication text only."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    names = {"pubdate", "publishdate", "publicationdate", "articledate", "date",
             "dc.date.issued", "dcterms.issued", "datepublished", "article:published_time"}
    for meta in soup.find_all("meta"):
        name = str(meta.get("name") or meta.get("property") or meta.get("itemprop") or "").lower()
        if name in names:
            value = normalize_publication_date(meta.get("content"))
            if value:
                return value
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or script.get_text())
            objects = data if isinstance(data, list) else [data]
            for obj in objects:
                if not isinstance(obj, dict):
                    continue
                for item in [obj] + list(obj.get("@graph", [])):
                    if isinstance(item, dict):
                        value = normalize_publication_date(item.get("datePublished"))
                        if value:
                            return value
        except (ValueError, TypeError):
            continue
    time_node = soup.find("time", attrs={"itemprop": "datePublished"})
    if time_node:
        return normalize_publication_date(time_node.get("datetime") or time_node.get_text())
    text = soup.get_text(" ", strip=True)
    match = re.search(r"(?:发布时间|发布日期|发布时间为|发表时间|时间)\s*[:：]\s*(\d{4}[-/年.]\d{1,2}[-/月.]\d{1,2})", text[:4000])
    return normalize_publication_date(match.group(1)) if match else None


def extract_article_title(html: str, fallback: str = "") -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    meta = soup.find("meta", attrs={"name": re.compile(r"^(ArticleTitle|dc.title)$", re.I)})
    if meta and meta.get("content"):
        return str(meta["content"]).strip()[:200]
    for selector in ("h1", ".article-title", ".title"):
        node = soup.select_one(selector)
        if node and 6 <= len(node.get_text(strip=True)) <= 200:
            return node.get_text(strip=True)
    if soup.title:
        return soup.title.get_text(strip=True)[:200]
    return fallback


def discover_articles(html: str, source: dict) -> list[dict]:
    """Bounded discovery on a configured list page; navigation is never an article."""
    from bs4 import BeautifulSoup

    base = source["url"]
    host = urlparse(base).hostname
    keywords = source.get("keywords") or ["低碳", "绿色", "节能", "降碳", "碳", "气候", "新能源", "可再生能源", "节水", "循环", "环保", "生态", "电力"]
    soup = BeautifulSoup(html, "html.parser")
    selected = {}
    for link in soup.select(source.get("article_selector", "a[href]")):
        title = link.get("title") or link.get_text("", strip=True)
        href = str(link.get("href") or "").strip()
        url = urljoin(base, href).split("#", 1)[0]
        parts = urlparse(url)
        if parts.scheme not in {"https", "http"} or parts.hostname != host:
            continue
        if not re.search(r"\.(s?html?)$", parts.path, re.I) or re.search(r"/(?:index|default|list)[^/]*\.", parts.path, re.I):
            continue
        if len(title) < 8 or not any(term in title for term in keywords):
            continue
        if any(term in title for term in source.get("exclude_keywords", ["邀您", "广告", "招商"])):
            continue
        parent = link.find_parent("li") or link.parent
        date = normalize_publication_date(parent.get_text(" ", strip=True) if parent else "")
        # URL dates only prioritize discovery; they never become publication facts.
        path_date = re.search(r"/(20\d{2})(\d{2})(\d{2})/|/t(20\d{2})(\d{2})(\d{2})_", parts.path)
        hint = "-".join(g for g in path_date.groups() if g) if path_date else ""
        selected.setdefault(url, {"url": url, "title": title[:200], "publish_date": date, "_sort_date": date or hint})
    articles = sorted(selected.values(), key=lambda a: a["_sort_date"], reverse=True)
    return articles[:max(1, min(int(source.get("max_articles", 4)), 20))]


def extractive_digest(content: str) -> tuple[str, list[str]]:
    """Return traceable excerpts, without model-generated regulatory claims."""
    paragraphs = [re.sub(r"\s+", " ", p).strip() for p in content.splitlines()]
    paragraphs = [p for p in paragraphs if len(p) >= 35 and not p.startswith(("版权所有", "网站标识", "ICP备案"))]
    points = [p[:220] for p in paragraphs[:3]]
    return (" ".join(points)[:500] if points else content[:300]), points
