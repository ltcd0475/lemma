# <img src="../frontend/public/lemma-icon.svg" width="36" height="36" align="absmiddle" alt="Lemma" /> Lemma

[English](../README.md) | **Tiếng Việt**

**Lemma** là lớp học AI tương tác biến giáo trình, bài báo khoa học, slide bài giảng và tập bài tập thành các bài học có cấu trúc từng bước.

Các cửa sổ chat AI thông thường đổ toàn bộ câu trả lời dài cùng lúc, dễ làm bạn mất dấu khi hỏi rẽ nhánh và hay đoán bước tính toán mà không kiểm chứng. Lemma đặt gia sư ở cột trái song song với bảng phấn sống, trang PDF gốc, mô phỏng tương tác và giấy nháp chấm bằng `SymPy` ở cột phải. Bạn tự quyết định tốc độ đọc từng đoạn lý thuyết và từng bước trên bảng.

![Lemma Interactive Classroom Demo](../promo/your-learning-promo.gif)

---

## Điểm Nổi Bật

- Tải chung các file `.pdf`, `.pptx`, `.ppt`, `.docx`, `.md` và `.txt` để hợp nhất thành một mục lục môn học gọn sạch không trùng lặp.
- Đọc giải thích ngắn ở khung trái rồi bấm nút để lần lượt mở công thức, hình trích xuất `250 DPI` từ sách, đồ thị và bảng vết theo đúng nhịp riêng.
- Khoanh cắt bất kỳ sơ đồ hay phương trình nào trực tiếp trên trang PDF để hỏi rẽ nhánh rồi quay lại đúng bước đang học.
- Kéo thanh trượt ngay trong các mô phỏng HTML5 trên bảng để thấy trực tiếp biến số làm thay đổi biểu đồ và phương trình ra sao.
- Gõ từng bước biến đổi toán và khoanh nghi vấn bằng mực đỏ trên giấy nháp để `SymPy` kiểm chứng đúng sai từng dòng.
- Theo dõi khái niệm đã vững và lỗi tư duy lặp lại trên đồ thị kiến thức để lên lịch ôn tập ngắt quãng (`Graph-FSRS`) từ các phần gốc còn yếu.
- Tạo nhiều hồ sơ học viên dùng chung kho tài liệu nhưng tách riêng hoàn toàn tiến độ, ghi chú và lịch ôn tập.
- Chuyển đổi tức thì giữa tiếng Anh và tiếng Việt trên năm bộ màu dịu mắt (Soft Mist, Sage Green, Warm Ivory, Slate Charcoal và Deep Dark).

---

## Khác Gì Chat AI Thông Thường

| Chat AI & Trình Đọc PDF Thông Thường | Lemma |
| :--- | :--- |
| In toàn bộ lời giải trong một lần cuộn dài | Giảng từng nhịp ngắn và đợi bạn tự mở hoặc bước tiếp trên bảng |
| Chỉ xử lý rời rạc từng file theo từng luồng chat | Gộp slide, giáo trình và bài tập thành một giáo án thống nhất |
| Làm loãng mạch bài học khi bạn hỏi chen ngang | Lưu điểm dừng trên ngăn xếp bài học để trả lời rồi quay lại đúng chỗ cũ |
| Chấm toán dựa trên dự đoán văn bản thông thường | Kiểm tra từng dòng nháp bằng tính toán ký hiệu `SymPy` |
| Quên điểm yếu của bạn sau khi đóng phiên chat | Ghi nhận lỗ hổng trên đồ thị khái niệm và ưu tiên ôn lại kiến thức nền |

---

## Phù Hợp Với Ai

- Sinh viên đại học học các môn toán, khoa học máy tính, vật lý, kỹ thuật hoặc định lượng từ slide và tập bài tập.
- Kỹ sư và người nghiên cứu cần đọc sâu các bài báo AI hay tài liệu kỹ thuật muốn bóc tách từng phép biến đổi.
- Người tự học một mình qua giáo trình cần điểm kiểm chứng chủ động và nhận xét chính xác trên bài nháp của mình.

---

## Chạy Nhanh

Lemma chạy trên `Python 3.11+` và `Node.js 20+`. Lưu trữ local tự hoạt động ngay mà không bắt buộc Docker.

### 1. Tạo file `.env` ở thư mục gốc

Chọn **Google Gemini** để dùng trọn vẹn thị giác đa phương thức đọc hình vẽ, công thức và trang PDF nhiều cột.

```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-3.5-flash
GOOGLE_API_KEY=your_api_key_1,your_api_key_2

LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```

