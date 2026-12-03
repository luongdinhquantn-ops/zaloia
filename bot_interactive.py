"""Bot Zalo tương tác 2 chiều: săn tin theo yêu cầu & trò chuyện hỏi đáp (100% Python stdlib)."""

from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from config import Settings, load_sources
from hunter import StoryCluster, hunt_daily_news
from journalist import (
    call_gemini_chat,
    compose_custom_digest,
    compose_evening_digest,
    compose_stock_expert_brief,
    format_clusters_context,
    get_tz,
)
from stock_watcher import (
    collect_market_expert_report,
    collect_watchlist_report,
    format_expert_report_for_prompt,
    format_watchlist_for_prompt,
)
from zalo_sender import (
    delete_zalo_bot_webhook,
    fetch_zalo_bot_info,
    poll_zalo_bot_updates,
    send_digest_to_zalo,
    send_text_to_chat,
    set_zalo_bot_webhook,
)

logger = logging.getLogger(__name__)

CHAT_SYSTEM_PROMPT = """Bạn là Trợ lý Tin tức AI thông minh trên Zalo của người dùng (kết hợp kiến thức của một Tổng Biên Tập báo chí sắc sảo và trợ lý cá nhân thân thiện).

Quy tắc trả lời trên Zalo:
1. Trả lời bằng tiếng Việt tự nhiên, súc tích, đi thẳng vào trọng tâm, dễ đọc trên màn hình điện thoại.
2. KHÔNG dùng cú pháp Markdown phức tạp như `**...**`, `###`, hay bảng biểu `|---|` (vì Zalo hiển thị thô ký tự `**`). Dùng chữ IN HOA, gạch đầu dòng `•` hoặc `-`, và emoji vừa phải.
3. Nếu ngữ cảnh có kèm danh sách tin tức vừa săn trong ngày, hãy dựa chính xác vào các tin tức đó để phân tích, giải thích sâu hơn. Đặc biệt, luôn đứng ở góc nhìn của **một người dân Việt Nam bình thường** để phân tích chuyên sâu nhưng dễ hiểu xem sự kiện đó ảnh hưởng thực tại thế nào tới:
   • Kinh tế đời sống (giá cả sinh hoạt, xăng dầu, vàng, tỷ giá, lãi suất, việc làm, thu nhập).
   • Chính trị, chính sách & xã hội (quyền lợi công dân, quy định mới, chuỗi cung ứng, ổn định đời sống).
4. Nếu người dùng hỏi các vấn đề chung ngoài bản tin, hãy trả lời lịch sự, thông minh và hữu ích.
5. Nếu người dùng muốn cập nhật tin mới nhất, nhắc nhẹ họ có thể nhắn bất kỳ lúc nào (ví dụ: "Lấy tin tức thế giới và Việt Nam hôm nay", "Tin công nghệ hôm nay", "Tin kinh tế mới nhất")."""

NEWS_KEYWORDS = (
    "tin tức",
    "tin mới",
    "tin nóng",
    "bản tin",
    "điểm tin",
    "tổng hợp tin",
    "đọc báo",
    "săn tin",
    "tin hôm nay",
    "ngày hôm nay",
    "tin thế giới",
    "tin việt nam",
    "tin kinh tế",
    "tin công nghệ",
    "tin tài chính",
    "tin chứng khoán",
    "lấy tin",
    "xem tin",
    "gửi tin",
    "cập nhật tin",
    "trend",
    "xu hướng",
    "viral",
    "mạng xã hội",
    "bàn tán",
    "bình luận",
    "dư luận",
    "hot nhất",
    "tiktok",
    "facebook",
    "vea",
    "scs",
    "hpg",
    "cổ phiếu",
    "chứng khoán",
    "vn-index",
    "vnindex",
    "/news",
    "/tin",
    "/trend",
)

