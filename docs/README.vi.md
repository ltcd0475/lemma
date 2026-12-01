# Your-Learning — Không Gian Học Tương Tác & Gia Sư AI

[English](../README.md) | **Tiếng Việt**

**Your-Learning** hợp nhất giáo trình, slide và bài tập (`.pdf`, `.pptx`, `.ppt`, `.docx`, `.md`, `.txt`) thành một studio học tập nơi gia sư AI giảng theo đúng nhịp đọc của bạn, dựng mô phỏng toán học trực quan, chấm nháp mực đỏ bằng SymPy và lên lịch ôn tập theo đồ thị kiến thức.

![Your-Learning — Không Gian Học Tương Tác Toàn Màn Hình](../promo/your-learning-promo.gif)

---

## Điểm Nổi Bật

- **Giáo Án Hợp Nhất:** Gộp nhiều tài liệu thành một mục lục 3 cấp duy nhất không trùng lặp, kèm hình trích xuất `250 DPI`.
- **Trải Nghiệm Trái ↔ Phải Theo Nhịp Đọc:** Giảng lý thuyết gọn bên trái; công thức KaTeX, hình sách, đồ thị và bảng vết chỉ mở trên bảng khi bạn bấm bước tiếp.
- **Magic Lens 250 DPI & Hỏi Rẽ Nhánh:** Khoanh bất kỳ vùng nào trên trang PDF để hỏi rẽ nhánh hoặc ghim lên bảng, sau đó quay lại đúng bước đang học.
- **Sandbox Mô Phỏng Trực Tiếp:** Nhúng phòng thí nghiệm HTML5 tương tác ngay trên bảng chứng minh để kéo thanh trượt và quan sát công thức đổi tức thì.
- **Chấm Nháp Mực Đỏ & SymPy:** Kiểm tra từng dòng lời giải gõ KaTeX và nét khoanh mực đỏ bằng toán học ký hiệu (`SymPy`).
- **Graph-FSRS & Hồ Sơ Độc Lập:** Theo dõi điểm vững / hổng trên Đồ thị Khái niệm, lên lịch ôn tập ưu tiên nền tảng gốc và tách riêng tiến độ từng học viên.
- **Pool Đa Key, 5 Theme Dịu Mắt & Song Ngữ:** Luân chuyển nhiều API key qua Gemini, OpenAI, Claude, DeepSeek, Groq và Ollama local; đổi `EN` / `VI` tức thì; hỗ trợ 5 theme giảm chói (Soft Mist, Sage Green, Warm Ivory, Slate Charcoal, Deep Dark).

---

## Chạy Nhanh

**Yêu cầu:** `Python 3.11+`, `Node.js 20+` *(Docker là tùy chọn — hệ thống tự lưu trữ local)*.

### 1. Cấu hình `.env`

Tạo file `.env` ở thư mục gốc. Khuyên dùng **Google Gemini** để phân tích PDF đa phương thức đầy đủ:

```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-3.5-flash
GOOGLE_API_KEY=your_api_key_1,your_api_key_2

# Giới hạn chủ động trên mỗi key cho Gemini Free Tier (đặt 0 nếu dùng Paid Tier)
LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```

> [!TIP]
> **Thêm Nhiều API Keys & Pool Xoay Vòng Trực Tiếp:** Ngăn cách nhiều key bằng dấu phẩy trong `.env` (VD: `GOOGLE_API_KEY=key_1,key_2,key_3`) hoặc dán trực tiếp danh sách key ngay trong ứng dụng (**Menu Hồ sơ → `AI & Keys`**). Hệ thống tự cân bằng tải giữa các key đang khỏe, tự cách ly key chạm ngưỡng `429` mà không làm gián đoạn bài học, phân tán xử lý tài liệu song song qua nhiều key, và cho phép đổi hoặc tách riêng model giữa **Gemini**, **OpenAI**, **Claude**, **DeepSeek**, **Groq** và **Ollama**.

Hoặc chạy hoàn toàn local với **Ollama**:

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

Mở **`http://localhost:5173`** trên trình duyệt.

