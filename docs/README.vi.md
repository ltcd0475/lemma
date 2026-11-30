# Your-Learning — Gia Sư AI Tương Tác & Không Gian Môn Học Hợp Nhất

[English](../README.md) | **Tiếng Việt**

**Your-Learning** biến tài liệu học tập rời rạc (`.pdf`, `.pptx`, `.ppt`, `.docx`, `.md`) thành các **Không gian Môn học (Course Workspaces)** hợp nhất. Hệ thống kết hợp **Gia sư Socratic đa tác tử**, **Bảng phấn sống đồng bộ dòng**, **Nháp cá nhân**, **Mô phỏng HTML5**, **Đồ thị tri thức Neo4j** và **Ôn tập giãn cách Graph-FSRS** giúp học sâu, hỏi đáp tự nhiên và ghi nhớ dài hạn.

---

## Điểm Nổi Bật

- **Nạp đa định dạng & Thị giác `250 DPI` (`~5s` Instant-Start):** Phân tích `.pdf`, `.pptx`, `.ppt`, `.docx`, `.md` kèm công thức KaTeX, bảng biểu và cắt hình minh họa chuẩn tọa độ.
- **Course Workspace & Giáo án Hợp nhất:** Gom slide, giáo trình và bài tập cùng môn thành một lộ trình duy nhất, sắp thứ tự tiên quyết (`PREREQUISITE_OF`) và tách biệt cặp khái niệm dễ nhầm (`VERSUS`).
- **Không gian học 4 tầng & `AUTO_QA`:** Điều phối mượt giữa `Sảnh chính → Mạch chính môn → Section Pop → Pop nháp` qua Call-Stack `PUSH/POP` trên Neo4j mà không loãng mạch giảng.
- **Lớp học 5 chiều & Kiểm chứng Toán `SymPy`:** Đồng bộ từng bước trên **Bảng sống `[[BOARD]]`**, khoanh vùng PDF (**Magic Lens**), **Mô phỏng HTML5**, và **Nháp của em** được chấm bằng sandbox đại số `SymPy`/`NumPy`.
- **Song ngữ `VI | EN` `0ms` & Graph-FSRS:** Đổi ngôn ngữ giao diện/đồ thị tức thì, giữ nguyên mục lục gốc, lưu lỗi sai xuyên ngày và lan truyền lịch ôn dọc đồ thị tiên quyết.
- **Chạy không cần Docker & Chống chết Quota API:** Lưu cục bộ bền vững tại `data/` kèm **Global RPM Rate Limiter** + **Smart `429`/`503` Retry**.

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

1. **Tạo Môn học & Nạp tài liệu:** Từ Sảnh chính, tạo Course Workspace rồi tải lên 1 hoặc nhiều file (`.pdf`, `.pptx`, `.docx`, `.md`). Hệ thống tự hợp nhất thành **Giáo án Hợp nhất** kèm hình cắt `250 DPI`.
2. **Học tương tác trên Bảng sống:** Chọn nhịp **Chuyên sâu** hoặc **Cấp tốc**, theo dõi từng bước trên **Bảng**, mở panel **Giáo trình** để đối chiếu trang hoặc khoanh vùng hỏi (**Magic Lens**); bấm **`✋ Khoan đã Thầy!`** khi cần hỏi rẽ nhánh.
3. **Thực hành & Chấm nháp:** Trả lời câu hỏi `fill_blank` trên bảng, kéo thanh trượt **Mô phỏng**, hoặc mở **`+ Nháp của em`** để gõ KaTeX/vẽ tay rồi bấm **Nhờ Thầy chấm nháp**.
4. **Theo dõi Bản đồ & Ôn tập:** Mở tab **Bản đồ** để kiểm tra khái niệm đã vững / đang hổng và ôn thẻ đến hạn ở tab **Ôn tập** (Graph-FSRS).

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
