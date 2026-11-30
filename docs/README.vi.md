# Your-Learning — Gia Sư AI Nhận Thức & Không Gian Môn Học Hợp Nhất

[English](../README.md) | **Tiếng Việt**

**Your-Learning** là nền tảng gia sư AI bản địa xây trên **Đồ thị Tri-Graph hợp nhất**, **Call-Stack Nhận thức 4 Tầng**, **Sandbox kiểm chứng đại số `SymPy`**, và **Graph-FSRS**. Hệ thống biến slide, giáo trình và bài tập rời rạc thành một lớp học sống động 5 chiều — nơi AI nhớ chính xác lỗi sai có bằng chứng, viết bảng phấn cùng bạn và tự điều chỉnh nhịp giảng theo thời gian thực.

---

## Điểm Nổi Bật

- **Đồ thị Tri-Graph Nhận thức & Chốt chặn Bằng chứng Nguyên văn (`Literal-Evidence Guard`):** Hợp nhất Đồ thị Sư phạm 7 quan hệ (có chốt `VERSUS` chống gộp nhầm các cặp dễ lú như `L1` vs `L2`), phiên học có trạng thái, và hồ sơ lỗi sai bắt buộc đối chiếu trích dẫn nguyên văn từ bài làm của người học (`0` ảo giác hồ sơ năng lực).
- **Tổng hợp Giáo án Đa nguồn theo Tô-pô (`Unified Syllabus Synthesis`):** Tự động gom Slide, Giáo trình và Bài tập cùng môn về **1 đơn vị kiến thức chuẩn duy nhất**, chặn gộp nhầm khái niệm đối lập và sắp xếp lộ trình học theo thứ tự tiên quyết (`PREREQUISITE_OF`).
- **Call-Stack Nhận thức 4 Tầng (`PUSH/POP`) & Tự động Leo thang `0ms`:** Thay luồng chat phẳng bằng ngăn xếp phiên học (`Sảnh chính → Mạch chính môn → Section Pop → Nhánh phụ`) lưu trên đồ thị (`0` tốn RAM khi nghỉ), kết hợp dò vector `5ms` + cờ `[[ESCALATE_GLOBAL]]` giúp hỏi rẽ nhánh sâu mà không bao giờ trôi mất dòng đang giảng.
- **Lớp học Đồng bộ 5 Chiều & Kiểm chứng Đại số `SymPy` ReAct:** Khớp thời gian thực giữa Lời giảng, Bảng sống `[[BOARD]]`, Bài tập hình ảnh tự che đáp án rò rỉ, Mô phỏng HTML5 hai chiều và chấm mực đỏ/xanh trên **Nháp cá nhân** bằng sandbox `SymPy`/`NumPy` duyệt AST (triệt tiêu tính nhẩm sai của LLM).
- **Trợ giảng Chủ động Ngầm (`Ambient Co-Pilot`) & `Sleep-Time Compute`:** Quan sát nháp ngầm (`10s`) và phát hiện bế tắc (`35s` / sai lặp lại) để tự mở nhánh vá lỗ hổng tiên quyết hoặc phản ví dụ mô phỏng; tận dụng lúc nghỉ để gom hồ sơ nhận thức và soạn sẵn **Cầu nối Kiến thức (`Anticipatory Bridge`)** tải `0ms` cho bài kế tiếp.
- **Ôn tập Giãn cách Gắn Đồ thị (`Graph-FSRS`):** Vượt qua flashcard rời rạc bằng cách gắn đường cong quên FSRS trực tiếp lên DAG tiên quyết — lan truyền `0.35x` độ khẩn cấp ôn tập sang các khái niệm gốc (`PREREQUISITE_OF`) và ưu tiên xử lý triệt để các nút đang bị hiểu sai (`:HAS_MISCONCEPTION`).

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
