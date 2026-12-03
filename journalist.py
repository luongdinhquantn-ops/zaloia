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
3. **Tư duy "Ảnh hưởng gì tới một người dân bình thường?" (BẮT BUỘC)**:
   - Người đọc của bạn là **một người dân Việt Nam bình thường**. Với các tin tiêu điểm và nhóm tin chính, không chỉ kể chuyện gì xảy ra — hãy phân tích **chuyên sâu nhưng dễ hiểu** tác động thực tế tới đời sống của họ ở 2 góc độ:
     • **Kinh tế thực tại**: Ảnh hưởng thế nào tới giá cả sinh hoạt (xăng dầu, thực phẩm, hàng tiêu dùng), lãi suất vay/gửi tiết kiệm, tỷ giá, giá vàng, việc làm, thu nhập hay cơ hội làm ăn trong ngắn và trung hạn?
     • **Chính trị & Chính sách chuyên sâu**: Luật mới, chính sách điều hành hay căng thẳng địa chính trị đó thay đổi gì tới quyền lợi/thủ tục của người dân, chuỗi cung ứng hàng hóa, hay sự ổn định kinh tế – xã hội tại Việt Nam?
4. **Ưu tiên tin có nhiều tờ báo cùng đưa (Độ nóng cao)**: Các cụm tin có `Số nguồn >= 2` là điểm nóng thực sự trong ngày.
5. **Định dạng tối ưu cho Zalo Mobile**:
   - Không dùng cú pháp Markdown phức tạp như `###`, `**...**` quá dày hoặc bảng biểu `|---|` (Zalo tin nhắn thường hiển thị thô dấu `**` và vỡ bảng).
   - Thay vào đó, dùng chữ IN HOA có phân tầng, emoji tinh tế vừa đủ (`📌`, `🇻🇳`, `🌍`, `💡`, `📊`), gạch đầu dòng rõ ràng, khoảng trắng thoáng mắt.
   - Độ dài lý tưởng: **3.200 – 4.800 ký tự tiếng Việt** (đủ sâu để đọc sướng trong 3–4 phút buổi tối, vừa đẹp khi tự động chia thành 2–3 tin nhắn Zalo).

Cấu trúc bắt buộc của bản tin:
📰 BẢN TIN TỔNG HỢP CUỐI NGÀY — [Ngày/Tháng/Năm]
Lời mở đầu (2–3 câu đúc kết "nhịp đập" lớn nhất của thế giới & Việt Nam hôm nay như một người dẫn bản tin tinh tế).

🔥 TIÊU ĐIỂM SỐ 1–3 (Những chuyện làm rung chuyển dòng chảy hôm nay — cả VN & Thế giới)
(Mỗi tin gồm: Tiêu đề đắt giá • Tóm tắt sắc nét + con số cốt lõi • 💡 Tác động thực tế tới người dân bình thường về kinh tế & chính trị • [Nguồn] + 1 link chính)

🇻🇳 VIỆT NAM 24H (3–5 tin nổi bật về thời sự, kinh tế, chính sách, xã hội, hạ tầng — kèm tác động tới đời sống người dân)

🌍 THẾ GIỚI CHUYỂN ĐỘNG (3–5 tin nổi bật về địa chính trị, kinh tế toàn cầu, công nghệ & AI — kèm hệ quả gián tiếp tới Việt Nam)

📱 XU HƯỚNG MẠNG XÃ HỘI & DƯ LUẬN (2–3 chủ đề đang được tìm kiếm bùng nổ trên Google Trends hoặc bàn luận sôi nổi nhất)

📈 DANH MỤC CỦA BẠN (VEA, SCS, HPG) & CHỨNG KHOÁN (Nếu có dữ liệu đính kèm: báo cáo ngắn gọn giá/biến động %, tin tức mới nhất từng mã VEA, SCS, HPG và biến động lớn của VN-Index; tuyệt đối không bịa số liệu giá nếu nguồn ghi chưa lấy được)

