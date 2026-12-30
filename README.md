# Portfolio Dự Án Mã Nguồn Mở — Thiên Tân (JotoriAki)

Trang web portfolio tĩnh xây dựng bằng **Jekyll + GitHub Pages**, tự động đồng bộ danh sách các dự án công khai từ GitHub API và tối ưu sẵn SEO (`jekyll-seo-tag`, `jekyll-sitemap`, `jekyll-feed`, `robots.txt` và JSON-LD `SoftwareSourceCode`).

## Cấu trúc dự án

- `_config.yml`: Cấu hình Jekyll, SEO, Open Graph và mã xác thực Google Search Console.
- `_layouts/default.html` & `assets/css/style.scss`: Giao diện responsive hỗ trợ chế độ Sáng/Tối.
- `scripts/sync_repos.py`: Script Python (không cần cài thư viện ngoài) quét GitHub API và cập nhật `index.md` cùng `_data/repos.json`.
- `.github/workflows/sync-projects.yml`: GitHub Actions tự động chạy mỗi 6 giờ (hoặc bấm tay) để cập nhật khi có dự án mới.
- `robots.txt`: Khai báo `Sitemap` cho Googlebot.

## Chạy cập nhật thủ công trên máy

```bash
# Đồng bộ các repo công khai được tạo từ 2026-12-30 trở đi (mặc định)
python3 scripts/sync_repos.py

# Hoặc đổi mốc ngày lọc tùy ý:
python3 scripts/sync_repos.py --since 2026-12-30
```

## Bước 4: Đưa trang web lên GitHub Pages (Publish)

1. Tạo một repository **Public** mới trên GitHub với đúng tên: **`JotoriAki.github.io`**.
2. Đẩy mã nguồn này lên nhánh `main`:

   ```bash
   git remote add origin https://github.com/JotoriAki/JotoriAki.github.io.git
   git push -u origin main
   ```

3. Vào **Settings → Pages** của repo `JotoriAki.github.io`:
   - Mục **Build and deployment → Source**: chọn **Deploy from a branch** → nhánh `main`, thư mục `/ (root)`.
4. Vào **Settings → Actions → General → Workflow permissions**:
   - Chọn **Read and write permissions** để workflow `Sync GitHub Projects` có quyền tự commit khi có repo mới.
5. Sau khoảng 1–2 phút, trang web sẽ hoạt động tại: `https://jotoriaki.github.io/`

## Bước 3: Xác thực Google Search Console & nộp Sitemap

1. Truy cập [Google Search Console](https://search.google.com/search-console) và thêm tài sản kiểu **URL prefix**: `https://jotoriaki.github.io/`.
2. Chọn phương thức xác thực **HTML tag**, sao chép chuỗi giá trị trong `content="..."`.
3. Dán chuỗi đó vào trường `google_site_verification` trong `_config.yml`, commit và push lên GitHub.
4. Đợi GitHub Pages build xong (~1 phút), quay lại Google Search Console bấm **Verify**.
5. Vào mục **Sitemaps**, nhập `sitemap.xml` rồi bấm **Submit** để Google index nhanh toàn bộ trang web.
