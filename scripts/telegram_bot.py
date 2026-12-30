#!/usr/bin/env python3
"""Bot Telegram tương tác 2 chiều quản lý portfolio GitHub Pages (long polling).

Không cần cài thư viện ngoài (chỉ dùng Python Standard Library).
Chạy bên trong thư mục repository đã clone và đã cấu hình quyền git push:

    python3 scripts/telegram_bot.py
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

# Cho phép import các module anh em khi chạy trực tiếp `python3 scripts/telegram_bot.py`
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from sync_repos import (  # noqa: E402
    fetch_all_repos,
    load_portfolio_config,
    save_portfolio_config,
    sync_portfolio,
)
from telegram_notify import parse_chat_ids, telegram_api_call  # noqa: E402

PROJECT_ROOT = SCRIPT_DIR.parent
DATA_DIR = PROJECT_ROOT / "_data"
CONFIG_JSON = DATA_DIR / "portfolio_config.json"
REPOS_JSON = DATA_DIR / "repos.json"
JEKYLL_CONFIG = PROJECT_ROOT / "_config.yml"

REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

BOT_COMMANDS = [
    {"command": "status", "description": "Kiểm tra trạng thái web, sitemap & Actions"},
    {"command": "sync", "description": "Quét GitHub và cập nhật web ngay lập tức"},
    {"command": "list", "description": "Liệt kê dự án đang hiện, ghim & ẩn"},
    {"command": "hide", "description": "Ẩn một dự án: /hide <repo>"},
    {"command": "show", "description": "Hiện lại dự án: /show <repo>"},
    {"command": "pin", "description": "Ghim dự án lên đầu: /pin <repo>"},
    {"command": "unpin", "description": "Bỏ ghim dự án: /unpin <repo>"},
    {"command": "since", "description": "Xem/đổi mốc ngày lọc: /since YYYY-MM-DD|all"},
    {"command": "title", "description": "Đổi tiêu đề trang: /title <text>"},
    {"command": "desc", "description": "Đổi mô tả SEO: /desc <text>"},
    {"command": "config", "description": "Xem cấu hình portfolio hiện tại"},
    {"command": "help", "description": "Xem hướng dẫn sử dụng bot"},
]


def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def run_git(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def git_pull_latest() -> None:
    res = run_git(["pull", "--rebase", "--autostash", "origin", "main"])
    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip()[:300]
        raise RuntimeError(f"git pull thất bại: {detail}")


def git_commit_and_push(files: list[str], message: str) -> str:
    status = run_git(["status", "--porcelain", "--", *files])
    if not status.stdout.strip():
        return ""
    add_res = run_git(["add", "--", *files])
    if add_res.returncode != 0:
        raise RuntimeError(f"git add thất bại: {(add_res.stderr or add_res.stdout).strip()[:300]}")
    commit_res = run_git(["commit", "-m", message])
    if commit_res.returncode != 0:
        raise RuntimeError(f"git commit thất bại: {(commit_res.stderr or commit_res.stdout).strip()[:300]}")
    push_res = run_git(["push", "origin", "main"])
    if push_res.returncode != 0:
        raise RuntimeError(f"git push thất bại: {(push_res.stderr or push_res.stdout).strip()[:300]}")
    sha_res = run_git(["rev-parse", "--short", "HEAD"])
    return sha_res.stdout.strip()


def update_yaml_scalar(config_path: Path, key: str, value: str) -> None:
    lines = config_path.read_text(encoding="utf-8").splitlines()
    encoded = json.dumps(value, ensure_ascii=False)
    pattern = re.compile(rf"^{re.escape(key)}\s*:")
    updated = False
    new_lines: list[str] = []
    for line in lines:
        if not updated and pattern.match(line):
            new_lines.append(f"{key}: {encoded}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.append(f"{key}: {encoded}")
    config_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def read_yaml_scalar(config_path: Path, key: str) -> str:
    if not config_path.exists():
        return ""
    pattern = re.compile(rf"^{re.escape(key)}\s*:\s*(.*)$")
    for line in config_path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line)
        if match:
            raw = match.group(1).strip()
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] == '"':
                try:
                    return str(json.loads(raw))
                except json.JSONDecodeError:
                    return raw[1:-1]
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] == "'":
                return raw[1:-1]
            return raw
    return ""


def http_check(url: str) -> tuple[bool, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "jotoriaki-telegram-bot"})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return (200 <= resp.status < 400), f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        return False, f"Lỗi: {exc.reason}"


def fetch_recent_runs(github_repo: str, github_token: str | None) -> list[dict[str, Any]]:
    url = f"https://api.github.com/repos/{github_repo}/actions/runs?per_page=3"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "jotoriaki-telegram-bot",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return list(data.get("workflow_runs") or [])


def validate_repo_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned or not REPO_NAME_RE.match(cleaned) or len(cleaned) > 100:
        raise ValueError("Tên repository không hợp lệ (chỉ gồm chữ, số, `.`, `_`, `-`).")
    return cleaned


def resolve_canonical_repo_name(target: str, username: str, github_token: str | None) -> str:
    target_lower = target.lower()
    if REPOS_JSON.exists():
        try:
            for item in json.loads(REPOS_JSON.read_text(encoding="utf-8")):
                if str(item.get("name", "")).lower() == target_lower:
                    return str(item["name"])
        except json.JSONDecodeError:
            pass
    try:
        for item in fetch_all_repos(username, token=github_token):
            if str(item.get("name", "")).lower() == target_lower:
                return str(item["name"])
    except RuntimeError:
        pass
    return target


def format_help() -> str:
    return (
        "<b>🤖 Bot quản lý Portfolio JotoriAki</b>\n\n"
        "• <code>/status</code> — Kiểm tra web, sitemap &amp; GitHub Actions\n"
        "• <code>/sync</code> — Quét GitHub và cập nhật web ngay\n"
        "• <code>/list</code> — Xem danh sách dự án (đang hiện, ghim, ẩn)\n"
        "• <code>/hide &lt;repo&gt;</code> — Ẩn dự án khỏi trang web\n"
        "• <code>/show &lt;repo&gt;</code> — Hiện lại dự án đã ẩn\n"
        "• <code>/pin &lt;repo&gt;</code> — Ghim dự án lên đầu trang\n"
        "• <code>/unpin &lt;repo&gt;</code> — Bỏ ghim dự án\n"
        "• <code>/since [YYYY-MM-DD|all]</code> — Xem/đổi mốc ngày lọc repo\n"
        "• <code>/title &lt;text&gt;</code> — Cập nhật tiêu đề site trong <code>_config.yml</code>\n"
        "• <code>/desc &lt;text&gt;</code> — Cập nhật mô tả SEO trong <code>_config.yml</code>\n"
        "• <code>/config</code> — Xem toàn bộ cấu hình hiện tại"
    )


def handle_command(
    text: str,
    site_url: str,
    github_repo: str,
    github_token: str | None,
) -> str:
    parts = text.strip().split(maxsplit=1)
    if not parts:
        return format_help()
    cmd = parts[0].split("@", 1)[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("/start", "/help"):
        return format_help()

    if cmd == "/status":
        base = site_url.rstrip("/")
        checks = [
            ("Trang chủ", f"{base}/"),
            ("Sitemap", f"{base}/sitemap.xml"),
            ("Robots", f"{base}/robots.txt"),
            ("Feed", f"{base}/feed.xml"),
        ]
        lines = ["<b>📡 Trạng thái Portfolio</b>"]
        for label, url in checks:
            ok, detail = http_check(url)
            icon = "✅" if ok else "❌"
            lines.append(f"{icon} {label}: <code>{html.escape(detail)}</code>")

        repo_count = 0
        if REPOS_JSON.exists():
            try:
                repo_count = len(json.loads(REPOS_JSON.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                repo_count = 0
        config = load_portfolio_config(CONFIG_JSON)
        since_label = config.get("since") or "Tất cả"
        lines.append(f"\n📦 Dự án đang hiển thị: <b>{repo_count}</b> (từ <code>{html.escape(since_label)}</code>)")

        try:
            runs = fetch_recent_runs(github_repo, github_token)
            if runs:
                lines.append("\n<b>⚙️ GitHub Actions gần nhất:</b>")
                for run in runs:
                    status = run.get("status", "")
                    conclusion = run.get("conclusion") or status
                    icon = "✅" if conclusion == "success" else ("❌" if conclusion == "failure" else "⏳")
                    name = html.escape(str(run.get("name", "workflow")))
                    run_url = html.escape(str(run.get("html_url", "")), quote=True)
                    lines.append(f'{icon} <a href="{run_url}">{name}</a>: <code>{html.escape(conclusion)}</code>')
        except Exception as exc:  # noqa: BLE001
            lines.append(f"\n⚠️ Không lấy được Actions runs: <code>{html.escape(str(exc)[:120])}</code>")

        return "\n".join(lines)

    if cmd == "/config":
        config = load_portfolio_config(CONFIG_JSON)
        title = read_yaml_scalar(JEKYLL_CONFIG, "title")
        desc = read_yaml_scalar(JEKYLL_CONFIG, "description")
        pinned = ", ".join(f"<code>{html.escape(r)}</code>" for r in config["pinned_repos"]) or "Trống"
        hidden = ", ".join(f"<code>{html.escape(r)}</code>" for r in config["hidden_repos"]) or "Trống"
        since_label = config.get("since") or "Tất cả"
        return (
            "<b>⚙️ Cấu hình hiện tại</b>\n"
            f"• Username: <code>{html.escape(str(config['username']))}</code>\n"
            f"• Mốc ngày (<code>since</code>): <code>{html.escape(since_label)}</code>\n"
            f"• Sắp xếp: <code>{html.escape(str(config['sort']))}</code>\n"
            f"• Ghim: {pinned}\n"
            f"• Ẩn: {hidden}\n"
            f"• Tiêu đề: {html.escape(title)}\n"
            f"• Mô tả SEO: {html.escape(desc)}"
        )

    if cmd == "/list":
        config = load_portfolio_config(CONFIG_JSON)
        repos = []
        if REPOS_JSON.exists():
            try:
                repos = json.loads(REPOS_JSON.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                repos = []
        lines = [f"<b>📚 Dự án đang hiển thị ({len(repos)})</b>"]
        if repos:
            for r in repos:
                pin = "📌 " if r.get("pinned") else "• "
                lang = f" [{r['language']}]" if r.get("language") else ""
                stars = r.get("stargazers_count", 0)
                url = html.escape(str(r.get("html_url", "")), quote=True)
                name = html.escape(str(r.get("name", "")))
                lines.append(f'{pin}<a href="{url}">{name}</a>{html.escape(lang)} — ★ {stars}')
        else:
            lines.append("<i>Chưa có dự án nào.</i>")

        if config["hidden_repos"]:
            hidden = ", ".join(f"<code>{html.escape(r)}</code>" for r in config["hidden_repos"])
            lines.append(f"\n🙈 <b>Đang ẩn:</b> {hidden}")
        if config["pinned_repos"]:
            pinned = ", ".join(f"<code>{html.escape(r)}</code>" for r in config["pinned_repos"])
            lines.append(f"📌 <b>Đang ghim:</b> {pinned}")
        return "\n".join(lines)

    if cmd == "/sync":
        git_pull_latest()
        summary = sync_portfolio(PROJECT_ROOT, token=github_token)
        if not summary["wrote_files"]:
            return (
                f"✅ Không có thay đổi mới (<b>{summary['total']}</b> dự án đang hiển thị).\n"
                f"Mốc lọc: <code>{html.escape(summary['since'] or 'Tất cả')}</code>"
            )
        sha = git_commit_and_push(["index.md", "_data/repos.json"], "chore(bot): sync GitHub projects")
        parts_msg = [f"🔄 Đã đồng bộ &amp; đẩy lên GitHub (<code>{html.escape(sha)}</code>)"]
        parts_msg.append(f"• Tổng dự án: <b>{summary['total']}</b>")
        if summary["added"]:
            parts_msg.append("• Thêm: " + ", ".join(f"<code>{html.escape(n)}</code>" for n in summary["added"]))
        if summary["updated"]:
            parts_msg.append("• Cập nhật: " + ", ".join(f"<code>{html.escape(n)}</code>" for n in summary["updated"]))
        if summary["removed"]:
            parts_msg.append("• Gỡ: " + ", ".join(f"<code>{html.escape(n)}</code>" for n in summary["removed"]))
        parts_msg.append(f'🔗 <a href="{html.escape(site_url, quote=True)}">Mở trang web</a> (GitHub Pages sẽ tự build sau ~1 phút)')
        return "\n".join(parts_msg)

    if cmd in ("/hide", "/show", "/pin", "/unpin"):
        if not arg:
            return f"Cú pháp: <code>{cmd} &lt;tên-repo&gt;</code>"
        repo_name = validate_repo_name(arg)
        git_pull_latest()
        config = load_portfolio_config(CONFIG_JSON)
        canonical = resolve_canonical_repo_name(repo_name, str(config["username"]), github_token)
        key = canonical.lower()

        if cmd == "/hide":
            if key not in {r.lower() for r in config["hidden_repos"]}:
                config["hidden_repos"].append(canonical)
            config["pinned_repos"] = [r for r in config["pinned_repos"] if r.lower() != key]
            action_msg = f"🙈 Đã ẩn <code>{html.escape(canonical)}</code>"
            commit_msg = f"chore(bot): hide {canonical}"
        elif cmd == "/show":
            before = len(config["hidden_repos"])
            config["hidden_repos"] = [r for r in config["hidden_repos"] if r.lower() != key]
            if len(config["hidden_repos"]) == before:
                return f"ℹ️ <code>{html.escape(canonical)}</code> không nằm trong danh sách ẩn."
            action_msg = f"👁️ Đã hiện lại <code>{html.escape(canonical)}</code>"
            commit_msg = f"chore(bot): show {canonical}"
        elif cmd == "/pin":
            if key not in {r.lower() for r in config["pinned_repos"]}:
                config["pinned_repos"].append(canonical)
            config["hidden_repos"] = [r for r in config["hidden_repos"] if r.lower() != key]
            action_msg = f"📌 Đã ghim <code>{html.escape(canonical)}</code> lên đầu"
            commit_msg = f"chore(bot): pin {canonical}"
        else:  # /unpin
            before = len(config["pinned_repos"])
            config["pinned_repos"] = [r for r in config["pinned_repos"] if r.lower() != key]
            if len(config["pinned_repos"]) == before:
                return f"ℹ️ <code>{html.escape(canonical)}</code> hiện chưa được ghim."
            action_msg = f"📍 Đã bỏ ghim <code>{html.escape(canonical)}</code>"
            commit_msg = f"chore(bot): unpin {canonical}"

        save_portfolio_config(CONFIG_JSON, config)
        summary = sync_portfolio(PROJECT_ROOT, force=True, token=github_token)
        sha = git_commit_and_push(
            ["_data/portfolio_config.json", "_data/repos.json", "index.md"],
            commit_msg,
        )
        return (
            f"{action_msg} &amp; đã cập nhật (<code>{html.escape(sha)}</code>).\n"
            f"• Tổng dự án đang hiển thị: <b>{summary['total']}</b>"
        )

    if cmd == "/since":
        config = load_portfolio_config(CONFIG_JSON)
        if not arg:
            current = config.get("since") or "Tất cả"
            return (
                f"📅 Mốc ngày lọc hiện tại: <code>{html.escape(current)}</code>\n"
                "Đổi bằng: <code>/since YYYY-MM-DD</code> hoặc <code>/since all</code>"
            )
        if arg.lower() in ("all", "none", "off"):
            new_since = ""
            label = "Tất cả"
        else:
            if not DATE_RE.match(arg):
                return "Sai định dạng ngày. Dùng <code>/since YYYY-MM-DD</code> hoặc <code>/since all</code>."
            datetime.strptime(arg, "%Y-%m-%d")
            new_since = arg
            label = arg

        git_pull_latest()
        config = load_portfolio_config(CONFIG_JSON)
        config["since"] = new_since
        save_portfolio_config(CONFIG_JSON, config)
        summary = sync_portfolio(PROJECT_ROOT, force=True, token=github_token)
        sha = git_commit_and_push(
            ["_data/portfolio_config.json", "_data/repos.json", "index.md"],
            f"chore(bot): set since filter to {label}",
        )
        return (
            f"📅 Đã đổi mốc ngày sang <code>{html.escape(label)}</code> (<code>{html.escape(sha)}</code>).\n"
            f"• Tổng dự án đang hiển thị: <b>{summary['total']}</b>"
        )

    if cmd in ("/title", "/desc"):
        yaml_key = "title" if cmd == "/title" else "description"
        max_len = 200 if cmd == "/title" else 500
        if not arg:
            current = read_yaml_scalar(JEKYLL_CONFIG, yaml_key)
            return f"Giá trị <code>{yaml_key}</code> hiện tại:\n{html.escape(current)}\n\nĐổi bằng: <code>{cmd} &lt;nội dung mới&gt;</code>"
        if len(arg) > max_len:
            return f"Nội dung quá dài (tối đa {max_len} ký tự)."
        git_pull_latest()
        update_yaml_scalar(JEKYLL_CONFIG, yaml_key, arg)
        sha = git_commit_and_push(["_config.yml"], f"chore(bot): update site {yaml_key}")
        return (
            f"✅ Đã cập nhật <code>{yaml_key}</code> trong <code>_config.yml</code> (<code>{html.escape(sha)}</code>):\n"
            f"{html.escape(arg)}"
        )

    return "Lệnh không hợp lệ. Gõ /help để xem danh sách lệnh."


def main() -> int:
    load_dotenv(PROJECT_ROOT / ".env")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    allowed_chat_ids = set(parse_chat_ids(os.environ.get("TELEGRAM_CHAT_ID")))
    site_url = os.environ.get("SITE_URL", "https://jotoriaki.github.io/").strip()
    github_repo = os.environ.get("GITHUB_REPO", "JotoriAki/JotoriAki.github.io").strip()
    github_token = os.environ.get("GITHUB_TOKEN", "").strip() or None
    poll_timeout = int(os.environ.get("POLL_TIMEOUT", "30"))

    if not token or not allowed_chat_ids:
        print(
            "Thiếu biến môi trường TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID.\n"
            "Hãy tạo file .env từ .env.example hoặc export biến môi trường rồi chạy lại.",
            file=sys.stderr,
        )
        return 1

    try:
        telegram_api_call(token, "setMyCommands", {"commands": BOT_COMMANDS})
    except Exception as exc:  # noqa: BLE001
        print(f"Cảnh báo: không đăng ký được menu lệnh Telegram: {exc}", file=sys.stderr)

    print(f"Bot đang chạy (long polling) cho repo {github_repo} — chỉ chấp nhận {len(allowed_chat_ids)} chat ID.")

    offset = 0
    while True:
        try:
            response = telegram_api_call(
                token,
                "getUpdates",
                {
                    "offset": offset,
                    "timeout": poll_timeout,
                    "allowed_updates": ["message"],
                },
                timeout=poll_timeout + 15,
            )
            updates = response.get("result") or []
            for update in updates:
                offset = max(offset, int(update["update_id"]) + 1)
                message = update.get("message") or {}
                chat_id = str((message.get("chat") or {}).get("id", ""))
                text = str(message.get("text") or "").strip()
                if not chat_id or not text:
                    continue
                if chat_id not in allowed_chat_ids:
                    print(f"Từ chối tin nhắn từ chat_id không được phép: {chat_id}", file=sys.stderr)
                    continue
                if not text.startswith("/"):
                    continue
                try:
                    reply = handle_command(text, site_url, github_repo, github_token)
                except Exception as exc:  # noqa: BLE001
                    reply = f"❌ Lỗi khi thực hiện lệnh: <code>{html.escape(str(exc)[:400])}</code>"
                try:
                    telegram_api_call(
                        token,
                        "sendMessage",
                        {
                            "chat_id": chat_id,
                            "text": reply,
                            "parse_mode": "HTML",
                            "disable_web_page_preview": True,
                        },
                    )
                except Exception as exc:  # noqa: BLE001
                    print(f"Không gửi được phản hồi Telegram: {exc}", file=sys.stderr)
        except KeyboardInterrupt:
            print("\nĐã dừng bot Telegram.")
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"Lỗi polling: {exc}. Thử lại sau 5 giây...", file=sys.stderr)
            time.sleep(5)


if __name__ == "__main__":
    sys.exit(main())