🧭 BỨC TRANH TÁC ĐỘNG TỚI BẠN HÔM NAY (Tổng hợp riêng 3–4 gạch đầu dòng súc tích trả lời thẳng: Với tư cách một người dân bình thường, hôm nay bạn cần chú ý gì về túi tiền/chi tiêu/làm ăn và bối cảnh chính sách – xã hội?)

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
    """Lấy danh sách model Gemini khả dụng từ API, ưu tiên các bản mới (3.x/4.x) trước."""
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
            and not any(bad in name.lower() for bad in ("embedding", "tts", "image", "audio", "robotics"))
        ):
            candidates.append(name)

    def _priority(name: str) -> tuple[int, int, str]:
        low = name.lower()
        is_non_flash = 0 if "flash" in low else 1
        # Ưu tiên thế hệ mới (4.x -> 3.x -> 2.5 -> cũ hơn)
        if "gemini-4" in low:
            gen_rank = 0
        elif "gemini-3" in low:
            gen_rank = 1
        elif "gemini-2.5" in low:
            gen_rank = 3
        else:
            gen_rank = 4
        # Trong cùng thế hệ, ưu tiên bản không có -lite trước nếu không lỗi
        lite_rank = 1 if "lite" in low else 0
        return (is_non_flash, gen_rank, f"{lite_rank}_{name}")

    candidates.sort(key=_priority)
    return candidates[:5]


def call_gemini_chat(
    settings: Settings,
    system_prompt: str,
    contents: list[dict],
    temperature: float = 0.45,
    max_output_tokens: int = 4096,
) -> str:
    """Gọi Gemini API với lịch sử hội thoại, tự động retry và chuyển model dự phòng."""
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": settings.gemini_api_key,
    }
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        },
    }

    models_to_try = [settings.gemini_model]
    last_err: Exception | None = None

    tried_discovery = False
    idx = 0
    while idx < len(models_to_try):
        model_name = models_to_try[idx]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        max_attempts = 2 if idx == 0 else 1

        for attempt in range(max_attempts):
            try:
                data = _post_json(url, headers, payload, timeout=45.0)
                candidates = data.get("candidates", [])
                if not candidates:
                    raise RuntimeError(f"Gemini không trả về nội dung: {data}")
                parts = candidates[0].get("content", {}).get("parts", [])
                return "".join(p.get("text", "") for p in parts).strip()
            except (RuntimeError, TimeoutError, urllib.error.URLError, OSError) as exc:
                last_err = exc
                msg = str(exc)
                is_timeout = isinstance(exc, (TimeoutError, urllib.error.URLError, OSError)) or "timed out" in msg.lower()
                is_transient = is_timeout or any(
                    code in msg for code in ("HTTP 503", "HTTP 429", "HTTP 500", "HTTP 502", "HTTP 504")
                )
                is_not_found = "HTTP 404" in msg
                if is_transient and not is_timeout and attempt + 1 < max_attempts:
                    wait_sec = 4
                    logger.warning("Model %s đang quá tải (%s), tự thử lại sau %ds...", model_name, msg[:80], wait_sec)
                    time.sleep(wait_sec)
                    continue
                if (is_transient or is_not_found) and not tried_discovery:
                    tried_discovery = True
                    fallbacks = _discover_gemini_fallbacks(settings.gemini_api_key, settings.gemini_model)
                    if fallbacks:
                        logger.warning("Model %s gặp sự cố (%s) -> chuyển sang model dự phòng: %s", model_name, msg[:70], fallbacks)
                        models_to_try.extend(fallbacks)
                break
        idx += 1

    raise last_err or RuntimeError("Không thể gọi Gemini API.")


