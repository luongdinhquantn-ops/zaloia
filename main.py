"""Điểm khởi chạy CLI cho Daily News Hunter (100% Python stdlib)."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import datetime

from bot_interactive import run_polling_loop, run_webhook_server
from config import load_settings, load_sources
from hunter import hunt_daily_news
from journalist import (
    compose_evening_digest,
    compose_stock_expert_brief,
    get_tz,
    save_digest_archive,
)
from stock_watcher import (
    collect_market_expert_report,
    collect_watchlist_report,
    format_expert_report_for_prompt,
    format_watchlist_for_prompt,
)
from zalo_sender import fetch_zalo_bot_chat_ids, fetch_zalo_bot_info, send_digest_to_zalo

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("daily-news-hunter")


def run_pipeline(dry_run: bool = False) -> tuple[str, str, str]:
    """Thực thi trọn vẹn quy trình: Săn tin -> Biên tập -> Lưu trữ -> Gửi Zalo."""
    settings = load_settings()
    sources = load_sources(settings.sources_path)

    logger.info("Bắt đầu săn tin Việt Nam & Thế giới trong %dh qua...", settings.lookback_hours)
    clusters = hunt_daily_news(
        sources=sources,
        lookback_hours=settings.lookback_hours,
        max_per_region=max(10, settings.max_articles_to_ai // 2),
    )
    logger.info(
        "Đã gom được %d cụm tin Việt Nam và %d cụm tin Thế giới.",
        len(clusters["vietnam"]),
        len(clusters["world"]),
    )

    stock_report_text = ""
    try:
        stock_report = collect_watchlist_report()
        stock_report_text = format_watchlist_for_prompt(stock_report)
    except Exception as exc:
        logger.warning("Không lấy được dữ liệu cổ phiếu theo dõi: %s", exc)

    digest_text = compose_evening_digest(settings, clusters, stock_report_text=stock_report_text)
    md_path, html_path = save_digest_archive(digest_text, settings.digests_dir, settings.timezone)
    logger.info("Đã lưu bản tin tại:\n  - Markdown: %s\n  - Báo HTML: %s", md_path, html_path)

    if dry_run:
        print("\n" + "=" * 70)
        print("XEM TRƯỚC BẢN TIN CUỐI NGÀY (DRY-RUN — CHƯA GỬI ZALO)")
        print("=" * 70 + "\n")
        print(digest_text)
        return digest_text, str(md_path), str(html_path)

    sent_parts = send_digest_to_zalo(settings, digest_text)
    logger.info("Hoàn tất gửi bản tin qua Zalo (%d phần).", sent_parts)
    return digest_text, str(md_path), str(html_path)


def run_stock_brief(dry_run: bool = False) -> str:
    """Chạy bản tin phân tích thị trường chứng khoán & lọc mã đáng mua lúc 10:30."""
    settings = load_settings()
    sources = load_sources(settings.sources_path)
    logger.info("Bắt đầu quét đồ thị 65 phiên & tin tức chứng khoán...")

    expert_report = collect_market_expert_report(lookback_hours=36)
    expert_text = format_expert_report_for_prompt(expert_report)
    clusters = hunt_daily_news(sources=sources, lookback_hours=24, max_per_region=8)

    brief_text = compose_stock_expert_brief(settings, expert_text, news_clusters=clusters)
    if dry_run:
        print(brief_text)
        return brief_text

    sent_parts = send_digest_to_zalo(settings, brief_text)
    logger.info("Hoàn tất gửi bản tin chứng khoán 10:30 qua Zalo (%d phần).", sent_parts)
    return brief_text


def discover_chat_id() -> None:
    """In ra chat_id từ các tin nhắn gần nhất gửi tới Zalo Bot."""
    settings = load_settings()
    info = fetch_zalo_bot_info(settings.zalo_bot_token)
    if info:
        print(f"Ket noi thanh cong voi Bot: {info.get('name')} (@{info.get('username')})")
        print("Hay tim dung ten Bot nay tren Zalo va nhan 'hi'...")
    chats = fetch_zalo_bot_chat_ids(settings.zalo_bot_token, poll_timeout=15)
    if not chats:
        print("Chưa thấy tin nhắn nào tới Bot. Hãy mở Zalo, nhắn 'hi' cho Bot rồi chạy lại lệnh này.")
        return
    print("Tìm thấy các cuộc trò chuyện sau với Bot:")
    for c in chats:
        print(f"  - chat_id: {c['chat_id']} ({c.get('chat_type', '')}) | Tên: {c['name']} | Tin nhắn: {c['text']!r}")


def start_scheduler() -> None:
    """Chạy lịch tự động gửi bản tin mỗi ngày vào giờ SEND_TIME."""
    settings = load_settings()
    tz = get_tz(settings.timezone)
    hour_str, minute_str = settings.send_time.split(":")
    target_h, target_m = int(hour_str), int(minute_str)

    logger.info(
        "Đã bật lịch tự động: Bản tin sẽ được săn và gửi Zalo mỗi ngày lúc %02d:%02d (%s). Nhấn Ctrl+C để dừng.",
        target_h,
        target_m,
        settings.timezone,
    )
    last_sent_date: str | None = None
    while True:
        now = datetime.now(tz)
        today_str = now.strftime("%Y-%m-%d")
        if now.hour == target_h and now.minute == target_m and last_sent_date != today_str:
            last_sent_date = today_str
            try:
                run_pipeline(dry_run=False)
            except Exception as exc:
                logger.exception("Lỗi khi chạy bản tin tự động: %s", exc)
        time.sleep(20)


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily News Hunter - Tổng hợp tin tức & gửi Zalo cuối ngày")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run-now", action="store_true", help="Săn tin, biên tập và gửi Zalo ngay lập tức")
    group.add_argument("--dry-run", action="store_true", help="Chạy thử, lưu file và in ra màn hình (không gửi Zalo)")
    group.add_argument("--get-zalo-chat-id", action="store_true", help="Tìm ZALO_CHAT_ID từ tin nhắn gần nhất tới Zalo Bot")
    group.add_argument("--schedule", action="store_true", help="Chạy nền gửi tự động vào cuối ngày mỗi ngày")
    group.add_argument("--stock-brief", action="store_true", help="Phân tích thị trường chứng khoán & lọc mã nền tảng tốt lúc 10:30")
    group.add_argument("--bot", action="store_true", help="Chạy Bot Zalo tương tác 2 chiều (polling liên tục)")
    group.add_argument("--webhook", action="store_true", help="Chạy Webhook Server cho Bot Zalo 2 chiều (Cloud 24/7)")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8080")), help="Cổng HTTP cho --webhook")

    args = parser.parse_args()

    if args.get_zalo_chat_id:
        discover_chat_id()
    elif args.dry_run:
        run_pipeline(dry_run=True)
    elif args.run_now:
        run_pipeline(dry_run=False)
    elif args.schedule:
        start_scheduler()
    elif args.stock_brief:
        run_stock_brief(dry_run=False)
    elif args.bot:
        run_polling_loop(load_settings())
    elif args.webhook:
        run_webhook_server(load_settings(), port=args.port)

    return 0


if __name__ == "__main__":
    sys.exit(main())
