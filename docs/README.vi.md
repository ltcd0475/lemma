# <img src="../frontend/public/lemma-icon.svg" width="36" height="36" align="absmiddle" alt="Lemma" /> Lemma

[English](../README.md) | **Tiếng Việt**

**Lemma** là hệ thống gia sư AI có trạng thái (`stateful tutor runtime`) biến giáo trình, bài báo khoa học, slide bài giảng và tập bài tập thành bài học từng bước được kiểm chứng bằng toán học ký hiệu `SymPy` và trí nhớ đồ thị `Graph-FSRS`.

Chat AI thông thường chỉ dự đoán một bức tường chữ thụ động, mất toàn bộ mạch suy luận khi bạn hỏi chen ngang, thường đoán sai phép biến đổi đại số và quên sạch điểm yếu của bạn ngay sau phiên học. **Lemma** giải quyết tận gốc bằng ngăn xếp bài giảng có thể ngắt giữa chừng, cơ chế cắt ngữ cảnh chính xác theo vị trí playhead bạn đã đọc tới, bộ lọc bằng chứng nguyên văn chống AI tự bịa hồ sơ người học, và pool xoay vòng nhiều API key giữ nhịp học thông suốt.

![Lemma Interactive Classroom Demo](../promo/your-learning-promo.gif)

---

## Điểm Đột Phá Trong Kiến Trúc Cốt Lõi

- Câu ngắt lời của bạn viết lại những gì AI nghĩ nó đã kịp giảng. Khi bạn chen ngang giữa bài, **Lemma** chụp đúng phần chữ và các bước bảng bạn đã thực sự nhìn thấy tại playhead, xóa phần AI sinh dư chưa mở khỏi ngữ cảnh, tách câu hỏi rẽ nhánh sang khung phụ rồi thu gọn thành một câu tóm tắt để quay lại đúng bước đang dừng.
- Mọi biểu thức toán được tính kiểm chứng trước khi chốt câu trả lời. Thay vì đoán số theo xác suất ngôn ngữ, các agent chạy vòng lặp `ReAct` tối đa 3 nhịp vào sandbox `SymPy` và `NumPy` giới hạn AST an toàn (`2s` timeout, khóa mọi hàm hệ thống) kết hợp `CriticAgent` tự động vá lỗi cú pháp `KaTeX`.
- Gia sư không thể tự suy diễn lỗ hổng kiến thức của bạn. Mọi lỗi tư duy (`HAS_MISCONCEPTION`) hay phong cách học muốn ghi vào đồ thị đều phải qua `EvidenceGuard` đối chiếu trích dẫn nguyên văn từ tin nhắn, giấy nháp hoặc vùng bạn bấm trên hình (`"em quên / không biết"` không bao giờ bị ghi khống thành lỗi sai bản chất).
- Nét mực viết tay và hình sách gốc gắn chặt tọa độ vào quá trình suy luận. Khi chấm nháp canvas, hệ thống tự vẽ mã bước ngay dưới lớp mực đỏ để mô hình thị giác đọc trúng dòng bạn đang khoanh, còn bài tập hỏi trên hình vẽ tự phát hiện caption lộ đáp án để xén sạch `14%` dải chữ dưới ảnh ở độ phân giải `250 DPI`.
- Khái niệm dễ nhầm lẫn không bị gộp ẩu và ôn tập không mù cấu trúc. `AnchorEntityResolver` kết hợp vector nhúng với bộ chặn cặp đối lập (`L1` với `L2`, `BFS` với `DFS`, `Encoder` với `Decoder`) để tạo cạnh đối chiếu `VERSUS`, đồng thời `Graph-FSRS` tự lan truyền `0.35×` độ bền trí nhớ ngược về các khái niệm tiên quyết khi bạn làm tốt phần nâng cao.
- Trí nhớ tự hợp nhất lúc bạn nghỉ tay và chuẩn bị sẵn cầu nối cho chương sau. Sau `90s` ngưng tương tác hoặc khi chốt mục học, `SleepTimeConsolidator` chạy nền chưng cất lịch sử hội thoại, tỉa chu trình trên đồ thị tiên quyết và tính trước đoạn dẫn `AnticipatoryBridge` để lần mở bài tiếp theo phản hồi ở mức `0ms`.
- Tài liệu nhiều định dạng nạp xong khung học chỉ trong `~5s` mà không treo màn hình. Giáo trình PDF, slide (gồm cả parser nhị phân OLE2 thuần Python cho file `.ppt` cũ), Word và ghi chú được xử lý theo từng cửa sổ `≤4` trang, hỗ trợ nhảy cóc ưu tiên chương bạn bấm trước, chuyển `EN | VI` tức thì và 5 bộ màu dịu mắt.

---

## So Sánh Trực Diện

| Công Cụ Chat AI & Đọc PDF Thông Thường | Kiến Trúc Của Lemma |
| :--- | :--- |
| Một luồng cuộn phẳng dễ loãng hoàn toàn mạch chứng minh khi bạn hỏi rẽ nhánh | Ngăn xếp 4 tầng (`Sảnh → Mạch Chính → Khung Học → Nháp Phụ`) đồng bộ với playhead hiển thị |
| Giải toán bằng dự đoán chữ nên dễ sai dấu, sai đạo hàm và bỏ sót điều kiện | Chạy công cụ `SymPy` và `NumPy` trong AST sandbox ở vòng lặp `ReAct` kèm `CriticAgent` vá bảng |
| Hoặc quên sạch sau mỗi buổi học, hoặc tự bịa ra điểm yếu của học viên | Bộ lọc nguyên văn `EvidenceGuard`, worker hợp nhất lúc nghỉ và `Graph-FSRS` lan truyền tiên quyết |
| Chia đoạn mù làm gộp nhầm khái niệm đối lập và lộ đáp án ngay dưới ảnh | Đồ thị tri thức tách cặp đối lập (`VERSUS`), hotspot `250 DPI` và bộ xén caption chống lộ đáp án |
| Dễ sập giữa chừng vì lỗi `429` khi phân tích tài liệu PDF nhiều trang | Pool đa key phân bổ theo tải thực tế, cách ly key quá tải riêng biệt và tự chuyển dự phòng thị giác |

