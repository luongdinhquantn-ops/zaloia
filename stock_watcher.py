"""Module theo dõi cổ phiếu (VEA, SCS, HPG) & biến động VN-Index (100% Python stdlib)."""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from hunter import NewsArticle, _fetch_single_feed

logger = logging.getLogger(__name__)

DEFAULT_WATCHLIST = ("VEA", "SCS", "HPG")

STOCK_SEARCH_QUERIES: dict[str, str] = {
    "VEA": 'cổ phiếu VEA OR VEAM',
    "SCS": 'cổ phiếu SCS OR "Dịch vụ Hàng hóa Sài Gòn"',
    "HPG": 'cổ phiếu HPG OR "Hòa Phát"',
}


@dataclass
class StockQuote:
    symbol: str
    price: float | None
    change_pct: float | None
    volume: int | None
    trade_date: str
    source: str


def get_watchlist() -> list[str]:
    raw = os.getenv("STOCK_WATCHLIST", "").strip()
    if not raw:
        return list(DEFAULT_WATCHLIST)
    return [s.strip().upper() for s in raw.split(",") if s.strip()]


def _get_json(url: str, timeout: float = 12.0) -> dict | list:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_quote_vndirect(symbol: str, is_index: bool = False) -> StockQuote | None:
    endpoint = "vnmarket_prices" if is_index else "stock_prices"
    q = urllib.parse.quote(f"code:{symbol}")
    url = f"https://api-finfo.vndirect.com.vn/v4/{endpoint}?sort=date&size=1&q={q}"
    try:
        data = _get_json(url, timeout=10.0)
        rows = data.get("data") if isinstance(data, dict) else None
        if not rows:
            return None
        row = rows[0]
        price = row.get("close") or row.get("adClose")
        pct = row.get("pctChange")
        vol = row.get("nmVolume") or row.get("ptVolume")
        tdate = str(row.get("date") or "")
        if price is None:
            return None
        return StockQuote(
            symbol=symbol,
            price=float(price),
            change_pct=float(pct) if pct is not None else None,
            volume=int(vol) if vol is not None else None,
            trade_date=tdate,
            source="VNDirect",
        )
    except Exception as exc:
        logger.debug("VNDirect lỗi với %s: %s", symbol, exc)
        return None


def _fetch_quote_yahoo(symbol: str, is_index: bool = False) -> StockQuote | None:
    yahoo_sym = "^VNINDEX" if is_index else f"{symbol}.VN"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yahoo_sym)}?range=5d&interval=1d"
    try:
        data = _get_json(url, timeout=10.0)
        result = (data.get("chart") or {}).get("result") or []
        if not result:
            return None
        meta = result[0].get("meta") or {}
        price = meta.get("regularMarketPrice")
        prev = meta.get("chartPreviousClose") or meta.get("previousClose")
        if price is None:
            return None
        pct = ((float(price) - float(prev)) / float(prev) * 100.0) if prev else None
        vol = meta.get("regularMarketVolume")
        ts = meta.get("regularMarketTime")
        tdate = datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=7))).strftime("%Y-%m-%d") if ts else ""
        return StockQuote(
            symbol=symbol,
            price=float(price),
            change_pct=round(pct, 2) if pct is not None else None,
            volume=int(vol) if vol is not None else None,
            trade_date=tdate,
            source="YahooFinance",
        )
    except Exception as exc:
        logger.debug("YahooFinance lỗi với %s: %s", symbol, exc)
        return None


def fetch_stock_quote(symbol: str, is_index: bool = False) -> StockQuote:
    """Lấy giá & % biến động mới nhất từ các nguồn công khai (có fallback)."""
    for fn in (_fetch_quote_vndirect, _fetch_quote_yahoo):
        q = fn(symbol, is_index=is_index)
        if q is not None:
            return q
    return StockQuote(
        symbol=symbol,
        price=None,
        change_pct=None,
        volume=None,
        trade_date="",
        source="unavailable",
    )


