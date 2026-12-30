#!/usr/bin/env python3
"""Đồng bộ tự động danh sách repository công khai từ GitHub API sang index.md và _data/repos.json.

Không cần cài thêm thư viện ngoài (chỉ dùng Python Standard Library).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GITHUB_API_BASE = "https://api.github.com"


def github_get_json(url: str, token: str | None = None) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "jotoriaki-portfolio-sync",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API lỗi HTTP {exc.code} cho {url}: {body[:300]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Không thể kết nối GitHub API ({url}): {exc.reason}") from exc


def fetch_all_repos(username: str, token: str | None = None) -> list[dict[str, Any]]:
    repos: list[dict[str, Any]] = []
    page = 1
    while True:
        query = urllib.parse.urlencode(
            {
                "type": "owner",
                "sort": "created",
                "direction": "desc",
                "per_page": 100,
                "page": page,
            }
        )
        url = f"{GITHUB_API_BASE}/users/{urllib.parse.quote(username)}/repos?{query}"
        batch = github_get_json(url, token=token)
        if not isinstance(batch, list) or not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return repos


def parse_iso_date(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def normalize_repos(
    raw_repos: list[dict[str, Any]],
    username: str,
    since: str | None = None,
    include_forks: bool = False,
    include_archived: bool = False,
    include_meta: bool = False,
    sort_by: str = "created",
) -> list[dict[str, Any]]:
    since_dt: datetime | None = None
    if since:
        since_dt = datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=timezone.utc)

    excluded_names = {username.lower(), f"{username.lower()}.github.io"}
    cleaned: list[dict[str, Any]] = []

    for repo in raw_repos:
        if repo.get("private"):
            continue
        if not include_forks and repo.get("fork"):
            continue
        if not include_archived and repo.get("archived"):
            continue
        if not include_meta and str(repo.get("name", "")).lower() in excluded_names:
            continue

        created_at = repo.get("created_at") or ""
        if since_dt and created_at:
            if parse_iso_date(created_at) < since_dt:
                continue

        cleaned.append(
            {
                "name": repo.get("name", ""),
                "full_name": repo.get("full_name", ""),
                "html_url": repo.get("html_url", ""),
                "homepage": (repo.get("homepage") or "").strip(),
                "description": (repo.get("description") or "").strip(),
                "language": repo.get("language") or "",
                "topics": sorted(repo.get("topics") or []),
                "stargazers_count": int(repo.get("stargazers_count") or 0),
                "forks_count": int(repo.get("forks_count") or 0),
                "created_at": created_at,
                "pushed_at": repo.get("pushed_at") or "",
                "updated_at": repo.get("updated_at") or "",
            }
        )

    if sort_by == "stars":
        cleaned.sort(key=lambda r: (r["stargazers_count"], r["created_at"]), reverse=True)
    elif sort_by == "updated":
        cleaned.sort(key=lambda r: r["pushed_at"] or r["updated_at"], reverse=True)
    else:
        cleaned.sort(key=lambda r: r["created_at"], reverse=True)

    return cleaned


def format_date_vn(iso_str: str) -> str:
    if not iso_str:
        return "—"
    dt = parse_iso_date(iso_str)
    return dt.strftime("%d/%m/%Y")


def build_json_ld(username: str, repos: list[dict[str, Any]]) -> str:
    items = []
    for idx, repo in enumerate(repos, start=1):
        entry: dict[str, Any] = {
            "@type": "ListItem",
            "position": idx,
            "item": {
                "@type": "SoftwareSourceCode",
                "name": repo["name"],
                "codeRepository": repo["html_url"],
                "author": {
                    "@type": "Person",
                    "name": "Thiên Tân",
                    "alternateName": username,
                    "url": f"https://github.com/{username}",
                },
            },
        }
        if repo["description"]:
            entry["item"]["description"] = repo["description"]
        if repo["language"]:
            entry["item"]["programmingLanguage"] = repo["language"]
        if repo["created_at"]:
            entry["item"]["dateCreated"] = repo["created_at"][:10]
        items.append(entry)

    payload = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": f"Dự án mã nguồn mở của {username}",
        "numberOfItems": len(repos),
        "itemListElement": items,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).replace("</", "<\\/")


def render_index_md(
    username: str,
    repos: list[dict[str, Any]],
    synced_at_utc: str,
) -> str:
    lines: list[str] = [
        "---",
        "layout: default",
        f'title: "Dự án mã nguồn mở của Thiên Tân ({username})"',
        f'description: "Danh sách {len(repos)} dự án mã nguồn mở mới nhất của Thiên Tân (@{username}) trên GitHub, được cập nhật tự động."',
        "---",
        "",
        '<section aria-labelledby="projects-heading">',
        '  <div class="meta-bar">',
        f'    <h2 id="projects-heading" style="margin:0;">Danh sách dự án ({len(repos)})</h2>',
        f"    <span>Đồng bộ lần cuối: {html.escape(synced_at_utc)}</span>",
        "  </div>",
    ]

    if not repos:
        lines.extend(
            [
                "  <p>Chưa có dự án công khai nào khớp bộ lọc hiện tại.</p>",
                "</section>",
                "",
            ]
        )
        return "\n".join(lines)

    lines.append('  <div class="repo-grid">')

    for repo in repos:
        name = html.escape(repo["name"])
        repo_url = html.escape(repo["html_url"])
        desc = html.escape(
            repo["description"]
            if repo["description"]
            else "Dự án mã nguồn mở trên GitHub — xem chi tiết mã nguồn và tài liệu trong kho lưu trữ."
        )
        language = html.escape(repo["language"]) if repo["language"] else ""
        created_vn = html.escape(format_date_vn(repo["created_at"]))
        stars = repo["stargazers_count"]
        forks = repo["forks_count"]
        homepage = repo["homepage"]

        lines.append('    <article class="repo-card">')
        lines.append("      <div>")
        lines.append(
            f'        <h3 class="repo-title"><a href="{repo_url}" target="_blank" rel="noopener noreferrer">{name}</a></h3>'
        )
        lines.append(f'        <p class="repo-desc">{desc}</p>')

        if repo["topics"]:
            lines.append('        <div class="repo-topics">')
            for topic in repo["topics"][:6]:
                lines.append(f'          <span class="topic">#{html.escape(topic)}</span>')
            lines.append("        </div>")

        lines.append("      </div>")
        lines.append('      <div class="repo-footer">')
        if language:
            lines.append(f'        <span class="badge">{language}</span>')
        lines.append(f'        <span title="Stars">&#9733; {stars}</span>')
        if forks > 0:
            lines.append(f'        <span title="Forks">Forks: {forks}</span>')
        lines.append(f'        <span title="Ngày tạo">Tạo: {created_vn}</span>')
        if homepage and homepage.startswith(("http://", "https://")):
            safe_home = html.escape(homepage)
            lines.append(
                f'        <a href="{safe_home}" target="_blank" rel="noopener noreferrer">Demo &rarr;</a>'
            )
        lines.append("      </div>")
        lines.append("    </article>")

    lines.extend(
        [
            "  </div>",
            "</section>",
            "",
            '<script type="application/ld+json">',
            build_json_ld(username, repos),
            "</script>",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Quét các dự án GitHub công khai và tự động cập nhật index.md cho Jekyll."
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("GITHUB_USERNAME", "JotoriAki"),
        help="GitHub username cần quét (mặc định: JotoriAki).",
    )
    parser.add_argument(
        "--since",
        default=os.environ.get("REPOS_SINCE", "2026-12-30"),
        help="Chỉ lấy các repo được tạo từ ngày YYYY-MM-DD trở đi (mặc định: 2026-12-30; truyền chuỗi rỗng để lấy tất cả).",
    )
    parser.add_argument(
        "--sort",
        choices=("created", "updated", "stars"),
        default="created",
        help="Tiêu chí sắp xếp dự án (mặc định: created - mới nhất lên đầu).",
    )
    parser.add_argument(
        "--include-forks",
        action="store_true",
        help="Bao gồm cả các repo fork.",
    )
    parser.add_argument(
        "--include-archived",
        action="store_true",
        help="Bao gồm cả các repo đã lưu trữ (archived).",
    )
    parser.add_argument(
        "--include-meta",
        action="store_true",
        help="Bao gồm cả repo cấu hình hồ sơ (<user> và <user>.github.io).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Luôn ghi lại index.md kể cả khi dữ liệu repo không thay đổi.",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent.parent
    data_dir = project_root / "_data"
    data_file = data_dir / "repos.json"
    index_file = project_root / "index.md"

    token = os.environ.get("GITHUB_TOKEN") or None
    raw_repos = fetch_all_repos(args.username, token=token)
    repos = normalize_repos(
        raw_repos=raw_repos,
        username=args.username,
        since=args.since,
        include_forks=args.include_forks,
        include_archived=args.include_archived,
        include_meta=args.include_meta,
        sort_by=args.sort,
    )

    new_json = json.dumps(repos, ensure_ascii=False, indent=2) + "\n"
    old_json = data_file.read_text(encoding="utf-8") if data_file.exists() else None

    if not args.force and old_json == new_json and index_file.exists():
        print(f"Không có thay đổi mới ({len(repos)} dự án). Giữ nguyên index.md.")
        return 0

    data_dir.mkdir(parents=True, exist_ok=True)
    data_file.write_text(new_json, encoding="utf-8")

    synced_at = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
    index_content = render_index_md(
        username=args.username,
        repos=repos,
        synced_at_utc=synced_at,
    )
    index_file.write_text(index_content, encoding="utf-8")

    print(f"Đã cập nhật thành công {len(repos)} dự án của @{args.username} vào index.md và _data/repos.json.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
