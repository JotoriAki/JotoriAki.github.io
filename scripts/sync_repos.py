#!/usr/bin/env python3
"""Đồng bộ tự động dữ liệu sản phẩm từ GitHub API vào _data/repos.json và khối
<!-- PORTFOLIO_PROJECTS:START --> ... <!-- PORTFOLIO_PROJECTS:END --> trong index.md.

Đọc cấu hình mặc định từ _data/portfolio_config.json và mô tả chọn lọc từ _data/highlights.json.
Giữ nguyên toàn bộ phần giao diện giới thiệu, năng lực và liên hệ trong index.md.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GITHUB_API_BASE = "https://api.github.com"

PROJECTS_START_MARKER = "<!-- PORTFOLIO_PROJECTS:START -->"
PROJECTS_END_MARKER = "<!-- PORTFOLIO_PROJECTS:END -->"
MARKERS_RE = re.compile(
    rf"{re.escape(PROJECTS_START_MARKER)}.*?{re.escape(PROJECTS_END_MARKER)}",
    re.DOTALL,
)

DEFAULT_PORTFOLIO_CONFIG: dict[str, Any] = {
    "username": "JotoriAki",
    "since": "2026-12-30",
    "sort": "created",
    "pinned_repos": [],
    "hidden_repos": [],
}


def load_portfolio_config(config_path: Path) -> dict[str, Any]:
    config = dict(DEFAULT_PORTFOLIO_CONFIG)
    if config_path.exists():
        loaded = json.loads(config_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            config.update(loaded)
    config["pinned_repos"] = [str(r).strip() for r in (config.get("pinned_repos") or []) if str(r).strip()]
    config["hidden_repos"] = [str(r).strip() for r in (config.get("hidden_repos") or []) if str(r).strip()]
    return config


def save_portfolio_config(config_path: Path, config: dict[str, Any]) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_highlights(highlights_path: Path) -> dict[str, dict[str, Any]]:
    if not highlights_path.exists():
        return {}
    try:
        data = json.loads(highlights_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k).lower(): v for k, v in data.items() if isinstance(v, dict)}
    except json.JSONDecodeError:
        pass
    return {}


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
    pinned_repos: list[str] | None = None,
    hidden_repos: list[str] | None = None,
) -> list[dict[str, Any]]:
    since_dt: datetime | None = None
    if since:
        since_dt = datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=timezone.utc)

    excluded_names = {username.lower(), f"{username.lower()}.github.io"}
    hidden_lower = {name.lower() for name in (hidden_repos or [])}
    pinned_order = {name.lower(): idx for idx, name in enumerate(pinned_repos or [])}
    cleaned: list[dict[str, Any]] = []

    for repo in raw_repos:
        if repo.get("private"):
            continue
        if not include_forks and repo.get("fork"):
            continue
        if not include_archived and repo.get("archived"):
            continue
        repo_name = str(repo.get("name", ""))
        repo_key = repo_name.lower()
        if not include_meta and repo_key in excluded_names:
            continue
        if repo_key in hidden_lower:
            continue

        created_at = repo.get("created_at") or ""
        if since_dt and created_at:
            if parse_iso_date(created_at) < since_dt:
                continue

        cleaned.append(
            {
                "name": repo_name,
                "full_name": repo.get("full_name", ""),
                "html_url": repo.get("html_url", ""),
                "homepage": (repo.get("homepage") or "").strip(),
                "description": (repo.get("description") or "").strip(),
                "language": repo.get("language") or "",
                "topics": sorted(repo.get("topics") or []),
                "stargazers_count": int(repo.get("stargazers_count") or 0),
                "forks_count": int(repo.get("forks_count") or 0),
                "pinned": repo_key in pinned_order,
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

    # Đưa các repo được ghim lên đầu theo đúng thứ tự trong pinned_repos
    if pinned_order:
        cleaned.sort(key=lambda r: (0, pinned_order[r["name"].lower()]) if r["pinned"] else (1, 0))

    return cleaned


def diff_repos(old_repos: list[dict[str, Any]], new_repos: list[dict[str, Any]]) -> dict[str, Any]:
    old_map = {r["name"].lower(): r for r in old_repos if isinstance(r, dict) and r.get("name")}
    new_map = {r["name"].lower(): r for r in new_repos if isinstance(r, dict) and r.get("name")}

    added = [r["name"] for key, r in new_map.items() if key not in old_map]
    removed = [r["name"] for key, r in old_map.items() if key not in new_map]
    updated = [
        r["name"]
        for key, r in new_map.items()
        if key in old_map and old_map[key] != r
    ]
    return {
        "changed": old_repos != new_repos,
        "total": len(new_repos),
        "added": added,
        "removed": removed,
        "updated": updated,
        "repos": [r["name"] for r in new_repos],
    }


def build_json_ld(username: str, repos: list[dict[str, Any]], highlights: dict[str, dict[str, Any]]) -> str:
    items = []
    for idx, repo in enumerate(repos, start=1):
        meta = highlights.get(repo["name"].lower(), {})
        display_name = str(meta.get("display_name") or repo["name"])
        summary = str(meta.get("summary") or repo["description"] or "").strip()
        entry: dict[str, Any] = {
            "@type": "ListItem",
            "position": idx,
            "item": {
                "@type": "SoftwareSourceCode",
                "name": display_name,
                "codeRepository": repo["html_url"],
                "author": {
                    "@type": "Person",
                    "name": "Thiên Tân",
                    "alternateName": username,
                    "url": f"https://github.com/{username}",
                },
            },
        }
        if summary:
            entry["item"]["description"] = summary
        if repo["language"]:
            entry["item"]["programmingLanguage"] = repo["language"]
        if repo["created_at"]:
            entry["item"]["dateCreated"] = repo["created_at"][:10]
        items.append(entry)

    payload = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": "Sản phẩm chọn lọc của Thiên Tân",
        "numberOfItems": len(repos),
        "itemListElement": items,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).replace("</", "<\\/")


def _render_spotlight_card(repo: dict[str, Any], meta: dict[str, Any]) -> list[str]:
    display_name = html.escape(str(meta.get("display_name") or repo["name"]))
    category = html.escape(str(meta.get("category") or (repo["language"] or "Software Product")))
    summary = html.escape(
        str(
            meta.get("summary")
            or repo["description"]
            or "Sản phẩm phần mềm được thiết kế gọn nhẹ, chú trọng hiệu năng và khả năng vận hành bền vững."
        )
    )
    repo_url = html.escape(repo["html_url"], quote=True)
    homepage = repo["homepage"]
    stack = [str(s) for s in (meta.get("stack") or []) if str(s).strip()]
    if not stack:
        if repo["language"]:
            stack.append(repo["language"])
        stack.extend(t.replace("-", " ").title() for t in repo["topics"][:3])
    highlights_list = [str(item) for item in (meta.get("highlights") or []) if str(item).strip()]

    lines: list[str] = [
        '<article class="spotlight-card reveal">',
        '  <div class="spotlight-main">',
        '    <div class="spotlight-eyebrow">',
        '      <span class="badge-featured">Sản phẩm nổi bật</span>',
        f"      <span>{category}</span>",
        "    </div>",
        f'    <h3 class="spotlight-title">{display_name}</h3>',
        f'    <p class="spotlight-summary">{summary}</p>',
    ]

    if stack:
        lines.append('    <div class="spotlight-tags">')
        for item in stack[:5]:
            lines.append(f'      <span class="chip">{html.escape(item)}</span>')
        lines.append("    </div>")

    lines.append('    <div class="spotlight-actions">')
    lines.append(
        f'      <a class="btn btn-primary" href="{repo_url}" target="_blank" rel="noopener noreferrer">'
        'Khám phá sản phẩm '
        '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M7 17 17 7M7 7h10v10"></path></svg>'
        "</a>"
    )
    if homepage and homepage.startswith(("http://", "https://")):
        lines.append(
            f'      <a class="btn btn-secondary" href="{html.escape(homepage, quote=True)}" '
            'target="_blank" rel="noopener noreferrer">Dùng thử Demo</a>'
        )
    lines.append("    </div>")
    lines.append("  </div>")

    if highlights_list:
        lines.extend(
            [
                '  <div class="spotlight-details">',
                '    <p class="details-label">Điểm nhấn kiến trúc</p>',
                '    <ul class="feature-list">',
            ]
        )
        for point in highlights_list[:4]:
            lines.append(f"      <li>{html.escape(point)}</li>")
        lines.extend(
            [
                "    </ul>",
                "  </div>",
            ]
        )
    else:
        lines.extend(
            [
                '  <div class="spotlight-details">',
                '    <p class="details-label">Thông tin chính</p>',
                '    <ul class="feature-list">',
                f"      <li>Công nghệ cốt lõi: {html.escape(repo['language'] or 'Đa nền tảng')}.</li>",
                "      <li>Thiết kế tối giản, dễ triển khai và mở rộng.</li>",
                "      <li>Mã nguồn rõ ràng, sẵn sàng kiểm thử và đóng góp.</li>",
                "    </ul>",
                "  </div>",
            ]
        )

    lines.append("</article>")
    return lines


def _render_secondary_card(repo: dict[str, Any], meta: dict[str, Any]) -> list[str]:
    display_name = html.escape(str(meta.get("display_name") or repo["name"]))
    summary = html.escape(
        str(
            meta.get("summary")
            or repo["description"]
            or "Sản phẩm phần mềm được thiết kế gọn nhẹ và tối ưu cho nhu cầu thực tế."
        )
    )
    repo_url = html.escape(repo["html_url"], quote=True)
    homepage = repo["homepage"]
    language = html.escape(repo["language"]) if repo["language"] else "Software"
    is_pinned = bool(repo.get("pinned"))
    card_class = "project-card pinned reveal" if is_pinned else "project-card reveal"
    badge = '<span class="badge-pinned">Ghim</span>' if is_pinned else f'<span class="chip">{language}</span>'

    cta_url = homepage if homepage and homepage.startswith(("http://", "https://")) else repo["html_url"]
    cta_label = "Xem Demo &rarr;" if homepage and homepage.startswith(("http://", "https://")) else "Chi tiết &rarr;"

    return [
        f'<article class="{card_class}">',
        '  <div class="project-card-top">',
        f'    <h3><a href="{repo_url}" target="_blank" rel="noopener noreferrer">{display_name}</a></h3>',
        f"    {badge}",
        "  </div>",
        f"  <p>{summary}</p>",
        '  <div class="project-card-foot">',
        f'    <span class="muted">{language}</span>',
        f'    <a class="project-link" href="{html.escape(cta_url, quote=True)}" target="_blank" rel="noopener noreferrer">{cta_label}</a>',
        "  </div>",
        "</article>",
    ]


def render_projects_block(
    username: str,
    repos: list[dict[str, Any]],
    highlights: dict[str, dict[str, Any]],
) -> str:
    lines: list[str] = [PROJECTS_START_MARKER]

    if not repos:
        lines.append('<p class="section-subtitle">Các sản phẩm mới đang được hoàn thiện và sẽ sớm ra mắt tại đây.</p>')
    else:
        featured = repos[0]
        featured_meta = highlights.get(featured["name"].lower(), {})
        lines.extend(_render_spotlight_card(featured, featured_meta))

        if len(repos) > 1:
            lines.append('<h3 class="more-projects-title">Các sản phẩm khác</h3>')
            lines.append('<div class="project-grid">')
            for repo in repos[1:]:
                meta = highlights.get(repo["name"].lower(), {})
                lines.extend(_render_secondary_card(repo, meta))
            lines.append("</div>")

    lines.extend(
        [
            '<script type="application/ld+json">',
            build_json_ld(username, repos, highlights),
            "</script>",
            PROJECTS_END_MARKER,
        ]
    )
    return "\n".join(lines)


def update_index_md(index_file: Path, projects_block: str) -> str:
    if index_file.exists():
        content = index_file.read_text(encoding="utf-8")
        if MARKERS_RE.search(content):
            return MARKERS_RE.sub(lambda _: projects_block, content, count=1)

    return (
        "---\n"
        "layout: default\n"
        "---\n\n"
        '<section class="section" id="products">\n'
        '  <div class="container">\n'
        f"    {projects_block}\n"
        "  </div>\n"
        "</section>\n"
    )


def sync_portfolio(
    project_root: Path,
    username: str | None = None,
    since: str | None = None,
    sort_by: str | None = None,
    include_forks: bool = False,
    include_archived: bool = False,
    include_meta: bool = False,
    force: bool = False,
    token: str | None = None,
) -> dict[str, Any]:
    data_dir = project_root / "_data"
    config_file = data_dir / "portfolio_config.json"
    highlights_file = data_dir / "highlights.json"
    data_file = data_dir / "repos.json"
    index_file = project_root / "index.md"

    config = load_portfolio_config(config_file)
    highlights = load_highlights(highlights_file)
    effective_username = username if username is not None else str(config["username"])
    effective_since = since if since is not None else (config.get("since") or None)
    effective_sort = sort_by if sort_by is not None else str(config.get("sort") or "created")

    raw_repos = fetch_all_repos(effective_username, token=token)
    repos = normalize_repos(
        raw_repos=raw_repos,
        username=effective_username,
        since=effective_since,
        include_forks=include_forks,
        include_archived=include_archived,
        include_meta=include_meta,
        sort_by=effective_sort,
        pinned_repos=config["pinned_repos"],
        hidden_repos=config["hidden_repos"],
    )

    old_repos: list[dict[str, Any]] = []
    if data_file.exists():
        try:
            loaded_old = json.loads(data_file.read_text(encoding="utf-8"))
            if isinstance(loaded_old, list):
                old_repos = loaded_old
        except json.JSONDecodeError:
            old_repos = []

    summary = diff_repos(old_repos, repos)
    summary["username"] = effective_username
    summary["since"] = effective_since or ""

    new_json = json.dumps(repos, ensure_ascii=False, indent=2) + "\n"
    old_json = data_file.read_text(encoding="utf-8") if data_file.exists() else None
    new_block = render_projects_block(effective_username, repos, highlights)
    new_index = update_index_md(index_file, new_block)
    old_index = index_file.read_text(encoding="utf-8") if index_file.exists() else None

    if not force and old_json == new_json and old_index == new_index:
        summary["wrote_files"] = False
        return summary

    data_dir.mkdir(parents=True, exist_ok=True)
    data_file.write_text(new_json, encoding="utf-8")
    index_file.write_text(new_index, encoding="utf-8")

    summary["wrote_files"] = True
    summary["synced_at"] = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Quét các dự án GitHub công khai và tự động cập nhật phần sản phẩm trong index.md."
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("GITHUB_USERNAME") or None,
        help="GitHub username cần quét (mặc định đọc từ _data/portfolio_config.json).",
    )
    parser.add_argument(
        "--since",
        default=os.environ.get("REPOS_SINCE"),
        help="Chỉ lấy các repo được tạo từ ngày YYYY-MM-DD trở đi (truyền chuỗi rỗng để lấy tất cả).",
    )
    parser.add_argument(
        "--sort",
        choices=("created", "updated", "stars"),
        default=None,
        help="Tiêu chí sắp xếp dự án (mặc định đọc từ _data/portfolio_config.json).",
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
    parser.add_argument(
        "--summary-file",
        default=None,
        help="Ghi kết quả tóm tắt dạng JSON ra file (dùng cho thông báo Telegram).",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent.parent
    token = os.environ.get("GITHUB_TOKEN") or None

    summary = sync_portfolio(
        project_root=project_root,
        username=args.username,
        since=args.since,
        sort_by=args.sort,
        include_forks=args.include_forks,
        include_archived=args.include_archived,
        include_meta=args.include_meta,
        force=args.force,
        token=token,
    )

    if args.summary_file:
        summary_path = Path(args.summary_file)
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    if not summary["wrote_files"]:
        print(f"Không có thay đổi mới ({summary['total']} sản phẩm). Giữ nguyên index.md.")
    else:
        print(
            f"Đã cập nhật thành công {summary['total']} sản phẩm của @{summary['username']} "
            "vào _data/repos.json và mục Sản phẩm trong index.md."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
