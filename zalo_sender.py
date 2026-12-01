"""Module phát hành bản tin qua Zalo (100% Python stdlib, hỗ trợ Zalo Bot Platform & Zalo OA v3)."""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from config import Settings

logger = logging.getLogger(__name__)

ZALO_MAX_CHARS = 1850


def split_for_zalo(text: str, max_len: int = ZALO_MAX_CHARS) -> list[str]:
    """Chia bản tin dài thành các đoạn dưới 2.000 ký tự, ưu tiên ngắt theo đoạn."""
    clean_text = text.strip()
    if len(clean_text) <= max_len:
        return [clean_text]

    paragraphs = clean_text.split("\n\n")
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue

        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= max_len:
            current = candidate
            continue

        if current:
            chunks.append(current)
            current = ""

        if len(para) <= max_len:
            current = para
        else:
            for line in para.splitlines():
                line_cand = f"{current}\n{line}" if current else line
                if len(line_cand) <= max_len:
                    current = line_cand
                else:
                    if current:
                        chunks.append(current)
                    while len(line) > max_len:
                        chunks.append(line[:max_len])
                        line = line[max_len:]
                    current = line

    if current:
        chunks.append(current)

    if len(chunks) > 1:
        total = len(chunks)
        return [f"[{i}/{total}]\n{chunk}" for i, chunk in enumerate(chunks, start=1)]
    return chunks


