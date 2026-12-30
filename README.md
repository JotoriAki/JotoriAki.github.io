# Portfolio Dự Án Mã Nguồn Mở — Thiên Tân (JotoriAki)

Trang web portfolio tĩnh xây dựng bằng **Jekyll + GitHub Pages**, tự động đồng bộ danh sách các dự án công khai từ GitHub API, tối ưu sẵn SEO và tích hợp **Bot Telegram** để theo dõi và điều khiển trực tiếp.

## Cấu trúc dự án

- `_config.yml`: Cấu hình Jekyll, SEO, Open Graph.
- `_data/portfolio_config.json`: Cấu hình do bot quản lý (`since`, `sort`, `pinned_repos`, `hidden_repos`).
- `_layouts/default.html` & `assets/css/style.scss`: Giao diện responsive hỗ trợ chế độ Sáng/Tối và thẻ dự án ghim.
- `scripts/sync_repos.py`: Script Python (không cần cài thư viện ngoài) quét GitHub API và cập nhật `index.md` cùng `_data/repos.json`.
- `scripts/telegram_notify.py`: Gửi thông báo tự động từ GitHub Actions sang Telegram.
- `scripts/telegram_bot.py`: Bot Telegram tương tác 2 chiều (long polling) chạy trên máy cá nhân hoặc VPS.
- `.github/workflows/sync-projects.yml`: GitHub Actions tự động đồng bộ mỗi 6 giờ và báo Telegram khi có thay đổi hoặc lỗi.
- `.github/workflows/pages-notify.yml`: Báo Telegram mỗi khi GitHub Pages build/deploy xong.
- `robots.txt`: Khai báo `Sitemap` cho Googlebot.

## Cấu hình Bot Telegram

### 1. Thông báo tự động qua GitHub Actions (không cần server)

Trên GitHub, vào **Settings → Secrets and variables → Actions → New repository secret** và thêm 2 secret sau:

- `TELEGRAM_BOT_TOKEN`: Token bot lấy từ `@BotFather`.
- `TELEGRAM_CHAT_ID`: Chat ID số của bạn (hỗ trợ nhiều ID cách nhau bởi dấu phẩy).

Sau khi thêm xong:
- Khi workflow **Sync GitHub Projects** phát hiện dự án mới/cập nhật/bị gỡ (hoặc bị lỗi), bot sẽ gửi tin nhắn ngay.
- Khi **GitHub Pages** deploy thành công hoặc thất bại, bot sẽ gửi tin nhắn kèm link xem trang web và Actions Log.

### 2. Bot tương tác 2 chiều (chạy trên máy hoặc VPS)

```bash
cp .env.example .env
# Mở .env và điền TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID (và tùy chọn GITHUB_TOKEN)
python3 scripts/telegram_bot.py
```

> Lưu ý: file `.env` đã được đưa vào `.gitignore` để không bao giờ bị push lên GitHub. Máy/VPS chạy bot cần đã đăng nhập Git có quyền push vào `JotoriAki/JotoriAki.github.io`.

### Danh sách lệnh Telegram

| Lệnh | Chức năng |
| --- | --- |
| `/status` | Kiểm tra HTTP trang chủ, `sitemap.xml`, `robots.txt`, `feed.xml` & Actions gần nhất |
| `/sync` | Quét GitHub, cập nhật `index.md` và push lên GitHub ngay lập tức |
| `/list` | Xem các dự án đang hiển thị, đang ghim và đang ẩn |
| `/hide <repo>` | Ẩn dự án khỏi trang web |
| `/show <repo>` | Hiện lại dự án đã ẩn |
| `/pin <repo>` | Ghim dự án lên đầu trang (có nhãn **Ghim**) |
| `/unpin <repo>` | Bỏ ghim dự án |
| `/since [YYYY-MM-DD\|all]` | Xem hoặc đổi mốc ngày lọc repository |
| `/title <text>` | Cập nhật `title` trong `_config.yml` |
| `/desc <text>` | Cập nhật `description` SEO trong `_config.yml` |
| `/config` | Xem toàn bộ cấu hình hiện tại |
| `/help` | Hiển thị hướng dẫn các lệnh |

## Chạy cập nhật thủ công

```bash
# Đồng bộ theo cấu hình trong _data/portfolio_config.json
python3 scripts/sync_repos.py

# Hoặc ghi đè mốc ngày tạm thời:
python3 scripts/sync_repos.py --since 2026-12-30
```
