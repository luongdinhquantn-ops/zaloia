"""Cấu hình trung tâm cho Daily News Hunter (100% Python Standard Library)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv_file(env_path: Path) -> None:
    """Đọc file .env đơn giản không cần thư viện ngoài."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and (value or key not in os.environ):
            os.environ[key] = value


def save_env_value(key: str, value: str, env_path: Path | None = None) -> None:
    """Cập nhật hoặc thêm một biến vào file .env và os.environ."""
    target = env_path or (BASE_DIR / ".env")
    os.environ[key] = value
    lines = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    updated = False
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k, _ = stripped.split("=", 1)
            if k.strip() == key:
                new_lines.append(f"{key}={value}")
                updated = True
                continue
        new_lines.append(line)
    if not updated:
        new_lines.append(f"{key}={value}")
    target.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class Settings:
    ai_provider: str
    gemini_api_key: str
    gemini_model: str
    openai_api_key: str
    openai_base_url: str
    openai_model: str

    zalo_mode: str
    zalo_bot_token: str
    zalo_chat_id: str
    zalo_app_id: str
    zalo_secret_key: str
    zalo_oa_access_token: str
    zalo_oa_refresh_token: str
    zalo_oa_user_id: str

    timezone: str
    send_time: str
    lookback_hours: int
    max_articles_to_ai: int
    priority_topics: str

    sources_path: Path = BASE_DIR / "sources.json"
    digests_dir: Path = BASE_DIR / "digests"
    token_store_path: Path = BASE_DIR / ".zalo_tokens.json"


def load_settings() -> Settings:
    """Đọc cấu hình từ file .env và biến môi trường."""
    _load_dotenv_file(BASE_DIR / ".env")
    return Settings(
        ai_provider=os.getenv("AI_PROVIDER", "gemini").strip().lower(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip(),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
        zalo_mode=os.getenv("ZALO_MODE", "bot").strip().lower(),
        zalo_bot_token=os.getenv("ZALO_BOT_TOKEN", "").strip(),
        zalo_chat_id=os.getenv("ZALO_CHAT_ID", "").strip(),
        zalo_app_id=os.getenv("ZALO_APP_ID", "").strip(),
        zalo_secret_key=os.getenv("ZALO_SECRET_KEY", "").strip(),
        zalo_oa_access_token=os.getenv("ZALO_OA_ACCESS_TOKEN", "").strip(),
        zalo_oa_refresh_token=os.getenv("ZALO_OA_REFRESH_TOKEN", "").strip(),
        zalo_oa_user_id=os.getenv("ZALO_OA_USER_ID", "").strip(),
        timezone=os.getenv("TIMEZONE", "Asia/Ho_Chi_Minh").strip(),
        send_time=os.getenv("SEND_TIME", "21:00").strip(),
        lookback_hours=int(os.getenv("LOOKBACK_HOURS", "24")),
        max_articles_to_ai=int(os.getenv("MAX_ARTICLES_TO_AI", "60")),
        priority_topics=os.getenv(
            "PRIORITY_TOPICS",
            "Thời sự, Kinh tế vĩ mô, Tài chính, Công nghệ & AI, Địa chính trị",
        ).strip(),
    )


def load_sources(path: Path) -> dict[str, list[dict]]:
    """Tải danh sách nguồn báo chí từ sources.json."""
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)
