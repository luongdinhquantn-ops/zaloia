"""Giao diện Desktop Windows cho Daily News Hunter (không cần mở CMD/Terminal)."""

from __future__ import annotations

import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, scrolledtext

from bot_interactive import run_polling_loop
from config import load_settings, load_sources, save_env_value
from hunter import hunt_daily_news
from journalist import compose_evening_digest, get_tz, save_digest_archive
from zalo_sender import fetch_zalo_bot_chat_ids, fetch_zalo_bot_info, send_digest_to_zalo


class NewsHunterApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Daily News Hunter — Nhà Báo AI & Tin Nóng Zalo")
        self.root.geometry("960x680")
        self.root.minsize(820, 560)
        self.root.configure(bg="#f4f6f9")

        self.busy = False
        self.scheduler_running = False
        self.bot_stop_event: threading.Event | None = None
        self.last_sent_date: str | None = None
        self.latest_html_path: Path | None = None

        self._build_ui()
        self._refresh_status()

    def _build_ui(self) -> None:
        header = tk.Frame(self.root, bg="#16213e", padx=18, pady=14)
        header.pack(fill="x")

        tk.Label(
            header,
            text="DAILY NEWS HUNTER — TỔNG BIÊN TẬP TIN TỨC CUỐI NGÀY",
            font=("Segoe UI", 14, "bold"),
            fg="#ffffff",
            bg="#16213e",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Săn tin nóng Việt Nam & Thế giới đa nguồn • Biên tập chuẩn báo chí bằng Gemini AI • Gửi thẳng về Zalo",
            font=("Segoe UI", 9),
            fg="#b8c4d9",
            bg="#16213e",
        ).pack(anchor="w", pady=(2, 0))

        # Status & Chat ID bar
        status_frame = tk.LabelFrame(
            self.root,
            text=" Trạng thái kết nối ",
            font=("Segoe UI", 9, "bold"),
            bg="#ffffff",
            fg="#1f2937",
            padx=12,
            pady=10,
        )
        status_frame.pack(fill="x", padx=14, pady=(12, 8))

        self.lbl_status = tk.Label(
            status_frame,
            text="Đang kiểm tra cấu hình...",
            font=("Segoe UI", 9),
            bg="#ffffff",
            fg="#111827",
            justify="left",
            anchor="w",
        )
        self.lbl_status.pack(fill="x")

        cid_row = tk.Frame(status_frame, bg="#ffffff")
        cid_row.pack(fill="x", pady=(8, 0))
        tk.Label(cid_row, text="ZALO_CHAT_ID:", font=("Segoe UI", 9, "bold"), bg="#ffffff").pack(side="left")
        self.entry_chat_id = tk.Entry(cid_row, font=("Consolas", 10), width=32)
        self.entry_chat_id.pack(side="left", padx=(8, 8))
        tk.Button(
            cid_row,
            text="Lưu Chat ID",
            command=self._save_manual_chat_id,
            bg="#e5e7eb",
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
        ).pack(side="left")

        tk.Label(cid_row, text="   Giờ gửi cuối ngày:", font=("Segoe UI", 9), bg="#ffffff").pack(side="left")
        self.entry_send_time = tk.Entry(cid_row, font=("Consolas", 10), width=7)
        self.entry_send_time.pack(side="left", padx=(6, 6))
        tk.Button(
            cid_row,
            text="Lưu giờ",
            command=self._save_send_time,
            bg="#e5e7eb",
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
        ).pack(side="left")

        # Action Buttons
        btn_frame = tk.Frame(self.root, bg="#f4f6f9")
        btn_frame.pack(fill="x", padx=14, pady=6)

        self.btn_connect = tk.Button(
            btn_frame,
            text="1. Kết nối Zalo (Lấy Chat ID)",
            command=self._on_discover_zalo,
            bg="#2563eb",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=8,
            cursor="hand2",
        )
        self.btn_connect.pack(side="left", padx=(0, 8))

        self.btn_dry = tk.Button(
            btn_frame,
            text="2. Chạy thử & Xem tin",
            command=lambda: self._on_run_pipeline(dry_run=True),
            bg="#0f766e",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=8,
            cursor="hand2",
        )
        self.btn_dry.pack(side="left", padx=(0, 8))

        self.btn_send = tk.Button(
            btn_frame,
            text="3. Săn tin & Gửi Zalo NGAY",
            command=lambda: self._on_run_pipeline(dry_run=False),
            bg="#dc2626",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=8,
            cursor="hand2",
        )
        self.btn_send.pack(side="left", padx=(0, 8))

        self.btn_sched = tk.Button(
            btn_frame,
            text="4. Bật tự động cuối ngày",
            command=self._toggle_scheduler,
            bg="#4b5563",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=8,
            cursor="hand2",
        )
        self.btn_sched.pack(side="left", padx=(0, 8))

        self.btn_bot = tk.Button(
            btn_frame,
            text="5. Bật Bot Chat 2 Chiều",
            command=self._toggle_bot,
            bg="#7c3aed",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=8,
            cursor="hand2",
        )
        self.btn_bot.pack(side="left", padx=(0, 8))

        self.btn_html = tk.Button(
            btn_frame,
            text="Mở báo HTML",
            command=self._open_latest_html,
            bg="#ffffff",
            fg="#111827",
            font=("Segoe UI", 9),
            relief="solid",
            bd=1,
            padx=10,
            pady=7,
            cursor="hand2",
        )
        self.btn_html.pack(side="right")

        # Output log & digest viewer
        log_frame = tk.LabelFrame(
            self.root,
            text=" Nhật ký hoạt động & Nội dung bản tin ",
            font=("Segoe UI", 9, "bold"),
            bg="#ffffff",
            fg="#1f2937",
            padx=8,
            pady=8,
        )
        log_frame.pack(fill="both", expand=True, padx=14, pady=(4, 14))

        self.txt_log = scrolledtext.ScrolledText(
            log_frame,
            font=("Consolas", 10),
            wrap="word",
            bg="#fafafa",
            fg="#111827",
            relief="flat",
        )
        self.txt_log.pack(fill="both", expand=True)

        self._log("Chào mừng bạn đến với Daily News Hunter!")
        self._log("Mẹo: Nếu chưa có ZALO_CHAT_ID, hãy bấm nút [1. Kết nối Zalo (Lấy Chat ID)] rồi nhắn 'hi' cho Bot trên Zalo.")

    def _log(self, message: str) -> None:
        def _append() -> None:
            ts = datetime.now().strftime("%H:%M:%S")
            self.txt_log.insert("end", f"[{ts}] {message}\n")
            self.txt_log.see("end")

        self.root.after(0, _append)

    def _log_raw(self, text: str) -> None:
        def _append() -> None:
            self.txt_log.insert("end", f"\n{text}\n")
            self.txt_log.see("end")

        self.root.after(0, _append)

    def _refresh_status(self) -> None:
        s = load_settings()
        ai_ok = "Đã sẵn sàng (Gemini)" if s.gemini_api_key else ("Đã sẵn sàng (OpenAI)" if s.openai_api_key else "Chưa có API Key")
        bot_ok = "Đã có Token" if s.zalo_bot_token else "Chưa có Token"
        cid_ok = s.zalo_chat_id if s.zalo_chat_id else "Chưa kết nối (bấm nút số 1)"
        sched_txt = f"ĐANG BẬT (gửi lúc {s.send_time})" if self.scheduler_running else f"Đang tắt (mặc định {s.send_time})"

        self.lbl_status.config(
            text=(
                f"• Nhà báo AI: {ai_ok}   |   • Zalo Bot Token: {bot_ok}\n"
                f"• Zalo Chat ID: {cid_ok}   |   • Lịch tự động: {sched_txt}"
            )
        )
        self.entry_chat_id.delete(0, "end")
        self.entry_chat_id.insert(0, s.zalo_chat_id)
        self.entry_send_time.delete(0, "end")
        self.entry_send_time.insert(0, s.send_time)

    def _save_manual_chat_id(self) -> None:
        val = self.entry_chat_id.get().strip()
        save_env_value("ZALO_CHAT_ID", val)
        self._refresh_status()
        self._log(f"Đã lưu ZALO_CHAT_ID = {val or '(trống)'}")

    def _save_send_time(self) -> None:
        val = self.entry_send_time.get().strip()
        try:
            hh, mm = val.split(":")
            assert 0 <= int(hh) <= 23 and 0 <= int(mm) <= 59
        except Exception:
            messagebox.showwarning("Sai định dạng giờ", "Hãy nhập giờ theo dạng HH:MM (ví dụ: 21:00).")
            return
        formatted = f"{int(hh):02d}:{int(mm):02d}"
        save_env_value("SEND_TIME", formatted)
        self._refresh_status()
        self._log(f"Đã lưu giờ gửi bản tin cuối ngày: {formatted}")

    def _set_busy(self, state: bool) -> None:
        self.busy = state
        def _apply() -> None:
            st = "disabled" if state else "normal"
            self.btn_connect.config(state=st)
            self.btn_dry.config(state=st)
            self.btn_send.config(state=st)
        self.root.after(0, _apply)

    def _on_discover_zalo(self) -> None:
        if self.busy:
            return
        self._set_busy(True)

        def _worker() -> None:
            try:
                settings = load_settings()
                self._log("Đang kiểm tra kết nối Zalo Bot...")
                info = fetch_zalo_bot_info(settings.zalo_bot_token)
                bot_name = info.get("name", "Bot")
                bot_user = info.get("username", "")
                self._log(f"Đã kết nối Bot: {bot_name} (@{bot_user})")
                self._log(">>> HÃY MỞ ZALO TRÊN ĐIỆN THOẠI HOẶC PC, NHẮN CHỮ 'hi' CHO BOT NGAY BÂY GIỜ (đang chờ 30 giây)...")

                found_chats: list[dict] = []
                for attempt in range(3):
                    found_chats = fetch_zalo_bot_chat_ids(settings.zalo_bot_token, poll_timeout=10)
                    if found_chats:
                        break
                    self._log(f"Chưa thấy tin nhắn mới (lần {attempt + 1}/3)... vẫn đang chờ...")

                if not found_chats:
                    self._log("Hết 30 giây nhưng chưa nhận được tin nhắn. Hãy nhắn 'hi' (hoặc @tên_bot hi trong nhóm) rồi bấm nút [1] lại nhé.")
                    return

                for c in found_chats:
                    self._log(f"Tìm thấy: chat_id={c['chat_id']} ({c['chat_type']}) | Tên: {c['name']} | Tin: {c['text']!r}")

                chosen_id = found_chats[0]["chat_id"]
                save_env_value("ZALO_CHAT_ID", chosen_id)
                self.root.after(0, self._refresh_status)
                self._log(f"ĐÃ TỰ ĐỘNG LƯU ZALO_CHAT_ID = {chosen_id} vào .env! Giờ bạn có thể bấm nút [3] để gửi tin thử ngay.")
            except Exception as exc:
                self._log(f"[LỖI] {exc}")
            finally:
                self._set_busy(False)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_run_pipeline(self, dry_run: bool) -> None:
        if self.busy:
            return
        self._set_busy(True)

        def _worker() -> None:
            try:
                settings = load_settings()
                if not dry_run and not settings.zalo_chat_id:
                    self._log("[CẢNH BÁO] Chưa có ZALO_CHAT_ID! Hãy bấm nút [1. Kết nối Zalo] trước.")
                    return

                sources = load_sources(settings.sources_path)
                self._log(f"Đang quét đồng thời 21 đầu báo Việt Nam & Thế giới trong {settings.lookback_hours}h qua...")
                clusters = hunt_daily_news(
                    sources=sources,
                    lookback_hours=settings.lookback_hours,
                    max_per_region=max(10, settings.max_articles_to_ai // 2),
                )
                self._log(f"Đã gom được {len(clusters['vietnam'])} cụm tin Việt Nam và {len(clusters['world'])} cụm tin Thế giới.")
                self._log("Nhà báo AI đang phân tích đa nguồn và biên tập bản tin cuối ngày...")

                digest_text = compose_evening_digest(settings, clusters)
                md_path, html_path = save_digest_archive(digest_text, settings.digests_dir, settings.timezone)
                self.latest_html_path = html_path
                self._log(f"Đã lưu bản lưu trữ:\n  - Markdown: {md_path}\n  - Báo HTML: {html_path}")
                self._log_raw("=" * 60 + "\n" + digest_text + "\n" + "=" * 60)

                if not dry_run:
                    parts = send_digest_to_zalo(settings, digest_text)
                    self._log(f"HOÀN TẤT! Đã gửi bản tin về Zalo thành công ({parts} phần).")
            except Exception as exc:
                self._log(f"[LỖI] {exc}")
            finally:
                self._set_busy(False)

        threading.Thread(target=_worker, daemon=True).start()

    def _toggle_scheduler(self) -> None:
        if self.scheduler_running:
            self.scheduler_running = False
            self.btn_sched.config(text="4. Bật tự động cuối ngày", bg="#4b5563")
            self._refresh_status()
            self._log("Đã TẮT lịch gửi tự động.")
            return

        settings = load_settings()
        if not settings.zalo_chat_id:
            messagebox.showwarning("Chưa có ZALO_CHAT_ID", "Hãy kết nối Zalo ở nút [1] trước khi bật lịch tự động!")
            return

        self.scheduler_running = True
        self.btn_sched.config(text="4. ĐANG BẬT LỊCH (Bấm để tắt)", bg="#16a34a")
        self._refresh_status()
        self._log(f"Đã BẬT lịch tự động: Ứng dụng sẽ tự săn tin & gửi Zalo mỗi ngày lúc {settings.send_time} ({settings.timezone}). Hãy giữ cửa sổ này mở (hoặc thu nhỏ xuống thanh taskbar).")

        def _loop() -> None:
            while self.scheduler_running:
                try:
                    s = load_settings()
                    tz = get_tz(s.timezone)
                    hh, mm = [int(x) for x in s.send_time.split(":")]
                    now = datetime.now(tz)
                    today = now.strftime("%Y-%m-%d")
                    if now.hour == hh and now.minute == mm and self.last_sent_date != today and not self.busy:
                        self.last_sent_date = today
                        self._log("Đã tới giờ phát hành cuối ngày! Đang chạy bản tin tự động...")
                        self._on_run_pipeline(dry_run=False)
                except Exception as exc:
                    self._log(f"[Lỗi lịch tự động] {exc}")
                time.sleep(15)

        threading.Thread(target=_loop, daemon=True).start()

    def _toggle_bot(self) -> None:
        if self.bot_stop_event is not None and not self.bot_stop_event.is_set():
            self.bot_stop_event.set()
            self.bot_stop_event = None
            self.btn_bot.config(text="5. Bật Bot Chat 2 Chiều", bg="#7c3aed")
            self._log("Đã TẮT Bot Chat 2 Chiều.")
            return

        settings = load_settings()
        if not settings.zalo_bot_token:
            messagebox.showwarning("Thiếu ZALO_BOT_TOKEN", "Hãy cấu hình ZALO_BOT_TOKEN trước khi bật Bot!")
            return

        stop_evt = threading.Event()
        self.bot_stop_event = stop_evt
        self.btn_bot.config(text="5. BOT ĐANG CHẠY (Bấm tắt)", bg="#16a34a")
        self._log("Đã BẬT Bot Chat 2 Chiều! Hãy nhắn tin vào Zalo cho Bot (ví dụ: 'Lấy cho tôi tin tức thế giới và Việt Nam ngày hôm nay').")

        def _bot_worker() -> None:
            try:
                run_polling_loop(settings, stop_event=stop_evt)
            except Exception as exc:
                self._log(f"[Lỗi Bot 2 Chiều] {exc}")
                self.root.after(0, lambda: self.btn_bot.config(text="5. Bật Bot Chat 2 Chiều", bg="#7c3aed"))

        threading.Thread(target=_bot_worker, daemon=True).start()

    def _open_latest_html(self) -> None:
        settings = load_settings()
        target = self.latest_html_path
        if target is None or not target.exists():
            html_files = sorted(settings.digests_dir.glob("*.html"), reverse=True) if settings.digests_dir.exists() else []
            if html_files:
                target = html_files[0]
        if target and target.exists():
            webbrowser.open(target.as_uri())
        else:
            messagebox.showinfo("Chưa có bản báo nào", "Hãy bấm nút [2. Chạy thử & Xem tin] trước để tạo bản báo đầu tiên.")


def main() -> None:
    root = tk.Tk()
    NewsHunterApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