---

## Phù Hợp Với Ai

- Sinh viên khối ngành toán, khoa học máy tính, vật lý, kỹ thuật và dữ liệu cần học sâu từ slide rời rạc, giáo trình dày và tập bài tập.
- Kỹ sư và người nghiên cứu đọc bài báo khoa học hay AI muốn bóc tách từng bước chứng minh được kiểm tra chính xác bằng công cụ đại số.
- Người tự học một mình muốn có các điểm kiểm chứng chủ động, nhận xét thẳng vào nét nháp và lịch ôn tập theo đúng lỗ hổng thực tế.

---

## Chạy Nhanh

Lemma cần `Python 3.11+` và `Node.js 20+`. Cơ chế lưu trữ cục bộ (`data/` và `storage/`) hoạt động ngay mà không bắt buộc cài Docker.

### 1. Tạo file `.env` ở thư mục gốc

Cấu hình **Google Gemini** để dùng đầy đủ thị giác đa phương thức đọc PDF và chấm mực vẽ tay.

```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-3.5-flash
GOOGLE_API_KEY=your_api_key_1,your_api_key_2

LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```

> [!TIP]
> Bạn có thể thêm nhiều API key để tránh nghẽn giới hạn tốc độ và đẩy nhanh quá trình đọc tài liệu song song. Hãy ngăn cách các key bằng dấu phẩy trong `.env` (`GOOGLE_API_KEY=key_1,key_2,key_3`) hoặc dán danh sách key ngay trong ứng dụng tại mục **Hồ sơ → `AI & Keys`**. Lemma tự chia tải qua các key đang khỏe, cách ly key dính `429` mà không ngắt bài học, cho phép tách riêng model đọc sách và model giảng bài, tự mượn model thị giác khi cần và hỗ trợ Gemini, OpenAI, Claude, DeepSeek, Groq cùng Ollama local.

Bạn cũng có thể chạy ngoại tuyến hoàn toàn bằng **Ollama**.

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

Mở `http://localhost:5173` trên trình duyệt. Chỉ chạy `docker compose up -d` nếu bạn muốn đồng bộ hai chiều với **Qdrant** (`:6333`) và **Neo4j** (`:7474` / `:7687`) trong container.

---

## Kiến Trúc Hệ Thống

```mermaid
flowchart LR
    UI["Frontend Studio (React 19 + Vite 8 + Playhead Stepper)"] <-->|"REST & WebSocket Telemetry"| API["FastAPI Server (:8000)"]
    API --> Facade["LearningApplication Facade"]
    Facade --> Ingest["Multimodal Router, Contrast Resolver & Syllabus Merger"]
    Facade --> Runtime["Call-Stack Runtime, Professor, Simulation & Critic + SymPy ReAct"]
    Runtime --> Memory["EvidenceGuard, SleepTimeConsolidator & Graph-FSRS"]
    Ingest & Runtime --> Pool["Multi-Provider Key Pool & Sliding-Window Limiter"]
    Facade --> Store["Dual-Mode Qdrant + Neo4j / Local Disk"]
```

```text
.
├── main.py                        # Entrypoint khởi chạy FastAPI (:8000)
├── api/                           # API REST, WebSocket streaming và quản lý pool API key trực tiếp
├── application/                   # Facade điều phối, nạp cửa sổ <=4 trang và gộp mục lục theo Kahn DAG
├── agents/                        # Các agent Professor, Simulation, Critic, Quiz, Grader, Graph và Memory
├── runtime/                       # Động cơ call-stack, cắt ngữ cảnh playhead, SymPy sandbox và sleep worker
├── orchestrator/                  # KeyPoolManager đa nhà cung cấp, rate limiter cửa sổ trượt và thị giác
├── database/                      # Bộ tách đa định dạng, kho ảnh 250 DPI, EntityResolver, Qdrant và Neo4j
├── core/                          # EvidenceGuard, thuật toán Graph-FSRS, chống lộ đáp án hình vẽ và i18n
├── config/                        # Cấu hình Pydantic Settings (.env)
├── frontend/                      # Giao diện Quiet Monograph, bảng nháp mực canvas, Sandbox và bộ icon SVG
├── docs/                          # Tài liệu kiến trúc kỹ thuật, đặc tả UI và ghi chú nghiên cứu G-LWM
├── promo/                         # GIF minh họa cho README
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

Kiểm tra trạng thái hệ thống và telemetry của pool key tại `GET http://localhost:8000/api/health`.

- [English README](../README.md)
- [Giới hạn hệ thống Base & Cách giải quyết (A–Z)](./base_limitations_and_solutions.md)
- [Kiến trúc chi tiết & Handover dự án](./HANDOVER.md)
- [Đặc tả giao diện UI (DESIGN.md)](./DESIGN.md)
- [Lộ trình nghiên cứu Learner World Model](./world-model/01_roadmap_v1_and_v2_pro_notes.md)
