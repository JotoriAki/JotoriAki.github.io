#!/usr/bin/env python3
"""Gửi thông báo tới Telegram qua Bot API (chỉ dùng Python Standard Library).

Đọc TELEGRAM_BOT_TOKEN và TELEGRAM_CHAT_ID (hỗ trợ nhiều ID cách nhau bởi dấu phẩy).
Nếu chưa cấu hình biến môi trường, script tự bỏ qua và thoát mã 0 để không làm hỏng CI.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def parse_chat_ids(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def telegram_api_call(token: str, method: str, payload: dict[str, Any], timeout: int = 20) -> dict[str, Any]:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram API {method} lỗi HTTP {exc.code}: {body[:200]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Không thể kết nối Telegram API ({method}): {exc.reason}") from exc

    if not result.get("ok"):
        raise RuntimeError(f"Telegram API {method} trả về lỗi: {result.get('description', 'unknown')}")
    return result


def send_telegram_message(
    token: str,
    chat_ids: list[str],
    text: str,
    disable_preview: bool = True,
) -> int:
    sent = 0
    for chat_id in chat_ids:
        telegram_api_call(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": disable_preview,
            },
        )
        sent += 1
    return sent


def format_sync_summary(
    summary: dict[str, Any],
    site_url: str,
    run_url: str = "",
    commit_url: str = "",
) -> str:
    added = summary.get("added") or []
    removed = summary.get("removed") or []
    updated = summary.get("updated") or []
    total = int(summary.get("total") or 0)
    since = summary.get("since") or "Tất cả"

    lines = [
        "<b>🔄 Portfolio đã đồng bộ dự án mới</b>",
        f"• Tổng dự án đang hiển thị: <b>{total}</b> (từ <code>{html.escape(since)}</code>)",
    ]
    if added:
        names = ", ".join(f"<code>{html.escape(str(n))}</code>" for n in added)
        lines.append(f"• Thêm mới ({len(added)}): {names}")
    if updated:
        names = ", ".join(f"<code>{html.escape(str(n))}</code>" for n in updated)
        lines.append(f"• Cập nhật ({len(updated)}): {names}")
    if removed:
        names = ", ".join(f"<code>{html.escape(str(n))}</code>" for n in removed)
        lines.append(f"• Đã gỡ ({len(removed)}): {names}")

    links = [f'<a href="{html.escape(site_url, quote=True)}">Xem trang web</a>']
    if commit_url:
        links.append(f'<a href="{html.escape(commit_url, quote=True)}">Commit</a>')
    if run_url:
        links.append(f'<a href="{html.escape(run_url, quote=True)}">Actions Log</a>')
    lines.append("🔗 " + " | ".join(links))
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Gửi thông báo tới Telegram Bot.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--text", help="Nội dung tin nhắn HTML.")
    group.add_argument("--env-text", help="Tên biến môi trường chứa nội dung HTML.")
    group.add_argument("--sync-summary", help="Đường dẫn file JSON tóm tắt từ sync_repos.py.")
    parser.add_argument("--only-if-changed", action="store_true", help="Chỉ gửi khi summary.changed == true.")
    parser.add_argument("--site-url", default=os.environ.get("SITE_URL", "https://jotoriaki.github.io/"))
    parser.add_argument("--run-url", default=os.environ.get("RUN_URL", ""))
    parser.add_argument("--commit-url", default=os.environ.get("COMMIT_URL", ""))
    args = parser.parse_args()

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_ids = parse_chat_ids(os.environ.get("TELEGRAM_CHAT_ID"))
    if not token or not chat_ids:
        print("Bỏ qua gửi Telegram: chưa cấu hình TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID.")
        return 0

    if args.sync_summary:
        summary_path = Path(args.sync_summary)
        if not summary_path.exists():
            print(f"Không tìm thấy file summary: {summary_path}", file=sys.stderr)
            return 1
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        if args.only_if_changed and not summary.get("changed"):
            print("Không có thay đổi dự án mới, bỏ qua gửi thông báo Telegram.")
            return 0
        message = format_sync_summary(
            summary=summary,
            site_url=args.site_url,
            run_url=args.run_url,
            commit_url=args.commit_url,
        )
    elif args.env_text:
        message = os.environ.get(args.env_text, "").strip()
        if not message:
            print(f"Biến môi trường {args.env_text} rỗng, bỏ qua gửi Telegram.")
            return 0
    else:
        message = args.text

    sent = send_telegram_message(token, chat_ids, message)
    print(f"Đã gửi thông báo Telegram tới {sent} chat.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