*(Tùy chọn)* Khởi chạy **Qdrant** (`:6333`) và **Neo4j** (`:7474` / `:7687`) bằng Docker nếu muốn dùng DB container:
```bash
docker compose up -d
```

---

## Quy Trình Học

1. **Tạo Khóa Học:** Tạo workspace mới từ Hub và tải lên một hoặc nhiều học liệu (`.pdf`, `.pptx`, `.ppt`, `.docx`, `.md`, `.txt`) để hợp nhất giáo án.
2. **Đọc & Mở Bảng Theo Nhịp:** Bấm **`Teach Deep Dive`** (`Deep` hoặc `Express`), đọc lý thuyết bên trái rồi bấm **`Open Board Walkthrough`** để đi qua từng bước chứng minh và checkpoint.
3. **Khoanh Sách, Mô Phỏng & Viết Nháp:** Dùng **`Text → Crop PDF`** để khoanh vùng công thức/hình vẽ qua Magic Lens, mở **`Explore Simulation`** để thử tham số trực tiếp, hoặc bấm **`+ My Pad → Pen → Grade Scratchpad`** để được chấm nháp từng bước bằng SymPy.
4. **Theo Dõi & Ôn Tập:** Xem mức nắm vững trên tab **`Graph`** và hoàn thành thẻ đến hạn trong **`Review → FSRS Review`**.

---

## Kiến Trúc & Cấu Trúc Dự Án

```mermaid
flowchart LR
    UI["Frontend (React 19 + Vite 8 :5173)"] <-->|"REST & WebSocket"| API["FastAPI Backend (:8000)"]
    API --> Facade["LearningApplication Facade"]
    Facade --> Ingest["DocumentRouter & SyllabusMerger"]
    Facade --> Runtime["Professor / Simulation / Critic Agents + SymPy"]
    Ingest --> Pool["Multi-Provider Key Pool & RPM Limiter"]
    Runtime --> Pool
    Facade --> Store["Dual-Mode Qdrant + Neo4j / Local Disk"]
```

```text
your-learning/
├── main.py                        # Entrypoint khởi chạy FastAPI (:8000)
├── api/                           # REST endpoints, WebSocket streaming & API cấu hình key LLM
├── application/                   # Facade điều phối, Progressive Ingestion & SyllabusMerger
├── agents/                        # Professor, Simulation & Critic agents + Living Board DSL
├── runtime/                       # Multi-agent engine, Call-Stack, SymPy Sandbox & Sleep Consolidator
├── orchestrator/                  # KeyPoolManager đa nhà cung cấp, Rate Limiter & Vision Service
├── database/                      # DocumentRouter, PageValidator, AssetStore, EntityResolver, Qdrant & Neo4j
├── core/                          # Settings container, schemas, i18n & Graph-FSRS scheduler
├── config/                        # Cấu hình Pydantic Settings (.env)
├── frontend/                      # Giao diện React 19 + TypeScript + Tailwind + KaTeX (:5173)
├── docs/                          # Kiến trúc kỹ thuật, UI spec, World Model & Base Limits A-Z
├── promo/                         # GIF minh họa cho GitHub
└── tests/                         # Bộ kiểm thử unit & integration
```

---

## Kiểm Thử & Tài Liệu

- **Kiểm thử Backend (chạy độc lập không cần Docker hay API key):**
  ```bash
  pytest tests/unit -q
  ```
- **Kiểm tra & build Frontend:**
  ```bash
  cd frontend
  npm run lint && npm run build
  ```
- **Trạng thái hệ thống & Rate Limiter:** `GET http://localhost:8000/api/health`
- **Tài liệu liên quan:**
  - [English README](../README.md)
  - [Giới hạn hệ thống Base & Cách giải quyết (A–Z)](./base_limitations_and_solutions.md)
  - [Kiến trúc chi tiết & Handover dự án](./HANDOVER.md)
  - [Đặc tả giao diện UI (DESIGN.md)](./DESIGN.md)
  - [Lộ trình nghiên cứu Learner World Model](./world-model/01_roadmap_v1_and_v2_pro_notes.md)