> [!TIP]
> Bạn có thể thêm nhiều API key để tránh nghẽn giới hạn tốc độ và đẩy nhanh quá trình nạp tài liệu. Hãy ngăn cách nhiều key bằng dấu phẩy trong `.env` (`GOOGLE_API_KEY=key_1,key_2,key_3`) hoặc dán trực tiếp danh sách key ngay trong ứng dụng ở mục **Hồ sơ → `AI & Keys`**. Lemma tự phân bổ yêu cầu qua các key đang khỏe, tự bỏ qua key chạm ngưỡng `429`, xử lý trang PDF song song và hỗ trợ đổi model giữa Gemini, OpenAI, Claude, DeepSeek, Groq và Ollama.

Bạn cũng có thể chạy Lemma ngoại tuyến bằng **Ollama**.

```env
LLM_PROVIDER=ollama
LLM_MODEL_NAME=qwen2.5:7b
LLM_BASE_URL=http://localhost:11434/v1
```

### 2. Khởi động Backend (`http://localhost:8000`)

Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

macOS và Linux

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

Mở `http://localhost:5173` trên trình duyệt của bạn.

Nếu muốn đồng bộ dữ liệu sang container **Qdrant** (`:6333`) và **Neo4j** (`:7474` / `:7687`), hãy chạy `docker compose up -d`.

---

## Cách Học Trên Lemma

1. Tạo một không gian môn học ở Sảnh chính rồi tải lên các file PDF, slide hoặc bài tập của bạn.
2. Chọn một mục trong mục lục đã hợp nhất, bấm **`Teach Deep Dive`**, đọc giải thích ở khung trái và bấm **`Open Board Walkthrough`** để đi qua từng bước chứng minh.
3. Mở **`Text → Crop PDF`** để hỏi trực tiếp về một hình vẽ, bấm **`Explore Simulation`** để thử tham số trực quan hoặc mở **`+ My Pad`** để viết và chấm từng bước nháp.
4. Mở **`Graph`** để theo dõi mức nắm vững khái niệm và vào **`Review → FSRS Review`** để hoàn thành các thẻ ôn tập đến hạn.

---

## Kiến Trúc & Cấu Trúc Thư Mục

```mermaid
flowchart LR
    UI["Frontend (React 19 + Vite 8 :5173)"] <-->|"REST & WebSocket"| API["FastAPI Backend (:8000)"]
    API --> Facade["LearningApplication Facade"]
    Facade --> Ingest["DocumentRouter & SyllabusMerger"]
    Facade --> Runtime["Professor, Simulation & Critic Agents + SymPy"]
    Ingest --> Pool["Multi-Provider Key Pool & RPM Limiter"]
    Runtime --> Pool
    Facade --> Store["Qdrant + Neo4j / Local Disk"]
```

```text
.
├── main.py                        # Entrypoint khởi chạy máy chủ FastAPI (:8000)
├── api/                           # API REST, WebSocket streaming và quản lý API key trực tiếp
├── application/                   # Facade điều phối, nạp tài liệu phân tầng và gộp mục lục
├── agents/                        # Các agent Professor, Simulation và Critic
├── runtime/                       # Động cơ đa agent, ngăn xếp bài giảng, SymPy sandbox và sleep consolidator
├── orchestrator/                  # Pool nhiều key đa nhà cung cấp, bộ giới hạn RPM và thị giác đa phương thức
├── database/                      # Bộ tách tài liệu, kho hình 250 DPI, kết nối Qdrant và Neo4j
├── core/                          # Container phụ thuộc, schema dữ liệu, i18n và bộ lập lịch Graph-FSRS
├── config/                        # Cấu hình biến môi trường (.env)
├── frontend/                      # Giao diện React 19 + TypeScript + Tailwind + KaTeX (:5173)
├── docs/                          # Tài liệu kiến trúc, đặc tả giao diện và lộ trình World Model
├── promo/                         # Ảnh GIF minh họa cho README
└── tests/                         # Bộ kiểm thử unit và integration độc lập
```

---

## Kiểm Thử & Tài Liệu Liên Quan

Chạy bộ unit test backend độc lập không cần Docker hay API key ngoài.

```bash
pytest tests/unit -q
```

Kiểm tra lint và build gói sản phẩm frontend.

```bash
cd frontend
npm run lint && npm run build
```

Kiểm tra trạng thái backend và pool API key tại `GET http://localhost:8000/api/health`.

- [English README](../README.md)
- [Giới hạn hệ thống Base & Cách giải quyết (A–Z)](./base_limitations_and_solutions.md)
- [Kiến trúc chi tiết & Handover dự án](./HANDOVER.md)
- [Đặc tả giao diện UI (DESIGN.md)](./DESIGN.md)
- [Lộ trình nghiên cứu Learner World Model](./world-model/01_roadmap_v1_and_v2_pro_notes.md)
