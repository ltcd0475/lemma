# Your-Learning — Gia Sư AI Tương Tác & Không Gian Môn Học Hợp Nhất

[English](../README.md) | **Tiếng Việt**

**Your-Learning** biến sách giáo trình, slide bài giảng và bộ đề rời rạc (`.pdf`, `.pptx`, `.ppt`, `.docx`, `.md`) thành một lớp học tương tác duy nhất. Thay vì chat thụ động với file, bạn học từng bước trên bảng phấn sống, tự viết nháp được thầy chấm từng dòng, kéo mô phỏng trực quan và củng cố đúng chỗ còn hổng.

---

## Điểm Nổi Bật

- **Gộp nhiều tài liệu rời thành một giáo án duy nhất:** Thả chung slide, giáo trình và bài tập vào môn học để nhận một lộ trình liền mạch từ gốc đến ngọn, không học trùng kiến thức.
- **Giảng trên bảng phấn sống thay vì xả tường chữ:** Thầy giảng tới đâu viết công thức, ghim hình sách giáo khoa và chạy mô phỏng tương tác ngay trên bảng tới đó.
- **Ngắt lời hỏi ngang mà không bao giờ mất mạch bài:** Thoải mái rẽ nhánh hỏi sâu hoặc ôn lại kiến thức cũ giữa chừng rồi quay về đúng dòng đang học dở.
- **Chấm nháp từng bước bằng tính toán thật, không đoán mò:** Tự gõ công thức hoặc viết tay trên bảng nháp cá nhân để được chỉ rõ chỗ đúng/sai bằng bộ giải toán chính xác.
- **Khoanh đâu hiểu đó ngay trên trang sách:** Bôi đen đoạn chữ hoặc cắt bất kỳ hình vẽ nào để xem ngay giải thích tách bước, ví dụ cụ thể hoặc mô phỏng trực quan.
- **Nhớ đúng chỗ bạn từng sai để nhắc ôn từ gốc:** Lưu lại các điểm hổng qua nhiều ngày và tự lên lịch ôn tập ưu tiên phần nền tảng đang yếu trước.

---

## Chạy Nhanh Trong 3 Bước

**Yêu cầu:** `Python 3.11+`, `Node.js 20+` *(Docker là tùy chọn — có thể chạy hoàn toàn bằng lưu trữ local)*.

### 1. Tạo file `.env` ở thư mục gốc

Khuyên dùng **Google Gemini** để dùng trọn vẹn phân tích PDF đa phương thức (hình vẽ, công thức, bố cục nhiều cột):

```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-2.5-flash
GOOGLE_API_KEY=your_google_api_key_here

# Tự động giới hạn 12 RPM cho Gemini Free Tier (đặt 0 nếu dùng Paid Tier)
LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```

Hoặc chạy local hoàn toàn bằng **Ollama** (cũng hỗ trợ **Groq** / **OpenAI**):

```env
LLM_PROVIDER=ollama
LLM_MODEL_NAME=qwen2.5:7b
LLM_BASE_URL=http://localhost:11434/v1
```

### 2. Khởi động Backend (`http://localhost:8000`)

**Windows PowerShell:**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

### 3. Khởi động Frontend (`http://localhost:5173`)

```bash
cd frontend
npm install
npm run dev
```

Mở **`http://localhost:5173`** trên trình duyệt để bắt đầu học.

*(Tùy chọn)* Khởi chạy Qdrant (`:6333`) và Neo4j (`:7474` / `:7687`) bằng Docker nếu muốn đồng bộ với DB container:
```bash
docker compose up -d
```

---

## Cách Sử Dụng Thực Tế

1. **Tạo Môn học & Nạp tài liệu:** Từ Sảnh chính, tạo Môn học rồi thả 1 hoặc nhiều file (`.pdf`, `.pptx`, `.docx`, `.md`) — hệ thống tự gộp thành một giáo án liền mạch kèm hình vẽ tách sẵn.
2. **Học tương tác trên Bảng sống:** Chọn nhịp **Chuyên sâu** hoặc **Cấp tốc**, theo dõi từng bước trên **Bảng**, bôi đen/khoanh vùng ngay trên **Giáo trình** khi cần giải thích thêm, hoặc bấm **`✋ Khoan đã Thầy!`** để hỏi ngang rồi quay lại bài chính.
3. **Thực hành & Chấm nháp:** Trả lời câu hỏi ngay trên bảng, kéo thanh trượt **Mô phỏng**, hoặc mở **`+ Nháp của em`** để gõ công thức/vẽ tay rồi bấm **Nhờ Thầy chấm nháp**.
4. **Theo dõi Bản đồ & Ôn tập:** Mở tab **Bản đồ** để xem phần nào đã vững / đang hổng và ôn lại các thẻ nhắc lịch hằng ngày ở tab **Ôn tập**.

---

## Kiến Trúc & Cấu Trúc Dự Án

```mermaid
flowchart LR
    UI["Frontend (React 19 + Vite 8 :5173)"] <-->|"REST & WebSocket"| API["FastAPI Backend (:8000)"]
    API --> Facade["LearningApplication Facade"]
    Facade --> Ingest["DocumentRouter & SyllabusMerger"]
    Facade --> Runtime["Multi-Agent Runtime + SymPy Sandbox"]
    Ingest --> Limiter["Global RPM Limiter & Smart Retry"]
    Runtime --> Limiter
    Facade --> Store["Dual-Mode Qdrant + Neo4j / Local Disk"]
```

```text
your-learning/
├── main.py                        # Entrypoint khởi chạy FastAPI (:8000)
├── api/                           # REST endpoints & WebSocket streaming
├── application/                   # Facade điều phối, Progressive Ingestion & CourseSyllabusBuilder
├── agents/                        # ProfessorAgent (bài giảng Socratic & Bảng sống DSL)
├── runtime/                       # Multi-agent engine, Call-Stack, SymPy Sandbox & Sleep Consolidator
├── orchestrator/                  # LLMFactory, Multimodal Vision Service & Global RPM RateLimiter
├── database/                      # DocumentRouter, PageValidator, AssetStore, EntityResolver, Qdrant & Neo4j
├── core/                          # Settings container, schemas, i18n & Graph-FSRS scheduler
├── config/                        # Cấu hình Pydantic Settings (.env)
├── frontend/                      # Giao diện React 19 + TypeScript + Tailwind + KaTeX (:5173)
├── docs/                          # Toàn bộ tài liệu kỹ thuật, UI spec, World Model & Base Limits A-Z
└── tests/                         # Bộ kiểm thử unit & integration
```

---

## Kiểm Thử & Tài Liệu Liên Quan

- **Kiểm thử Backend (chạy độc lập không cần Docker hay API key):**
  ```bash
  pytest tests/unit -q
  ```
- **Kiểm tra Frontend:**
  ```bash
  cd frontend
  npm run lint && npm run build
  ```
- **Kiểm tra trạng thái hệ thống & Rate Limiter:** `GET http://localhost:8000/api/health`
- **Tài liệu mở rộng:**
  - [Giới hạn hệ thống Base & Cách giải quyết (A–Z)](./base_limitations_and_solutions.md)
  - [Bản tiếng Anh (English README)](../README.md)
  - [Kiến trúc chi tiết & Handover dự án](./HANDOVER.md)
  - [Đặc tả giao diện UI (DESIGN.md)](./DESIGN.md)
  - [Lộ trình nghiên cứu Learner World Model](./world-model/01_roadmap_v1_and_v2_pro_notes.md)
