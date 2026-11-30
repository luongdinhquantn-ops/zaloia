"""Module 'Nhà báo & Tổng biên tập AI': chắt lọc, đối chiếu đa nguồn và viết bản tin cuối ngày (100% Python stdlib)."""

from __future__ import annotations

import html
import json
import logging
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from config import Settings
from hunter import StoryCluster

logger = logging.getLogger(__name__)

EDITOR_SYSTEM_PROMPT = """Bạn là một Tổng Biên Tập kỳ cựu, một nhà báo điều tra sắc sảo và một cây bút bình luận thời sự tinh tế (kết hợp tầm nhìn của The Economist, Financial Times và văn phong báo chí Việt Nam chuẩn mực, giàu sức gợi).

Nhiệm vụ của bạn: Từ dữ liệu thô hàng chục bản tin trong 24 giờ qua của báo chí Việt Nam và Quốc tế, hãy tổng hợp thành **BẢN TIN CHIẾN LƯỢC CUỐI NGÀY** gửi qua Zalo cho người đọc bận rộn nhưng muốn nắm trọn bức tranh toàn cảnh.

Nguyên tắc nghề nghiệp bắt buộc:
1. **Không bịa đặt, không suy diễn ngoài dữ liệu**: Mọi sự kiện, con số, tên riêng đều phải bám sát dữ liệu nguồn được cung cấp. Luôn ghi rõ nguồn báo chí ở cuối mỗi tin (ví dụ: `[VnExpress, Tuổi Trẻ]` hoặc `[BBC, NYTimes]`).
2. **Viết như một nhà báo, không dịch máy**: Dùng tiếng Việt tự nhiên, sắc gọn, giàu nhịp điệu, có chiều sâu. Tránh câu chữ sáo rỗng, tránh giật tít câu view rẻ tiền.
3. **Tư duy "So What?" (Tại sao tin này quan trọng?)**: Với các tin tiêu điểm, đừng chỉ kể *chuyện gì xảy ra* — hãy nêu ngắn gọn *bối cảnh hoặc tác động* tới kinh tế, thị trường, công nghệ hoặc đời sống.
4. **Ưu tiên tin có nhiều tờ báo cùng đưa (Độ nóng cao)**: Các cụm tin có `Số nguồn >= 2` là điểm nóng thực sự trong ngày.
5. **Định dạng tối ưu cho Zalo Mobile**:
   - Không dùng cú pháp Markdown phức tạp như `###`, `**...**` quá dày hoặc bảng biểu `|---|` (Zalo tin nhắn thường hiển thị thô dấu `**` và vỡ bảng).
   - Thay vào đó, dùng chữ IN HOA có phân tầng, emoji tinh tế vừa đủ (`📌`, `🇻🇳`, `🌍`, `💡`, `📊`), gạch đầu dòng rõ ràng, khoảng trắng thoáng mắt.
   - Độ dài lý tưởng: **3.200 – 4.800 ký tự tiếng Việt** (đủ sâu để đọc sướng trong 3–4 phút buổi tối, vừa đẹp khi tự động chia thành 2–3 tin nhắn Zalo).

Cấu trúc bắt buộc của bản tin:
📰 BẢN TIN TỔNG HỢP CUỐI NGÀY — [Ngày/Tháng/Năm]
Lời mở đầu (2–3 câu đúc kết "nhịp đập" lớn nhất của thế giới & Việt Nam hôm nay như một người dẫn bản tin tinh tế).

🔥 TIÊU ĐIỂM SỐ 1–3 (Những chuyện làm rung chuyển dòng chảy hôm nay — cả VN & Thế giới)
(Mỗi tin gồm: Tiêu đề đắt giá • Tóm tắt sắc nét + con số cốt lõi • Ý nghĩa / Bối cảnh • [Nguồn] + 1 link chính)

🇻🇳 VIỆT NAM 24H (3–5 tin nổi bật về thời sự, kinh tế, chính sách, xã hội, hạ tầng)

🌍 THẾ GIỚI CHUYỂN ĐỘNG (3–5 tin nổi bật về địa chính trị, kinh tế toàn cầu, công nghệ & AI)

🔎 GÓC NHÌN DƯỚI DÒNG CHẢY (1–2 xu hướng hoặc tin quan trọng nhưng ít ồn ào mà người tinh ý nên để tâm)

💬 CON SỐ / DẤU ẤN TRONG NGÀY (1 câu chốt cô đọng khép lại bản tin).
"""


def get_tz(tz_name: str):
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return timezone(timedelta(hours=7))


def _post_json(url: str, headers: dict[str, str], payload: dict, timeout: float = 90.0) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {err.code} từ {url}: {detail}") from err