def _call_gemini(settings: Settings, user_prompt: str) -> str:
    return call_gemini_chat(
        settings=settings,
        system_prompt=EDITOR_SYSTEM_PROMPT,
        contents=[{"role": "user", "parts": [{"text": user_prompt}]}],
    )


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
    stock_report_text: str = "",
) -> str:
    """Biên tập bản tin cuối ngày bằng AI (hoặc fallback nếu chưa có key)."""
    now_local = datetime.now(get_tz(settings.timezone))
    date_str = now_local.strftime("%d/%m/%Y")

    raw_feed_text = _format_clusters_for_prompt(clusters_by_region)
    stock_block = f"\n\n{stock_report_text}\n" if stock_report_text else ""
    user_prompt = (
        f"Hôm nay là {date_str} ({now_local.strftime('%H:%M')} giờ Việt Nam).\n"
        f"Các chủ đề người đọc đặc biệt quan tâm: {settings.priority_topics}.\n\n"
        f"Dưới đây là các cụm tin đã được hệ thống săn tin quét và xếp hạng độ nóng trong 24h qua:\n\n"
        f"{raw_feed_text}"
        f"{stock_block}\n\n"
        f"Hãy biên tập bản tin hoàn chỉnh theo đúng chuẩn mực báo chí (nhớ đưa đủ mục theo dõi cổ phiếu VEA, SCS, HPG & VN-Index nếu có dữ liệu đính kèm)."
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


def format_clusters_context(clusters_by_region: dict[str, list[StoryCluster]], max_items: int = 12) -> str:
    """Rút gọn cụm tin để làm ngữ cảnh hỏi đáp cho Trợ lý Bot."""
    lines: list[str] = []
    for label, key in (("VIỆT NAM", "vietnam"), ("THẾ GIỚI", "world")):
        lines.append(f"=== {label} ===")
        for idx, cl in enumerate(clusters_by_region.get(key, [])[:max_items], start=1):
            art = cl.lead
            outlets = ", ".join(cl.related_outlets)
            lines.append(
                f"[{idx}] {art.title} ({outlets} | {art.category})\n"
                f"Tóm tắt: {art.summary[:350]}\n"
                f"Link: {art.link}"
            )
    return "\n".join(lines)


def compose_custom_digest(
    settings: Settings,
    clusters_by_region: dict[str, list[StoryCluster]],
    user_request: str,
    stock_report_text: str = "",
) -> str:
    """Biên tập bản tin theo yêu cầu cụ thể của người dùng trên Zalo."""
    now_local = datetime.now(get_tz(settings.timezone))
    date_str = now_local.strftime("%d/%m/%Y")
    raw_feed_text = _format_clusters_for_prompt(clusters_by_region)
    stock_block = f"\n\n{stock_report_text}\n" if stock_report_text else ""

    user_prompt = (
        f"Hôm nay là {date_str} ({now_local.strftime('%H:%M')} giờ Việt Nam).\n"
        f"Người dùng vừa nhắn tin Zalo yêu cầu: \"{user_request}\"\n\n"
        f"Dưới đây là các cụm tin mới nhất vừa săn được từ báo chí Việt Nam & Quốc tế trong {settings.lookback_hours}h qua:\n\n"
        f"{raw_feed_text}"
        f"{stock_block}\n\n"
        f"Hãy tổng hợp và trả lời đúng trọng tâm yêu cầu của người dùng, trình bày gọn gàng, dễ đọc trên điện thoại Zalo (không dùng markdown `**` hay `###`, dùng emoji và IN HOA phân tầng, ghi rõ [Nguồn] và link chính). "
        f"Đặc biệt, với mỗi tin quan trọng và ở phần kết, hãy đứng ở góc độ MỘT NGƯỜI DÂN BÌNH THƯỜNG để phân tích chuyên sâu nhưng dễ hiểu: tin này ảnh hưởng gì tới đời sống thực tại của họ (giá cả sinh hoạt, xăng dầu, lãi suất, tỷ giá, việc làm, thu nhập, chính sách/quyền lợi công dân và bối cảnh chính trị – xã hội). "
        f"Nếu người dùng hỏi chung về tin thế giới và Việt Nam hôm nay, hãy chia rõ 2 mục 🇻🇳 VIỆT NAM và 🌍 THẾ GIỚI với những tin nóng nhất, kèm mục 🧭 TÁC ĐỘNG TỚI ĐỜI SỐNG CỦA BẠN."
    )

    if settings.gemini_api_key:
        return _call_gemini(settings, user_prompt)
    if settings.openai_api_key:
        return _call_openai_compatible(settings, user_prompt)
    return _fallback_digest(clusters_by_region, date_str)


STOCK_EXPERT_SYSTEM_PROMPT = """Bạn là Giám đốc Chiến lược & Chuyên gia Phân tích Chứng khoán Việt Nam với 20 năm kinh nghiệm thực chiến (kết hợp phân tích cơ bản đầu ngành + phân tích đồ thị kỹ thuật MA20, MA50, RSI14, hỗ trợ/kháng cự và dòng tiền).

Nguyên tắc bắt buộc:
1. **Trung thực tuyệt đối với số liệu**: Mọi con số giá, %, MA20, MA50, RSI14, hỗ trợ/kháng cự phải lấy ĐÚNG từ dữ liệu đồ thị được cung cấp. Tuyệt đối không bịa giá nếu nguồn ghi chưa lấy được dữ liệu.
2. **Ưu tiên cổ phiếu ổn định, nền tảng vững chắc**: Chỉ chọn lọc từ rổ cổ phiếu đầu ngành tài chính lành mạnh, kinh doanh cốt lõi bền vững. Không khuyến khích đánh bạc hay FOMO cổ phiếu đầu cơ.
3. **Định dạng gọn đẹp cho Zalo Mobile**: Không dùng `**` hay `###`, dùng chữ IN HOA phân tầng, emoji vừa phải (`📊`, `📰`, `💎`, `🛡️`, `⚠️`), súc tích 2.500–4.000 ký tự.

Cấu trúc bản tin phân tích 10:30 sáng:
📊 NHẬN ĐỊNH XU HƯỚNG THỊ TRƯỜNG (VN-INDEX)
- Phân tích xu hướng ngắn hạn (so với MA20) & trung hạn (so với MA50), động lượng RSI14, thanh khoản và vùng hỗ trợ/kháng cự.

📰 TIN TỨC NỔI BẬT ẢNH HƯỞNG THỊ TRƯỜNG
- Tóm tắt 2–4 tin vĩ mô/chứng khoán nóng nhất đang chi phối dòng tiền hôm nay.

📌 ĐÁNH GIÁ DANH MỤC CỦA BẠN (VEA, SCS, HPG)
- Tình trạng đồ thị & tin tức riêng từng mã VEA, SCS, HPG (nên giữ, quan sát hay chờ vùng hỗ trợ nào).

💎 TOP 2–3 MÃ NỀN TẢNG VỮNG CHẮC — GIÁ TỐT ĐÁNG CHÚ Ý
- Chọn những mã có đồ thị đẹp nhất (ví dụ: đang tích lũy chặt trên MA20/MA50, hoặc điều chỉnh về vùng hỗ trợ MA20/MA50 với RSI cân bằng 35–58, không bị quá mua).
- Mỗi mã nêu rõ: Vị thế nền tảng cơ bản • Tín hiệu đồ thị kỹ thuật thực tế • Vùng giá thăm dò tham khảo & ngưỡng quản trị rủi ro.

⚠️ LƯU Ý QUẢN TRỊ RỦI RO
- 1–2 câu nhắc kỷ luật giải ngân từng phần, quản lý tỷ trọng (nội dung tham khảo phân tích dữ liệu, không phải cam kết lợi nhuận)."""


def compose_stock_expert_brief(
    settings: Settings,
    expert_report_text: str,
    news_clusters: dict[str, list[StoryCluster]] | None = None,
) -> str:
    """Biên tập bản tin phân tích chứng khoán chuyên sâu lúc 10:30 sáng."""
    now_local = datetime.now(get_tz(settings.timezone))
    date_str = now_local.strftime("%d/%m/%Y")
    macro_ctx = ""
    if news_clusters:
        macro_ctx = "\n\n=== TIN VĨ MÔ & THỜI SỰ NỔI BẬT ===\n" + format_clusters_context(news_clusters, max_items=6)

    user_prompt = (
        f"Hôm nay là {date_str} ({now_local.strftime('%H:%M')} giờ Việt Nam — bản tin phân tích chứng khoán giữa phiên sáng).\n\n"
        f"{expert_report_text}"
        f"{macro_ctx}\n\n"
        f"Hãy lập bản tin phân tích thị trường chứng khoán và lọc ra các mã nền tảng vững chắc, giá tốt đáng chú ý theo đúng cấu trúc chuyên gia 20 năm kinh nghiệm."
    )

    if settings.gemini_api_key:
        return call_gemini_chat(
            settings=settings,
            system_prompt=STOCK_EXPERT_SYSTEM_PROMPT,
            contents=[{"role": "user", "parts": [{"text": user_prompt}]}],
            temperature=0.35,
            max_output_tokens=4096,
        )
    return f"📊 BẢN TIN CHỨNG KHOÁN {date_str}\n\n{expert_report_text}"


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
