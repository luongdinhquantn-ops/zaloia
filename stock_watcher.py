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

BLUECHIP_POOL = (
    "VEA", "SCS", "HPG",
    "FPT", "VCB", "MBB", "ACB", "TCB",
    "MWG", "PNJ", "REE", "DGC", "GAS", "VNM", "SSI",
)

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


@dataclass
class TechnicalProfile:
    symbol: str
    price: float | None
    change_pct: float | None
    ma20: float | None
    ma50: float | None
    rsi14: float | None
    support_20d: float | None
    resistance_20d: float | None
    pct_from_high60: float | None
    vol_ratio: float | None
    trade_date: str
    source: str


def _fetch_bars_vndirect(symbol: str, is_index: bool = False, days: int = 65) -> tuple[list[dict], str] | None:
    endpoint = "vnmarket_prices" if is_index else "stock_prices"
    q = urllib.parse.quote(f"code:{symbol}")
    url = f"https://api-finfo.vndirect.com.vn/v4/{endpoint}?sort=date&size={days}&q={q}"
    try:
        data = _get_json(url, timeout=12.0)
        rows = data.get("data") if isinstance(data, dict) else None
        if not rows:
            return None
        bars: list[dict] = []
        for r in reversed(rows):  # cũ -> mới
            c = r.get("close") or r.get("adClose")
            if c is None:
                continue
            bars.append(
                {
                    "date": str(r.get("date") or ""),
                    "close": float(c),
                    "high": float(r.get("high") or c),
                    "low": float(r.get("low") or c),
                    "volume": float(r.get("nmVolume") or r.get("ptVolume") or 0),
                    "pct": float(r["pctChange"]) if r.get("pctChange") is not None else None,
                }
            )
        return (bars, "VNDirect") if bars else None
    except Exception as exc:
        logger.debug("VNDirect history lỗi với %s: %s", symbol, exc)
        return None


def _fetch_bars_yahoo(symbol: str, is_index: bool = False) -> tuple[list[dict], str] | None:
    yahoo_sym = "^VNINDEX" if is_index else f"{symbol}.VN"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yahoo_sym)}?range=3mo&interval=1d"
    try:
        data = _get_json(url, timeout=12.0)
        result = (data.get("chart") or {}).get("result") or []
        if not result:
            return None
        ts_list = result[0].get("timestamp") or []
        quote = ((result[0].get("indicators") or {}).get("quote") or [{}])[0]
        closes = quote.get("close") or []
        highs = quote.get("high") or []
        lows = quote.get("low") or []
        vols = quote.get("volume") or []
        bars: list[dict] = []
        tz_vn = timezone(timedelta(hours=7))
        for i, ts in enumerate(ts_list):
            c = closes[i] if i < len(closes) else None
            if c is None:
                continue
            h = highs[i] if i < len(highs) and highs[i] is not None else c
            l = lows[i] if i < len(lows) and lows[i] is not None else c
            v = vols[i] if i < len(vols) and vols[i] is not None else 0
            dt_str = datetime.fromtimestamp(ts, tz=tz_vn).strftime("%Y-%m-%d")
            bars.append({"date": dt_str, "close": float(c), "high": float(h), "low": float(l), "volume": float(v), "pct": None})
        return (bars, "YahooFinance") if bars else None
    except Exception as exc:
        logger.debug("Yahoo history lỗi với %s: %s", symbol, exc)
        return None


def _compute_rsi14(closes: list[float]) -> float | None:
    if len(closes) < 15:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[:14]) / 14.0
    avg_loss = sum(losses[:14]) / 14.0
    for i in range(14, len(gains)):
        avg_gain = (avg_gain * 13 + gains[i]) / 14.0
        avg_loss = (avg_loss * 13 + losses[i]) / 14.0
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 1)