def _format_clusters_for_prompt(clusters_by_region: dict[str, list[StoryCluster]]) -> str:
    lines: list[str] = []
    for label, key in (("TIN NỔI BẬT VIỆT NAM", "vietnam"), ("TIN NỔI BẬT THẾ GIỚI", "world")):
        lines.append(f"=== {label} ===")
        for idx, cl in enumerate(clusters_by_region.get(key, []), start=1):
            art = cl.lead
            outlets_str = ", ".join(cl.related_outlets)
            lines.append(
                f"[{idx}] (Hotness={cl.hotness_score} | Số nguồn={len(cl.related_outlets)}: {outlets_str} | Chuyên mục={art.category})\n"
                f"Tiêu đề: {art.title}\n"
                f"Tóm tắt RSS: {art.summary}\n"
                f"Trích đoạn bài: {art.body_excerpt or '(không có)'}\n"
                f"Link: {art.link}\n"
            )
    return "\n".join(lines)


def _discover_gemini_fallbacks(api_key: str, exclude_model: str) -> list[str]:
    """Lấy danh sách model Gemini khả dụng từ API để dự phòng khi model chính quá tải 503."""
    url = "https://generativelanguage.googleapis.com/v1beta/models"
    req = urllib.request.Request(url, headers={"x-goog-api-key": api_key}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []

    candidates: list[str] = []
    for m in data.get("models", []):
        name = m.get("name", "").removeprefix("models/")
        methods = m.get("supportedGenerationMethods", [])
        if (
            name
            and name != exclude_model
            and "generateContent" in methods
            and "gemini" in name.lower()
            and "embedding" not in name.lower()
            and "tts" not in name.lower()
            and "image" not in name.lower()
        ):
            candidates.append(name)

    # Ưu tiên các bản flash / mới nhất trước
    candidates.sort(key=lambda n: ("flash" not in n.lower(), n), reverse=False)
    return candidates[:4]


def _call_gemini(settings: Settings, user_prompt: str) -> str:
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": settings.gemini_api_key,
    }
    payload = {
        "system_instruction": {"parts": [{"text": EDITOR_SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.45,
            "maxOutputTokens": 4096,
        },
    }

    models_to_try = [settings.gemini_model]
    last_err: Exception | None = None

    # Thử model chính tối đa 3 lần khi gặp lỗi tạm thời (503/429/5xx), sau đó mới gọi model dự phòng
    tried_discovery = False
    idx = 0
    while idx < len(models_to_try):
        model_name = models_to_try[idx]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        max_attempts = 3 if idx == 0 else 1

        for attempt in range(max_attempts):
            try:
                data = _post_json(url, headers, payload, timeout=90.0)
                candidates = data.get("candidates", [])
                if not candidates:
                    raise RuntimeError(f"Gemini không trả về nội dung: {data}")
                parts = candidates[0].get("content", {}).get("parts", [])
                return "".join(p.get("text", "") for p in parts).strip()
            except RuntimeError as exc:
                last_err = exc
                msg = str(exc)
                is_transient = any(code in msg for code in ("HTTP 503", "HTTP 429", "HTTP 500", "HTTP 502", "HTTP 504"))
                is_not_found = "HTTP 404" in msg
                if is_transient and attempt + 1 < max_attempts:
                    wait_sec = 4 * (attempt + 1)
                    logger.warning("Model %s đang quá tải (%s), tự thử lại sau %ds...", model_name, msg[:80], wait_sec)
                    time.sleep(wait_sec)
                    continue
                if (is_transient or is_not_found) and not tried_discovery:
                    tried_discovery = True
                    fallbacks = _discover_gemini_fallbacks(settings.gemini_api_key, settings.gemini_model)
                    if fallbacks:
                        logger.warning("Chuyển sang danh sách model dự phòng: %s", fallbacks)
                        models_to_try.extend(fallbacks)
                break
        idx += 1

    raise last_err or RuntimeError("Không thể gọi Gemini API.")


def _call_openai_compatible(settings: Settings, user_prompt: str) -> str:
    url = f"{settings.openai_base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.openai_model,
        "temperature": 0.45,
        "messages": [
            {"role": "system", "content": EDITOR_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }
    data = _post_json(url, headers, payload, timeout=90.0)
    return data["choices"][0]["message"]["content"].strip()


def _fallback_digest(clusters_by_region: dict[str, list[StoryCluster]], date_str: str) -> str:
    lines = [
        f"📰 BẢN TIN TỔNG HỢP CUỐI NGÀY — {date_str}",
        "(Chế độ tổng hợp nhanh — hãy thêm GEMINI_API_KEY hoặc OPENAI_API_KEY vào .env để kích hoạt Nhà báo AI.)",
        "",
        "🇻🇳 VIỆT NAM 24H — TIN NÓNG NHẤT",
    ]
    for i, cl in enumerate(clusters_by_region.get("vietnam", [])[:6], 1):
        outlets = ", ".join(cl.related_outlets)
        lines.append(f"{i}. {cl.lead.title}\n   [{outlets}] {cl.lead.link}")

    lines.append("")
    lines.append("🌍 THẾ GIỚI CHUYỂN ĐỘNG — TIN NÓNG NHẤT")
    for i, cl in enumerate(clusters_by_region.get("world", [])[:6], 1):
        outlets = ", ".join(cl.related_outlets)
        lines.append(f"{i}. {cl.lead.title}\n   [{outlets}] {cl.lead.link}")

    return "\n".join(lines)


def compose_evening_digest(
    settings: Settings,
    clusters_by_region: dict[str, list[StoryCluster]],
) -> str:
    """Biên tập bản tin cuối ngày bằng AI (hoặc fallback nếu chưa có key)."""
    now_local = datetime.now(get_tz(settings.timezone))
    date_str = now_local.strftime("%d/%m/%Y")

    raw_feed_text = _format_clusters_for_prompt(clusters_by_region)
    user_prompt = (
        f"Hôm nay là {date_str} ({now_local.strftime('%H:%M')} giờ Việt Nam).\n"
        f"Các chủ đề người đọc đặc biệt quan tâm: {settings.priority_topics}.\n\n"
        f"Dưới đây là các cụm tin đã được hệ thống săn tin quét và xếp hạng độ nóng trong 24h qua:\n\n"
        f"{raw_feed_text}\n\n"
        f"Hãy biên tập bản tin cuối ngày hoàn chỉnh theo đúng chuẩn mực báo chí."
    )

    if settings.ai_provider == "gemini" and settings.gemini_api_key:
        logger.info("Đang biên tập bản tin bằng Gemini (%s)...", settings.gemini_model)
        return _call_gemini(settings, user_prompt)
    if settings.ai_provider == "openai" and settings.openai_api_key:
        logger.info("Đang biên tập bản tin bằng OpenAI (%s)...", settings.openai_model)
        return _call_openai_compatible(settings, user_prompt)

    if settings.gemini_api_key:
        return _call_gemini(settings, user_prompt)
    if settings.openai_api_key:
        return _call_openai_compatible(settings, user_prompt)

    logger.warning("Chưa cấu hình GEMINI_API_KEY hoặc OPENAI_API_KEY — dùng chế độ tổng hợp nhanh.")
    return _fallback_digest(clusters_by_region, date_str)


def save_digest_archive(
    digest_text: str,
    digests_dir: Path,
    tz_name: str,
) -> tuple[Path, Path]:
    """Lưu bản tin ra cả file văn bản (.md) và trang báo HTML đọc trên trình duyệt."""
    digests_dir.mkdir(parents=True, exist_ok=True)
    now_local = datetime.now(get_tz(tz_name))
    slug = now_local.strftime("%Y-%m-%d")

    md_path = digests_dir / f"{slug}.md"
    html_path = digests_dir / f"{slug}.html"

    md_path.write_text(digest_text, encoding="utf-8")

    escaped_body = html.escape(digest_text).replace("\n", "<br>\n")
    html_doc = f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Bản Tin Cuối Ngày — {slug}</title>
  <style>
    body {{
      font-family: 'Georgia', 'Times New Roman', serif;
      background: #f6f4ef;
      color: #1f1f1f;
      margin: 0;
      padding: 32px 16px;
      line-height: 1.7;
    }}
    .paper {{
      max-width: 760px;
      margin: 0 auto;
      background: #ffffff;
      padding: 40px 44px;
      border-top: 6px solid #111;
      box-shadow: 0 8px 30px rgba(0,0,0,0.08);
    }}
    .masthead {{
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      font-size: 12px;
      letter-spacing: 2px;
      text-transform: uppercase;
      color: #777;
      border-bottom: 1px solid #ddd;
      padding-bottom: 10px;
      margin-bottom: 24px;
    }}
    .content {{
      font-size: 17px;
      white-space: normal;
      word-break: break-word;
    }}
  </style>
</head>
<body>
  <article class="paper">
    <div class="masthead">Daily News Hunter • Ấn bản lưu trữ ngày {now_local.strftime('%d/%m/%Y')}</div>
    <div class="content">{escaped_body}</div>
  </article>
</body>
</html>
"""
    html_path.write_text(html_doc, encoding="utf-8")
    return md_path, html_path