HELP_TEXT = (
    "🤖 TRỢ LÝ TIN TỨC ZALO — HƯỚNG DẪN NHANH\n\n"
    "Bạn có thể nhắn tự nhiên bất cứ lúc nào:\n"
    "• \"Lấy cho tôi tin tức thế giới và Việt Nam ngày hôm nay\"\n"
    "• \"Tin công nghệ & AI hôm nay có gì nổi bật?\"\n"
    "• \"Tình hình kinh tế, tài chính hôm nay thế nào?\"\n\n"
    "Sau khi nhận tin, bạn có thể hỏi tiếp ngay:\n"
    "• \"Phân tích kỹ hơn tin số 2\"\n"
    "• \"Tin này ảnh hưởng gì tới thị trường?\"\n"
    "• Hoặc trò chuyện, hỏi đáp mọi chủ đề với mình!"
)


def is_stock_expert_request(text: str) -> bool:
    """Nhận diện yêu cầu phân tích chuyên sâu thị trường chứng khoán & lọc mã đáng mua."""
    low = text.strip().lower()
    return any(
        kw in low
        for kw in (
            "đáng mua",
            "nên mua mã",
            "phân tích thị trường",
            "nhận định thị trường",
            "phân tích chứng khoán",
            "phân tích cổ phiếu",
            "lọc cổ phiếu",
            "/stock",
        )
    )


def is_news_request(text: str) -> bool:
    """Nhận diện tin nhắn yêu cầu lấy/tổng hợp tin tức mới."""
    low = text.strip().lower()
    if not low:
        return False
    if any(kw in low for kw in NEWS_KEYWORDS):
        return True
    has_news_word = ("tin" in low or "báo" in low) and any(
        t in low for t in ("hôm nay", "mới", "thế giới", "việt nam", "lấy", "gửi", "tổng hợp", "nóng")
    )
    return has_news_word


def extract_message_fields(item: dict) -> tuple[str, str, str, int | None, list[str]]:
    """Trích xuất (chat_id, text, unique_msg_id, update_id, image_urls) từ payload Zalo Bot."""
    payload = item.get("result") if isinstance(item.get("result"), dict) and "message" in item.get("result", {}) else item
    update_id = payload.get("update_id")
    msg = payload.get("message") if isinstance(payload.get("message"), dict) else payload
    chat = msg.get("chat") or payload.get("chat") or {}
    sender = msg.get("from") or payload.get("sender") or msg.get("sender") or {}
    chat_id = str(chat.get("id") or sender.get("id") or "").strip()
    text = str(msg.get("text") or msg.get("caption") or "").strip()
    msg_id = str(
        msg.get("message_id")
        or msg.get("msg_id")
        or update_id
        or f"{chat_id}:{payload.get('timestamp', msg.get('date', ''))}:{text[:30]}"
    )
    uid = int(update_id) if isinstance(update_id, int) else None

    image_urls: list[str] = []
    for att in msg.get("attachments") or []:
        if not isinstance(att, dict):
            continue
        att_type = str(att.get("type") or "").lower()
        att_payload = att.get("payload") if isinstance(att.get("payload"), dict) else att
        url = str(att_payload.get("url") or att.get("url") or "").strip()
        if url and (not att_type or att_type in ("image", "photo")):
            image_urls.append(url)

    for key in ("photo_url", "image_url", "url"):
        val = str(msg.get(key) or "").strip()
        if val and val not in image_urls:
            image_urls.append(val)

    return chat_id, text, msg_id, uid, image_urls


