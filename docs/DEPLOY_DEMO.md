# Hướng Dẫn Đưa Lemma Lên Web Demo (Railway + Cloudflare)

## 1. Kiến trúc tối ưu cho Railway

- **1 container duy nhất (`Dockerfile` + `railway.json`):** FastAPI phục vụ cả API, WebSocket (`wss://`) và `frontend/dist` tại `/` (cùng origin, không vướng CORS).
- **Tối ưu RAM để chạy mượt cả Trial 1 GB lẫn Hobby \$5:** `LocalFastEmbedder` dùng chung đúng **1 instance ONNX model** duy nhất trong tiến trình (`_MODEL_CACHE`) kèm `FASTEMBED_THREADS=2`, `OMP_NUM_THREADS=2`, giữ RAM thực tế quanh mức ~500–650 MB (cắt một nửa tiền RAM tính theo GB-giây trên Railway).
- **`DEMO_MODE` luôn tự bật trên web:** tự nhận diện qua `DEMO_MODE=true`, `RAILWAY_ENVIRONMENT` và header `Host`/`X-Forwarded-Host` công khai.
  - Chặn `403` mọi lệnh sửa/xóa `/api/settings/llm/*`, xóa khóa học/tài liệu, xóa/reset user và 6 thao tác Tier-2 tương ứng qua WebSocket.
  - Giới hạn upload: tối đa **10 MB/file**, **30 trang PDF**, **2 file/người/ngày**, **20 file/ngày** toàn demo.
  - Mỗi trình duyệt tự có hồ sơ `demo_<id>` riêng biệt (`GET /api/users` tự ẩn hồ sơ `demo_*` của khách khác).
  - `GET /api/health` bỏ qua lệnh gọi thử LLM `"Say 'OK'"` để không tốn quota và trả `"demo_mode": true`.
  - Container dùng ổ tạm chép từ `demo_seed/`, nên mỗi lần redeploy/restart đều tự reset sạch.

---

## 2. Chuẩn bị dữ liệu mồi (`demo_seed/`)

`demo_seed/` đã tạo sẵn cho khóa **Transformer — Attention Is All You Need** (`7.83 MB`). Nếu sau này muốn cập nhật khóa học mồi khác:

```powershell
.\.venv\Scripts\python.exe scripts/prepare_demo_seed.py --courses course_8cce9652
```

---

## 3. Deploy lên Railway

### Cách A: Đẩy thẳng bằng Railway CLI (nhanh nhất, không cần commit nháp lên GitHub)

```powershell
# 1. Cài Railway CLI và đăng nhập
npm install -g @railway/cli
railway login

# 2. Tạo project mới tại thư mục gốc dự án
railway init

# 3. Đẩy code + Dockerfile + demo_seed lên Railway
railway up
```

Sau khi tạo service trên Railway Dashboard:
1. Vào tab **Variables**, bấm **RAW Editor** và dán:
   ```env
   DEMO_MODE=true
   LLM_PROVIDER=gemini
   LLM_MODEL_NAME=gemini-3.5-flash
   GOOGLE_API_KEY=your_gemini_key_1,your_gemini_key_2
   LLM_MAX_RPM=12
   LLM_MAX_RETRIES=3
   ```
   *(Nên dùng API key có đặt ngưỡng chi tiêu/budget cap trên Google AI Studio).*
2. Vào **Settings → Networking → Generate Domain** để lấy link `https://<service>.up.railway.app`.
3. Vào **Settings → Deploy / Resource Limits**: giữ **1 replica** (bắt buộc vì Qdrant nhúng khóa file local) và đặt trần RAM (1 GB trên Trial hoặc 2 GB trên Hobby \$5/tháng).
4. Kiểm tra `https://<service>.up.railway.app/api/health` thấy `"status": "healthy"` và `"demo_mode": true` là xong!

### Cách B: Deploy tự động từ GitHub

1. Commit và push lên GitHub (nhớ kèm `Dockerfile`, `.dockerignore`, `railway.json` và `demo_seed/`).
2. Vào **Railway → New Project → Deploy from GitHub repo** → chọn repo → thêm các biến môi trường ở bước 1 phía trên → **Generate Domain**.

---

## 4. Gắn tên miền Cloudflare & khóa OTP cho Interviewer (tùy chọn)

1. Trong Railway **Settings → Networking → Custom Domain**, thêm subdomain ví dụ `lemma.yourdomain.com`, Railway sẽ cấp một giá trị `CNAME`.
2. Trong **Cloudflare DNS**, tạo bản ghi `CNAME` cho `lemma` trỏ tới giá trị Railway cấp (SSL/TLS đặt **Full**).
3. *(Tùy chọn)* Bật **Cloudflare Zero Trust → Access → Applications → Self-hosted** cho `lemma.yourdomain.com` để chỉ email interviewer anh cho phép mới nhận mã OTP vào xem.