def _request_json(
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json_body: dict | None = None,
    form_body: dict[str, str] | None = None,
    timeout: float = 25.0,
) -> dict:
    hdrs = dict(headers or {})
    data_bytes: bytes | None = None
    if json_body is not None:
        hdrs.setdefault("Content-Type", "application/json")
        data_bytes = json.dumps(json_body).encode("utf-8")
    elif form_body is not None:
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
        data_bytes = urllib.parse.urlencode(form_body).encode("utf-8")

    req = urllib.request.Request(url, data=data_bytes, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {err.code} từ Zalo API: {detail}") from err


# ---------------------------------------------------------------------------
# MODE 1: ZALO BOT PLATFORM (https://bot.zaloplatforms.com)
# ---------------------------------------------------------------------------

def fetch_zalo_bot_info(bot_token: str) -> dict:
    if not bot_token:
        raise ValueError("Thiếu ZALO_BOT_TOKEN trong file .env.")
    url = f"https://bot-api.zaloplatforms.com/bot{bot_token}/getMe"
    data = _request_json(url, method="GET", timeout=15.0)
    if not data.get("ok"):
        raise RuntimeError(f"Zalo Bot Token không hợp lệ: {data}")
    return data.get("result") or {}


def fetch_zalo_bot_chat_ids(bot_token: str, poll_timeout: int = 10) -> list[dict]:
    if not bot_token:
        raise ValueError("Thiếu ZALO_BOT_TOKEN trong file .env.")
    url = f"https://bot-api.zaloplatforms.com/bot{bot_token}/getUpdates"
    data = _request_json(
        url,
        method="POST",
        json_body={"timeout": poll_timeout},
        timeout=float(poll_timeout + 10),
    )

    if not data.get("ok"):
        if data.get("error_code") == 408:
            return []
        raise RuntimeError(f"Zalo Bot getUpdates lỗi: {data}")

    results = data.get("result") or []
    if isinstance(results, dict):
        results = [results] if results else []

    chats: list[dict] = []
    seen_ids: set[str] = set()
    for item in results:
        msg = item.get("message") or item
        chat = msg.get("chat") or {}
        sender = msg.get("from") or {}
        cid = str(chat.get("id") or sender.get("id") or "")
        if cid and cid not in seen_ids:
            seen_ids.add(cid)
            chats.append(
                {
                    "chat_id": cid,
                    "chat_type": chat.get("chat_type", "UNKNOWN"),
                    "name": sender.get("display_name") or chat.get("title") or "Unknown",
                    "text": msg.get("text", ""),
                }
            )
    return chats


def poll_zalo_bot_updates(
    bot_token: str,
    offset: int | None = None,
    poll_timeout: int = 20,
) -> list[dict]:
    """Lấy các cập nhật tin nhắn mới từ Zalo Bot Platform (long-polling)."""
    if not bot_token:
        raise ValueError("Thiếu ZALO_BOT_TOKEN trong file .env.")
    url = f"https://bot-api.zaloplatforms.com/bot{bot_token}/getUpdates"
    payload: dict = {"timeout": poll_timeout}
    if offset is not None:
        payload["offset"] = offset
    data = _request_json(
        url,
        method="POST",
        json_body=payload,
        timeout=float(poll_timeout + 15),
    )
    if not data.get("ok"):
        if data.get("error_code") == 408:
            return []
        raise RuntimeError(f"Zalo Bot getUpdates lỗi: {data}")
    results = data.get("result") or []
    if isinstance(results, dict):
        return [results] if results else []
    return list(results)


def set_zalo_bot_webhook(bot_token: str, webhook_url: str, secret_token: str = "") -> dict:
    """Đăng ký Webhook URL cho Zalo Bot Platform."""
    if not bot_token:
        raise ValueError("Thiếu ZALO_BOT_TOKEN.")
    url = f"https://bot-api.zaloplatforms.com/bot{bot_token}/setWebhook"
    body: dict[str, str] = {"url": webhook_url}
    if secret_token:
        body["secret_token"] = secret_token
    data = _request_json(url, method="POST", json_body=body, timeout=20.0)
    if not data.get("ok"):
        raise RuntimeError(f"Đăng ký Webhook thất bại: {data}")
    return data


def delete_zalo_bot_webhook(bot_token: str) -> dict:
    """Xóa Webhook để quay lại chế độ long-polling getUpdates."""
    if not bot_token:
        raise ValueError("Thiếu ZALO_BOT_TOKEN.")
    url = f"https://bot-api.zaloplatforms.com/bot{bot_token}/deleteWebhook"
    try:
        return _request_json(url, method="POST", json_body={}, timeout=15.0)
    except Exception:
        return _request_json(
            f"https://bot-api.zaloplatforms.com/bot{bot_token}/setWebhook",
            method="POST",
            json_body={"url": ""},
            timeout=15.0,
        )


def _send_via_zalo_bot(settings: Settings, chunks: list[str], chat_id: str | None = None) -> None:
    target_chat_id = (chat_id or settings.zalo_chat_id).strip()
    if not settings.zalo_bot_token or not target_chat_id:
        raise ValueError("Thiếu ZALO_BOT_TOKEN hoặc ZALO_CHAT_ID trong cấu hình.")

    url = f"https://bot-api.zaloplatforms.com/bot{settings.zalo_bot_token}/sendMessage"
    for idx, chunk in enumerate(chunks, start=1):
        data = _request_json(
            url,
            method="POST",
            json_body={"chat_id": target_chat_id, "text": chunk},
            timeout=20.0,
        )
        if not data.get("ok", True):
            raise RuntimeError(f"Gửi Zalo Bot phần {idx} thất bại: {data}")
        logger.info("Đã gửi Zalo Bot phần %d/%d thành công.", idx, len(chunks))
        if idx < len(chunks):
            time.sleep(1.0)


def send_text_to_chat(settings: Settings, chat_id: str, text: str) -> int:
    """Gửi tin nhắn phản hồi tới một chat_id cụ thể trên Zalo Bot."""
    chunks = split_for_zalo(text)
    _send_via_zalo_bot(settings, chunks, chat_id=chat_id)
    return len(chunks)


# ---------------------------------------------------------------------------
# MODE 2: ZALO OFFICIAL ACCOUNT API v3
# ---------------------------------------------------------------------------

def _load_oa_tokens(settings: Settings) -> tuple[str, str]:
    access_token = settings.zalo_oa_access_token
    refresh_token = settings.zalo_oa_refresh_token
    store: Path = settings.token_store_path
    if store.exists():
        try:
            saved = json.loads(store.read_text(encoding="utf-8"))
            access_token = saved.get("access_token") or access_token
            refresh_token = saved.get("refresh_token") or refresh_token
        except Exception:
            pass
    return access_token, refresh_token


def _save_oa_tokens(store: Path, access_token: str, refresh_token: str) -> None:
    store.write_text(
        json.dumps({"access_token": access_token, "refresh_token": refresh_token}, indent=2),
        encoding="utf-8",
    )


def _refresh_oa_token(settings: Settings, refresh_token: str) -> tuple[str, str]:
    if not (settings.zalo_app_id and settings.zalo_secret_key and refresh_token):
        raise ValueError("Cần ZALO_APP_ID, ZALO_SECRET_KEY và ZALO_OA_REFRESH_TOKEN.")
    body = _request_json(
        "https://oauth.zaloapp.com/v4/oa/access_token",
        method="POST",
        headers={"secret_key": settings.zalo_secret_key},
        form_body={
            "refresh_token": refresh_token,
            "app_id": settings.zalo_app_id,
            "grant_type": "refresh_token",
        },
    )
    new_access = body.get("access_token")
    new_refresh = body.get("refresh_token") or refresh_token
    if not new_access:
        raise RuntimeError(f"Làm mới Zalo OA token thất bại: {body}")
    _save_oa_tokens(settings.token_store_path, new_access, new_refresh)
    return new_access, new_refresh


def _send_via_zalo_oa(settings: Settings, chunks: list[str]) -> None:
    if not settings.zalo_oa_user_id:
        raise ValueError("Thiếu ZALO_OA_USER_ID trong cấu hình.")

    access_token, refresh_token = _load_oa_tokens(settings)
    if not access_token and refresh_token:
        access_token, refresh_token = _refresh_oa_token(settings, refresh_token)

    url = "https://openapi.zalo.me/v3.0/oa/message/cs"
    for idx, chunk in enumerate(chunks, start=1):
        payload = {"recipient": {"user_id": settings.zalo_oa_user_id}, "message": {"text": chunk}}
        data = _request_json(url, method="POST", headers={"access_token": access_token}, json_body=payload)
        if data.get("error") in (-216, -124) and refresh_token:
            access_token, refresh_token = _refresh_oa_token(settings, refresh_token)
            data = _request_json(url, method="POST", headers={"access_token": access_token}, json_body=payload)
        if data.get("error", 0) != 0:
            raise RuntimeError(f"Gửi Zalo OA phần {idx} thất bại: {data}")
        logger.info("Đã gửi Zalo OA phần %d/%d thành công.", idx, len(chunks))
        if idx < len(chunks):
            time.sleep(1.0)


def send_digest_to_zalo(settings: Settings, digest_text: str) -> int:
    """Phát hành bản tin qua Zalo. Trả về số lượng tin nhắn đã gửi."""
    chunks = split_for_zalo(digest_text)
    if settings.zalo_mode == "oa":
        _send_via_zalo_oa(settings, chunks)
    else:
        _send_via_zalo_bot(settings, chunks)
    return len(chunks)