def fetch_stock_news(watchlist: list[str], lookback_hours: int = 36) -> dict[str, list[NewsArticle]]:
    """Quét tin tức mới nhất cho từng mã cổ phiếu và thị trường chứng khoán chung."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    news_map: dict[str, list[NewsArticle]] = {}

    for sym in watchlist:
        q = STOCK_SEARCH_QUERIES.get(sym, f"cổ phiếu {sym}")
        rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=vi&gl=VN&ceid=VN:vi"
        src = {
            "name": f"Google News - {sym}",
            "outlet": f"Tin {sym}",
            "category": "Cổ phiếu theo dõi",
            "url": rss_url,
            "weight": 1.3,
        }
        arts = _fetch_single_feed(src, "vietnam", cutoff)
        news_map[sym] = arts[:4]

    mkt_url = f"https://news.google.com/rss/search?q={urllib.parse.quote('VN-Index OR \"thị trường chứng khoán\"')}&hl=vi&gl=VN&ceid=VN:vi"
    mkt_src = {
        "name": "Google News - Chứng khoán VN",
        "outlet": "Thị trường CK",
        "category": "Chứng khoán",
        "url": mkt_url,
        "weight": 1.25,
    }
    news_map["MARKET"] = _fetch_single_feed(mkt_src, "vietnam", cutoff)[:5]
    return news_map


def collect_watchlist_report(
    watchlist: list[str] | None = None,
    lookback_hours: int = 36,
) -> dict:
    """Thu thập trọn bộ giá + biến động + tin tức cho danh mục theo dõi và VN-Index."""
    symbols = watchlist or get_watchlist()
    vnindex = fetch_stock_quote("VNINDEX", is_index=True)
    quotes = [fetch_stock_quote(sym, is_index=False) for sym in symbols]
    news = fetch_stock_news(symbols, lookback_hours=lookback_hours)
    return {
        "vnindex": vnindex,
        "quotes": quotes,
        "news": news,
    }


def format_watchlist_for_prompt(report: dict) -> str:
    """Định dạng dữ liệu cổ phiếu & thị trường thành text cho AI biên tập."""
    lines: list[str] = ["=== DỮ LIỆU CHỨNG KHOÁN & DANH MỤC THEO DÕI (VEA, SCS, HPG) ==="]

    vni: StockQuote = report["vnindex"]
    if vni.price is not None:
        pct_str = f"{vni.change_pct:+.2f}%" if vni.change_pct is not None else "N/A"
        lines.append(f"- VN-Index: {vni.price:,.2f} điểm ({pct_str}) [Ngày {vni.trade_date} | {vni.source}]")
    else:
        lines.append("- VN-Index: (chưa lấy được số liệu giá trực tiếp lúc này)")

    for q in report["quotes"]:
        if q.price is not None:
            pct_str = f"{q.change_pct:+.2f}%" if q.change_pct is not None else "N/A"
            vol_str = f" | KL: {q.volume:,}" if q.volume is not None else ""
            lines.append(f"- Mã {q.symbol}: {q.price:,.2f} ({pct_str}{vol_str}) [Ngày {q.trade_date} | {q.source}]")
        else:
            lines.append(f"- Mã {q.symbol}: (chưa lấy được số liệu giá trực tiếp lúc này)")

    news_map: dict[str, list[NewsArticle]] = report.get("news") or {}
    for key, arts in news_map.items():
        label = "THỊ TRƯỜNG CHỨNG KHOÁN" if key == "MARKET" else f"TIN TỨC MÃ {key}"
        lines.append(f"\n--- {label} ---")
        if not arts:
            lines.append("  (Không có tin mới đáng chú ý trong 36h qua)")
            continue
        for art in arts:
            lines.append(f"  * {art.title} [{art.outlet}] {art.link}")

    return "\n".join(lines)