def _download_image_bytes(url: str, max_bytes: int = 8 * 1024 * 1024) -> tuple[str, bytes] | None:
    """Tải ảnh từ URL, trả về (mime_type, raw_bytes)."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "DailyNewsHunter/1.0"})
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            raw = resp.read(max_bytes + 1)
        if not raw or len(raw) > max_bytes:
            return None
        if not ctype.startswith("image/"):
            ctype = "image/jpeg"
        return ctype, raw
    except Exception as exc:
        logger.warning("Không tải được ảnh từ Zalo (%s): %s", url[:80], exc)
        return None


class BotSessionManager:
    """Quản lý phiên hội thoại, bộ nhớ tin tức và xử lý tin nhắn đến."""

    def __init__(self, settings: Settings, cache_ttl_seconds: int = 1200) -> None:
        self.settings = settings
        self.cache_ttl_seconds = cache_ttl_seconds
        self._lock = threading.Lock()
        self._histories: dict[str, deque[dict]] = {}
        self._cached_clusters: dict[str, list[StoryCluster]] | None = None
        self._cached_at: float = 0.0
        self._seen_msg_ids: deque[str] = deque(maxlen=500)
        self._allow_all = os.getenv("ZALO_ALLOW_ALL", "").strip().lower() in ("1", "true", "yes")
        self._latest_image: dict | None = None

    def get_latest_image(self, include_data: bool = False) -> dict | None:
        with self._lock:
            if not self._latest_image:
                return None
            if include_data:
                return dict(self._latest_image)
            return {k: v for k, v in self._latest_image.items() if k != "data"}

    def _save_latest_image(self, msg_id: str, mime_type: str, raw: bytes, caption: str) -> None:
        with self._lock:
            self._latest_image = {
                "id": msg_id,
                "mime_type": mime_type,
                "caption": caption,
                "timestamp": int(time.time()),
                "data": raw,
            }

    def is_authorized(self, chat_id: str) -> bool:
        if not chat_id:
            return False
        if self._allow_all or not self.settings.zalo_chat_id:
            return True
        allowed = {cid.strip() for cid in self.settings.zalo_chat_id.split(",") if cid.strip()}
        return chat_id in allowed

    def mark_seen_if_new(self, msg_id: str) -> bool:
        with self._lock:
            if msg_id in self._seen_msg_ids:
                return False
            self._seen_msg_ids.append(msg_id)
            return True

    def _get_or_hunt_clusters(self, force_refresh: bool = False) -> dict[str, list[StoryCluster]]:
        now = time.time()
        with self._lock:
            if (
                not force_refresh
                and self._cached_clusters is not None
                and (now - self._cached_at) < self.cache_ttl_seconds
            ):
                return self._cached_clusters

        sources = load_sources(self.settings.sources_path)
        clusters = hunt_daily_news(
            sources=sources,
            lookback_hours=self.settings.lookback_hours,
            max_per_region=max(10, self.settings.max_articles_to_ai // 2),
        )
        with self._lock:
            self._cached_clusters = clusters
            self._cached_at = time.time()
        return clusters

    def _append_history(self, chat_id: str, role: str, text: str) -> None:
        with self._lock:
            hist = self._histories.setdefault(chat_id, deque(maxlen=12))
            hist.append({"role": role, "parts": [{"text": text[:3500]}]})

    def _get_history_snapshot(self, chat_id: str) -> list[dict]:
        with self._lock:
            hist = self._histories.get(chat_id)
            return list(hist) if hist else []

    def handle_incoming_item(self, item: dict) -> None:
        """Xử lý một sự kiện tin nhắn (chữ hoặc hình ảnh) từ Zalo."""
        chat_id, text, msg_id, _, image_urls = extract_message_fields(item)
        if not chat_id or (not text and not image_urls):
            logger.info("Bỏ qua payload không có chat_id hoặc nội dung: keys=%s", list(item.keys()))
            return
        if not self.mark_seen_if_new(msg_id):
            return
        if not self.is_authorized(chat_id):
            logger.warning("Bỏ qua tin nhắn từ chat_id chưa được cấp quyền: %s", chat_id)
            return

        logger.info("Nhận tin nhắn từ Zalo [%s]: text=%r | images=%d", chat_id, text, len(image_urls))
        low = text.strip().lower()

        if low in ("/start", "/help", "help", "hướng dẫn") and not image_urls:
            send_text_to_chat(self.settings, chat_id, HELP_TEXT)
            return

        try:
            if image_urls:
                send_text_to_chat(
                    self.settings,
                    chat_id,
                    "🖼️ Đã nhận hình ảnh! Đang đọc nội dung và xử lý cho bạn, chờ vài giây nhé...",
                )
                reply = self._reply_with_images(chat_id, msg_id, text, image_urls)
                history_user_text = f"[Người dùng gửi {len(image_urls)} hình ảnh] {text or '(không có chú thích)'}"
            elif is_stock_expert_request(text):
                send_text_to_chat(
                    self.settings,
                    chat_id,
                    "📊 Đang quét đồ thị 65 phiên (MA20, MA50, RSI14) và tin tức chứng khoán cho bạn, chờ khoảng 20 giây nhé...",
                )
                expert_report = collect_market_expert_report(lookback_hours=36)
                expert_text = format_expert_report_for_prompt(expert_report)
                clusters = self._get_or_hunt_clusters(force_refresh=False)
                reply = compose_stock_expert_brief(self.settings, expert_text, news_clusters=clusters)
                history_user_text = text
            elif is_news_request(text):
                send_text_to_chat(
                    self.settings,
                    chat_id,
                    "⏳ Đang săn tin mới nhất từ các báo Việt Nam & Quốc tế cho bạn, chờ mình khoảng 15–20 giây nhé...",
                )
                clusters = self._get_or_hunt_clusters(force_refresh=True)
                stock_text = ""
                try:
                    stock_text = format_watchlist_for_prompt(collect_watchlist_report())
                except Exception as exc:
                    logger.debug("Bỏ qua dữ liệu cổ phiếu khi trả lời nhanh: %s", exc)
                reply = compose_custom_digest(self.settings, clusters, text, stock_report_text=stock_text)
                history_user_text = text
            else:
                reply = self._reply_conversational(chat_id, text)
                history_user_text = text

            self._append_history(chat_id, "user", history_user_text)
            self._append_history(chat_id, "model", reply)
            send_text_to_chat(self.settings, chat_id, reply)
        except Exception as exc:
            logger.exception("Lỗi khi xử lý tin nhắn Zalo: %s", exc)
            try:
                send_text_to_chat(
                    self.settings,
                    chat_id,
                    f"⚠️ Xin lỗi, mình gặp sự cố tạm thời khi xử lý yêu cầu ({type(exc).__name__}). Bạn thử nhắn lại sau vài giây nhé!",
                )
            except Exception:
                pass

    def _reply_with_images(self, chat_id: str, msg_id: str, text: str, image_urls: list[str]) -> str:
        parts: list[dict] = []
        for idx, url in enumerate(image_urls[:3]):
            downloaded = _download_image_bytes(url)
            if downloaded is not None:
                mime_type, raw_bytes = downloaded
                if idx == 0:
                    self._save_latest_image(msg_id, mime_type, raw_bytes, text)
                parts.append(
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": base64.b64encode(raw_bytes).decode("ascii"),
                        }
                    }
                )

        if not parts:
            return "⚠️ Mình không tải được ảnh từ liên kết Zalo gửi về. Bạn thử gửi lại ảnh giúp mình nhé!"

        if not self.settings.gemini_api_key:
            return "✅ Đã lưu ảnh vào hộp thư chung Antigravity (chưa cấu hình GEMINI_API_KEY để phân tích ngay)."

        prompt_text = text or (
            "Hãy đọc kỹ toàn bộ nội dung trong hình ảnh này, tóm tắt chính xác thông tin quan trọng, "
            "và nếu đây là ảnh lỗi/tài liệu/công việc, hãy giải thích nguyên nhân và hướng dẫn cách xử lý chi tiết bằng tiếng Việt."
        )
        parts.append({"text": prompt_text})

        now_local = datetime.now(get_tz(self.settings.timezone))
        system_prompt = (
            f"{CHAT_SYSTEM_PROMPT}\n\n"
            f"Thời gian hiện tại: {now_local.strftime('%H:%M ngày %d/%m/%Y')} (giờ Việt Nam). "
            "Người dùng vừa gửi hình ảnh trực tiếp qua Zalo để nhờ bạn đọc và xử lý."
        )
        contents = self._get_history_snapshot(chat_id)
        contents.append({"role": "user", "parts": parts})
        return call_gemini_chat(
            settings=self.settings,
            system_prompt=system_prompt,
            contents=contents,
            temperature=0.4,
            max_output_tokens=2048,
        )

    def _reply_conversational(self, chat_id: str, text: str) -> str:
        if not self.settings.gemini_api_key:
            return (
                "Hiện chưa cấu hình GEMINI_API_KEY để trò chuyện tự do. "
                "Bạn có thể nhắn \"Lấy tin tức hôm nay\" để mình tổng hợp nhanh nhé!"
            )

        now_local = datetime.now(get_tz(self.settings.timezone))
        system_prompt = (
            f"{CHAT_SYSTEM_PROMPT}\n\n"
            f"Thời gian hiện tại: {now_local.strftime('%H:%M ngày %d/%m/%Y')} (giờ Việt Nam)."
        )
        with self._lock:
            cached = self._cached_clusters
        if cached:
            news_ctx = format_clusters_context(cached, max_items=10)
            system_prompt += f"\n\nDỮ LIỆU TIN TỨC GẦN NHẤT ĐÃ SĂN TRONG PHIÊN:\n{news_ctx}"

        contents = self._get_history_snapshot(chat_id)
        contents.append({"role": "user", "parts": [{"text": text}]})
        return call_gemini_chat(
            settings=self.settings,
            system_prompt=system_prompt,
            contents=contents,
            temperature=0.6,
            max_output_tokens=2048,
        )


def run_polling_loop(
    settings: Settings,
    stop_event: threading.Event | None = None,
) -> None:
    """Chạy vòng lặp lắng nghe tin nhắn Zalo 24/7 bằng long-polling getUpdates."""
    info = fetch_zalo_bot_info(settings.zalo_bot_token)
    logger.info(
        "Bot Zalo '%s' (@%s) đã sẵn sàng nhận tin nhắn 2 chiều! (Nhấn Ctrl+C để dừng)",
        info.get("name", "Bot"),
        info.get("username", ""),
    )

    # Đảm bảo không bị kẹt webhook cũ khi chạy chế độ polling
    try:
        delete_zalo_bot_webhook(settings.zalo_bot_token)
    except Exception as exc:
        logger.debug("Bỏ qua bước xóa webhook: %s", exc)

    manager = BotSessionManager(settings)
    offset: int | None = None
    _start_stock_alert_thread(settings, stop_event=stop_event)

    while stop_event is None or not stop_event.is_set():
        try:
            updates = poll_zalo_bot_updates(
                settings.zalo_bot_token,
                offset=offset,
                poll_timeout=20,
            )
            for item in updates:
                _, _, _, uid, _ = extract_message_fields(item)
                if uid is not None:
                    offset = uid + 1
                manager.handle_incoming_item(item)
        except KeyboardInterrupt:
            logger.info("Đã dừng Bot Zalo.")
            break
        except Exception as exc:
            logger.warning("Lỗi tạm thời khi polling Zalo (%s), thử lại sau 5s...", exc)
            if stop_event is not None:
                stop_event.wait(5.0)
            else:
                time.sleep(5.0)


def run_webhook_server(
    settings: Settings,
    host: str = "0.0.0.0",
    port: int = 8080,
    secret_token: str = "",
) -> None:
    """Chạy HTTP Webhook server (dành cho triển khai Cloud 24/7 như Render/Koyeb/VPS)."""
    manager = BotSessionManager(settings)
    expected_secret = (
        secret_token
        or os.getenv("ZALO_WEBHOOK_SECRET", "").strip()
        or "zaloia_webhook_secret_2026"
    )

    class ZaloWebhookHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            logger.info("Webhook HTTP: " + format, *args)

        def do_HEAD(self) -> None:
            self.send_response(200)
            self.end_headers()

        def _is_authorized_get(self, parsed_query: dict[str, list[str]]) -> bool:
            if not expected_secret:
                return True
            hdr = self.headers.get("X-Bot-Api-Secret-Token", "")
            q_tok = (parsed_query.get("token") or [""])[0]
            return hdr == expected_secret or q_tok == expected_secret

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/cron/digest", "/cron/stock-brief"):
                query = urllib.parse.parse_qs(parsed.query)
                if not self._is_authorized_get(query):
                    self.send_response(403)
                    self.end_headers()
                    return
                target_fn = _run_scheduled_news_digest if parsed.path == "/cron/digest" else _run_scheduled_stock_brief
                threading.Thread(target=target_fn, args=(settings,), daemon=True).start()
                body = b'{"ok":true,"started":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if parsed.path in ("/latest-image", "/latest-image/meta"):
                query = urllib.parse.parse_qs(parsed.query)
                if not self._is_authorized_get(query):
                    self.send_response(403)
                    self.end_headers()
                    return
                if parsed.path == "/latest-image/meta":
                    meta = manager.get_latest_image(include_data=False)
                    if not meta:
                        self.send_response(404)
                        self.end_headers()
                        return
                    body = json.dumps(meta, ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                item = manager.get_latest_image(include_data=True)
                if not item:
                    self.send_response(404)
                    self.end_headers()
                    return
                raw_img = item["data"]
                self.send_response(200)
                self.send_header("Content-Type", item["mime_type"])
                self.send_header("Content-Length", str(len(raw_img)))
                self.end_headers()
                self.wfile.write(raw_img)
                return

            body = b'{"status":"ok","service":"daily-news-hunter-zalo-bot"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            if expected_secret:
                got_secret = self.headers.get("X-Bot-Api-Secret-Token", "")
                if got_secret != expected_secret:
                    self.send_response(403)
                    self.end_headers()
                    return

            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                self.send_response(400)
                self.end_headers()
                return

            # Trả HTTP 200 ngay lập tức để Zalo không timeout, xử lý AI ở luồng nền
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

            threading.Thread(
                target=manager.handle_incoming_item,
                args=(payload,),
                daemon=True,
            ).start()

    server = ThreadingHTTPServer((host, port), ZaloWebhookHandler)
    logger.info("Đang chạy Zalo Webhook Server tại http://%s:%d ...", host, port)

    public_url = (os.getenv("WEBHOOK_URL", "").strip() or os.getenv("RENDER_EXTERNAL_URL", "").strip()).rstrip("/")
    if public_url and settings.zalo_bot_token:
        webhook_endpoint = f"{public_url}/webhook"
        try:
            set_zalo_bot_webhook(settings.zalo_bot_token, webhook_endpoint, secret_token=expected_secret)
            logger.info("Đã tự động đăng ký Zalo Webhook tại: %s", webhook_endpoint)
        except Exception as exc:
            logger.warning("Không thể tự đăng ký Zalo Webhook (%s): %s", webhook_endpoint, exc)

    _start_stock_alert_thread(settings)
    _start_daily_schedule_thread(settings)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Đã dừng Webhook Server.")
    finally:
        server.server_close()


def _start_stock_alert_thread(
    settings: Settings,
    stop_event: threading.Event | None = None,
    interval_seconds: float = 1800.0,
) -> None:
    """Theo dõi chủ động VEA, SCS, HPG & VN-Index trong giờ giao dịch và báo ngay khi có biến động mạnh."""
    if not (settings.zalo_bot_token and settings.zalo_chat_id):
        return

    def _watcher() -> None:
        alerted_keys: set[str] = set()
        tz = get_tz(settings.timezone)
        target_chat = settings.zalo_chat_id.split(",")[0].strip()

        while stop_event is None or not stop_event.is_set():
            now = datetime.now(tz)
            # Chỉ quét cảnh báo trong ngày làm việc (T2-T6, 09:00 - 15:30 giờ VN)
            if now.weekday() < 5 and (9 <= now.hour <= 15):
                today_key = now.strftime("%Y-%m-%d")
                try:
                    report = collect_watchlist_report(lookback_hours=6)
                    alerts: list[str] = []

                    vni = report["vnindex"]
                    if vni.change_pct is not None and abs(vni.change_pct) >= 1.5:
                        k = f"{today_key}:VNI:{round(vni.change_pct)}"
                        if k not in alerted_keys:
                            alerted_keys.add(k)
                            alerts.append(
                                f"• VN-Index biến động mạnh: {vni.price:,.2f} điểm ({vni.change_pct:+.2f}%)"
                            )

                    for q in report["quotes"]:
                        if q.change_pct is not None and abs(q.change_pct) >= 3.0:
                            k = f"{today_key}:{q.symbol}:{round(q.change_pct)}"
                            if k not in alerted_keys:
                                alerted_keys.add(k)
                                alerts.append(
                                    f"• Cổ phiếu {q.symbol} biến động mạnh: {q.price:,.2f} ({q.change_pct:+.2f}%)"
                                )

                    for sym, arts in (report.get("news") or {}).items():
                        if sym == "MARKET":
                            continue
                        for art in arts[:2]:
                            k = f"{today_key}:NEWS:{sym}:{art.title[:40]}"
                            if k not in alerted_keys:
                                alerted_keys.add(k)
                                alerts.append(f"• Tin mới mã {sym}: {art.title}\n  {art.link}")

                    if alerts:
                        msg = (
                            f"🚨 CẢNH BÁO CHỨNG KHOÁN & DANH MỤC ({now.strftime('%H:%M %d/%m')})\n\n"
                            + "\n".join(alerts)
                        )
                        send_text_to_chat(settings, target_chat, msg)
                except Exception as exc:
                    logger.debug("Lỗi tạm khi quét cảnh báo cổ phiếu: %s", exc)

            if stop_event is not None:
                stop_event.wait(interval_seconds)
            else:
                time.sleep(interval_seconds)

    threading.Thread(target=_watcher, daemon=True).start()
    logger.info("Đã bật luồng theo dõi chủ động VEA, SCS, HPG & VN-Index.")


def _run_scheduled_news_digest(settings: Settings) -> None:
    """Chạy bản tin tổng hợp 08:00 / 19:00 trên Render và gửi về Zalo."""
    try:
        sources = load_sources(settings.sources_path)
        clusters = hunt_daily_news(
            sources=sources,
            lookback_hours=settings.lookback_hours,
            max_per_region=max(10, settings.max_articles_to_ai // 2),
        )
        stock_text = ""
        try:
            stock_text = format_watchlist_for_prompt(collect_watchlist_report())
        except Exception as exc:
            logger.warning("Bỏ qua dữ liệu cổ phiếu trong bản tin định kỳ: %s", exc)
        digest_text = compose_evening_digest(settings, clusters, stock_report_text=stock_text)
        parts = send_digest_to_zalo(settings, digest_text)
        logger.info("Đã gửi bản tin định kỳ qua Zalo (%d phần).", parts)
    except Exception as exc:
        logger.exception("Lỗi khi chạy bản tin định kỳ trên Render: %s", exc)


def _run_scheduled_stock_brief(settings: Settings) -> None:
    """Chạy bản tin phân tích chứng khoán 10:30 trên Render và gửi về Zalo."""
    try:
        sources = load_sources(settings.sources_path)
        expert_report = collect_market_expert_report(lookback_hours=36)
        expert_text = format_expert_report_for_prompt(expert_report)
        clusters = hunt_daily_news(sources=sources, lookback_hours=24, max_per_region=8)
        brief_text = compose_stock_expert_brief(settings, expert_text, news_clusters=clusters)
        parts = send_digest_to_zalo(settings, brief_text)
        logger.info("Đã gửi bản tin chứng khoán 10:30 qua Zalo (%d phần).", parts)
    except Exception as exc:
        logger.exception("Lỗi khi chạy bản tin chứng khoán 10:30 trên Render: %s", exc)


def _start_daily_schedule_thread(
    settings: Settings,
    stop_event: threading.Event | None = None,
) -> None:
    """Lịch tự động nội bộ trên Render: 08:00, 10:30 (T2-T6), 19:00 giờ Việt Nam."""
    if not (settings.zalo_bot_token and settings.zalo_chat_id):
        return

    def _scheduler() -> None:
        tz = get_tz(settings.timezone)
        sent_slots: set[str] = set()
        while stop_event is None or not stop_event.is_set():
            now = datetime.now(tz)
            day = now.strftime("%Y-%m-%d")
            hhmm = (now.hour, now.minute)

            if hhmm in ((8, 0), (19, 0)):
                slot = f"{day}:{now.hour:02d}:{now.minute:02d}"
                if slot not in sent_slots:
                    sent_slots.add(slot)
                    logger.info("Tới giờ hẹn %s — bắt đầu gửi bản tin tổng hợp...", slot)
                    threading.Thread(target=_run_scheduled_news_digest, args=(settings,), daemon=True).start()

            if now.weekday() < 5 and hhmm == (10, 30):
                slot = f"{day}:10:30"
                if slot not in sent_slots:
                    sent_slots.add(slot)
                    logger.info("Tới giờ hẹn %s — bắt đầu gửi bản tin chứng khoán 10:30...", slot)
                    threading.Thread(target=_run_scheduled_stock_brief, args=(settings,), daemon=True).start()

            if len(sent_slots) > 30:
                sent_slots.clear()

            if stop_event is not None:
                stop_event.wait(30.0)
            else:
                time.sleep(30.0)

    threading.Thread(target=_scheduler, daemon=True).start()
    logger.info("Đã bật lịch tự động trên Render: 08:00, 10:30 (T2-T6), 19:00 (%s).", settings.timezone)
