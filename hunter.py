"""Module 'Tay săn tin' (Cyber News Hunter): quét RSS/Atom, lọc 24h, gom cụm đa nguồn (100% Python stdlib)."""

from __future__ import annotations

import html as html_lib
import logging
import re
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Iterable

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

STOPWORDS = {
    "và", "của", "là", "có", "trong", "cho", "với", "các", "những", "được",
    "tại", "về", "đến", "từ", "sau", "khi", "đã", "sẽ", "đang", "này",
    "người", "một", "nhiều", "không", "trên", "như", "theo", "ra", "vào",
    "vì", "nên", "mà", "cũng", "lại", "nhất", "mới", "hơn", "ngày", "năm",
    "the", "a", "an", "and", "or", "in", "on", "at", "to", "for", "of",
    "with", "by", "from", "as", "is", "are", "was", "were", "be", "after",
    "over", "new", "says", "say", "how", "why", "what", "who", "amid",
}


@dataclass
class NewsArticle:
    title: str
    link: str
    summary: str
    outlet: str
    region: str
    category: str
    weight: float
    published_at: datetime
    body_excerpt: str = ""
    tokens: set[str] = field(default_factory=set)


@dataclass
class StoryCluster:
    lead: NewsArticle
    related_outlets: list[str]
    related_links: list[str]
    hotness_score: float


class _ParagraphExtractor(HTMLParser):
    """Trích xuất các đoạn văn bản từ thẻ <p> của trang báo."""

    def __init__(self) -> None:
        super().__init__()
        self._in_p = False
        self._skip = False
        self._buf: list[str] = []
        self.paragraphs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._skip = True
        elif t == "p" and not self._skip:
            self._in_p = True
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._skip = False
        elif t == "p" and self._in_p:
            self._in_p = False
            text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            if len(text) >= 50:
                self.paragraphs.append(text)

    def handle_data(self, data: str) -> None:
        if self._in_p and not self._skip:
            self._buf.append(data)


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    no_tags = re.sub(r"<[^>]+>", " ", raw)
    unescaped = html_lib.unescape(no_tags)
    return re.sub(r"\s+", " ", unescaped).strip()


def _normalize_tokens(text: str) -> set[str]:
    cleaned = re.sub(r"[^\w\s]", " ", text.lower(), flags=re.UNICODE)
    return {w for w in cleaned.split() if len(w) > 2 and w not in STOPWORDS}


def _parse_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = raw.strip()
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    try:
        iso = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _extract_google_news_outlet(title: str, default_outlet: str) -> tuple[str, str]:
    if " - " in title and ("Google" in default_outlet or "Global" in default_outlet or "Tổng hợp" in default_outlet):
        parts = title.rsplit(" - ", 1)
        if len(parts[1]) <= 45:
            return parts[0].strip(), parts[1].strip()
    return title, default_outlet


def _http_get_text(url: str, timeout: float = 15.0) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw_bytes = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        try:
            return raw_bytes.decode(charset, errors="replace")
        except LookupError:
            return raw_bytes.decode("utf-8", errors="replace")


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(elem: ET.Element, names: tuple[str, ...]) -> str:
    for child in elem:
        if _local_name(child.tag) in names and child.text:
            return child.text.strip()
    return ""


def _parse_feed_xml(xml_text: str) -> list[dict]:
    """Phân tích cả RSS 2.0 và Atom feed."""
    root = ET.fromstring(xml_text.lstrip("\ufeff \t\r\n"))
    items: list[dict] = []

    if _local_name(root.tag) == "feed":  # Atom
        for entry in root:
            if _local_name(entry.tag) != "entry":
                continue
            link = ""
            for child in entry:
                if _local_name(child.tag) == "link":
                    href = child.attrib.get("href", "")
                    rel = child.attrib.get("rel", "alternate")
                    if href and rel == "alternate":
                        link = href
                        break
                    if href and not link:
                        link = href
            items.append(
                {
                    "title": _child_text(entry, ("title",)),
                    "link": link,
                    "summary": _child_text(entry, ("summary", "content")),
                    "published": _child_text(entry, ("published", "updated")),
                }
            )
    else:  # RSS 2.0 / RDF / Google Trends RSS
        for elem in root.iter():
            if _local_name(elem.tag) == "item":
                title = _child_text(elem, ("title",))
                link = _child_text(elem, ("link", "guid"))
                summary = _child_text(elem, ("description", "summary", "encoded"))

                # Hỗ trợ Google Trends RSS (<ht:approx_traffic>, <ht:news_item>)
                traffic = _child_text(elem, ("approx_traffic",))
                trend_notes: list[str] = []
                if traffic:
                    trend_notes.append(f"Lượng tìm kiếm bùng nổ: {traffic}")
                for child in elem:
                    if _local_name(child.tag) == "news_item":
                        n_title = _child_text(child, ("news_item_title",))
                        n_src = _child_text(child, ("news_item_source",))
                        n_url = _child_text(child, ("news_item_url",))
                        if n_title:
                            trend_notes.append(f"{n_title} ({n_src})" if n_src else n_title)
                        if n_url and (not link or "trends.google.com" in link):
                            link = n_url
                if trend_notes:
                    summary = " | ".join(trend_notes) + (f" — {summary}" if summary else "")

                items.append(
                    {
                        "title": title,
                        "link": link,
                        "summary": summary,
                        "published": _child_text(elem, ("pubdate", "date", "published", "updated")),
                    }
                )
    return items[:30]