def fetch_technical_profile(symbol: str, is_index: bool = False) -> TechnicalProfile:
    """Tính các chỉ báo đồ thị (MA20, MA50, RSI14, hỗ trợ/kháng cự, dòng tiền)."""
    res = _fetch_bars_vndirect(symbol, is_index=is_index) or _fetch_bars_yahoo(symbol, is_index=is_index)
    if not res:
        return TechnicalProfile(symbol, None, None, None, None, None, None, None, None, None, "", "unavailable")

    bars, source = res
    closes = [b["close"] for b in bars]
    last = bars[-1]
    price = last["close"]
    pct = last["pct"]
    if pct is None and len(closes) >= 2 and closes[-2] > 0:
        pct = round((price - closes[-2]) / closes[-2] * 100.0, 2)

    ma20 = round(sum(closes[-20:]) / 20.0, 2) if len(closes) >= 20 else None
    ma50 = round(sum(closes[-50:]) / 50.0, 2) if len(closes) >= 50 else None
    rsi14 = _compute_rsi14(closes)

    recent_20 = bars[-20:]
    support_20d = round(min(b["low"] for b in recent_20), 2) if recent_20 else None
    resistance_20d = round(max(b["high"] for b in recent_20), 2) if recent_20 else None
    high_60 = max(b["high"] for b in bars[-60:]) if bars else None
    pct_from_high60 = round((price - high_60) / high_60 * 100.0, 2) if high_60 else None

    vols_20 = [b["volume"] for b in recent_20[:-1] if b["volume"] > 0]
    avg_vol = (sum(vols_20) / len(vols_20)) if vols_20 else 0.0
    vol_ratio = round(last["volume"] / avg_vol, 2) if avg_vol > 0 and last["volume"] > 0 else None

    return TechnicalProfile(
        symbol=symbol,
        price=price,
        change_pct=pct,
        ma20=ma20,
        ma50=ma50,
        rsi14=rsi14,
        support_20d=support_20d,
        resistance_20d=resistance_20d,
        pct_from_high60=pct_from_high60,
        vol_ratio=vol_ratio,
        trade_date=last["date"],
        source=source,
    )


def collect_market_expert_report(lookback_hours: int = 36) -> dict:
    """Thu thập dữ liệu đồ thị + tin tức cho báo cáo chuyên gia 10:30 sáng."""
    from concurrent.futures import ThreadPoolExecutor

    symbols = list(dict.fromkeys([*get_watchlist(), *BLUECHIP_POOL]))
    profiles: dict[str, TechnicalProfile] = {}

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {"VNINDEX": pool.submit(fetch_technical_profile, "VNINDEX", True)}
        for sym in symbols:
            futs[sym] = pool.submit(fetch_technical_profile, sym, False)
        for sym, fut in futs.items():
            try:
                profiles[sym] = fut.result()
            except Exception:
                profiles[sym] = TechnicalProfile(sym, None, None, None, None, None, None, None, None, None, "", "unavailable")

    news = fetch_stock_news(get_watchlist(), lookback_hours=lookback_hours)
    return {
        "vnindex": profiles["VNINDEX"],
        "profiles": [profiles[s] for s in symbols],
        "news": news,
    }


def format_expert_report_for_prompt(report: dict) -> str:
    """Định dạng toàn bộ dữ liệu kỹ thuật & tin tức chứng khoán cho Chuyên gia AI."""
    lines: list[str] = ["=== DỮ LIỆU ĐỒ THỊ KỸ THUẬT (65 PHIÊN) ==="]

    def _fmt_profile(p: TechnicalProfile) -> str:
        if p.price is None:
            return f"- {p.symbol}: (chưa lấy được dữ liệu đồ thị lúc này)"
        parts = [f"Giá={p.price:,.2f}"]
        if p.change_pct is not None:
            parts.append(f"Biến động={p.change_pct:+.2f}%")
        if p.ma20 is not None:
            parts.append(f"MA20={p.ma20:,.2f}")
        if p.ma50 is not None:
            parts.append(f"MA50={p.ma50:,.2f}")
        if p.rsi14 is not None:
            parts.append(f"RSI14={p.rsi14}")
        if p.support_20d is not None and p.resistance_20d is not None:
            parts.append(f"Hỗ trợ 20p={p.support_20d:,.2f} | Kháng cự 20p={p.resistance_20d:,.2f}")
        if p.pct_from_high60 is not None:
            parts.append(f"Cách đỉnh 60p={p.pct_from_high60:+.1f}%")
        if p.vol_ratio is not None:
            parts.append(f"KL/TB20={p.vol_ratio:.2f}x")
        return f"- {p.symbol} [{p.trade_date} | {p.source}]: " + " | ".join(parts)

    lines.append(_fmt_profile(report["vnindex"]))
    lines.append("\n--- RỔ CỔ PHIẾU NỀN TẢNG VỮNG CHẮC & DANH MỤC THEO DÕI ---")
    for prof in report["profiles"]:
        lines.append(_fmt_profile(prof))

    news_map: dict[str, list[NewsArticle]] = report.get("news") or {}
    for key, arts in news_map.items():
        label = "TIN THỊ TRƯỜNG CHỨNG KHOÁN" if key == "MARKET" else f"TIN MÃ {key}"
        lines.append(f"\n--- {label} ---")
        if not arts:
            lines.append("  (Không có tin mới)")
        else:
            for art in arts:
                lines.append(f"  * {art.title} [{art.outlet}] {art.link}")
    return "\n".join(lines)