def _fetch_single_feed(source: dict, region: str, cutoff_utc: datetime) -> list[NewsArticle]:
    url = source["url"]
    try:
        xml_text = _http_get_text(url, timeout=15.0)
        entries = _parse_feed_xml(xml_text)
    except Exception as exc:
        logger.warning("Không lấy được RSS %s (%s): %s", source["name"], url, exc)
        return []

    articles: list[NewsArticle] = []
    for entry in entries:
        published = _parse_datetime(entry["published"]) or datetime.now(timezone.utc)
        if published < cutoff_utc:
            continue

        raw_title = _strip_html(entry["title"])
        if not raw_title:
            continue

        title, outlet = _extract_google_news_outlet(raw_title, source["outlet"])
        summary = _strip_html(entry["summary"])
        if len(summary) > 500:
            summary = summary[:497] + "..."

        articles.append(
            NewsArticle(
                title=title,
                link=entry["link"].strip(),
                summary=summary,
                outlet=outlet,
                region=region,
                category=source["category"],
                weight=float(source.get("weight", 1.0)),
                published_at=published,
                tokens=_normalize_tokens(title),
            )
        )
    return articles


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return (inter / len(a | b)) if inter else 0.0


def cluster_and_rank(articles: Iterable[NewsArticle]) -> list[StoryCluster]:
    """Gom các bài cùng sự kiện từ nhiều tờ báo để tìm tin NÓNG nhất."""
    now = datetime.now(timezone.utc)
    sorted_articles = sorted(articles, key=lambda x: (x.weight, x.published_at), reverse=True)

    clusters: list[dict] = []
    for art in sorted_articles:
        matched = None
        for cl in clusters:
            if cl["lead"].region != art.region:
                continue
            if _jaccard(cl["lead"].tokens, art.tokens) >= 0.34:
                matched = cl
                break

        if matched is None:
            clusters.append(
                {
                    "lead": art,
                    "outlets": [art.outlet],
                    "links": [art.link] if art.link else [],
                    "max_weight": art.weight,
                    "newest": art.published_at,
                }
            )
        else:
            if art.outlet not in matched["outlets"]:
                matched["outlets"].append(art.outlet)
            if art.link and art.link not in matched["links"]:
                matched["links"].append(art.link)
            matched["max_weight"] = max(matched["max_weight"], art.weight)
            matched["newest"] = max(matched["newest"], art.published_at)

    ranked: list[StoryCluster] = []
    for cl in clusters:
        age_hours = max(0.0, (now - cl["newest"]).total_seconds() / 3600.0)
        recency_factor = max(0.35, 1.0 - (age_hours / 36.0))
        corroboration_bonus = 1.0 + 0.55 * (len(cl["outlets"]) - 1)
        score = round(cl["max_weight"] * corroboration_bonus * recency_factor, 3)

        ranked.append(
            StoryCluster(
                lead=cl["lead"],
                related_outlets=cl["outlets"],
                related_links=cl["links"][:3],
                hotness_score=score,
            )
        )

    ranked.sort(key=lambda c: c.hotness_score, reverse=True)
    return ranked


def _enrich_article_excerpt(cluster: StoryCluster) -> None:
    """Đọc lướt nội dung bài gốc để AI có số liệu & bối cảnh thật."""
    url = cluster.lead.link
    if not url or "news.google.com" in url:
        return
    try:
        page_html = _http_get_text(url, timeout=10.0)
        parser = _ParagraphExtractor()
        parser.feed(page_html)
        if parser.paragraphs:
            cluster.lead.body_excerpt = " ".join(parser.paragraphs[:6])[:1100]
    except Exception:
        return


def hunt_daily_news(
    sources: dict[str, list[dict]],
    lookback_hours: int = 24,
    max_per_region: int = 30,
) -> dict[str, list[StoryCluster]]:
    """Chạy chiến dịch săn tin đồng thời trên toàn bộ nguồn Việt Nam và Thế giới."""
    cutoff_utc = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)

    all_articles: list[NewsArticle] = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = []
        for region in ("vietnam", "world"):
            for src in sources.get(region, []):
                futures.append(pool.submit(_fetch_single_feed, src, region, cutoff_utc))
        for fut in as_completed(futures):
            all_articles.extend(fut.result())

    vn_clusters = cluster_and_rank([a for a in all_articles if a.region == "vietnam"])[:max_per_region]
    world_clusters = cluster_and_rank([a for a in all_articles if a.region == "world"])[:max_per_region]

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_enrich_article_excerpt, vn_clusters[:12] + world_clusters[:12]))

    return {"vietnam": vn_clusters, "world": world_clusters}
