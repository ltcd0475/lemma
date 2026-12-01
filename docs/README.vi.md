# <img src="../frontend/public/lemma-icon.svg" width="36" height="36" align="absmiddle" alt="Lemma" /> Lemma

[English](../README.md) | **Tiếng Việt**

**Lemma** là nền tảng gia sư AI tương tác biến giáo trình, bài báo khoa học và slide bài giảng thành bài học từng bước có theo dõi trí nhớ.

Khác với các chatbot chỉ xuất văn bản một chiều không kiểm chứng, **Lemma** kiểm tra toán học bằng tính toán ký hiệu, ngăn AI tự bịa hồ sơ học viên và ghi nhớ chính xác phần bạn thực sự hiểu.

![Lemma Interactive Classroom Demo](../promo/your-learning-promo.gif)

---

## Điểm Nổi Bật

- Mọi bài giảng đều đi qua vòng kiểm tra sâu sau khi giảng dạy kết hợp tính toán ký hiệu để đảm bảo lời giải chính xác.
- Bạn có thể ngắt lời gia sư hỏi rẽ nhánh bất cứ lúc nào mà không làm đứt mạch chứng minh hay mất vị trí đang học.
- Hệ thống chỉ ghi nhận lỗi tư duy khi có bằng chứng trực tiếp từ câu trả lời, bài nháp hoặc thao tác của bạn.
- Chữ viết tay, công thức nháp và vùng cắt ảnh từ tài liệu đều đi thẳng vào quy trình chẩn đoán từng bước.
- Đồ thị tri thức giữ tách biệt các khái niệm dễ nhầm lẫn và ưu tiên ôn tập từ kiến thức nền còn hổng.
- Hệ thống âm thầm tổng hợp tiến độ lúc bạn nghỉ tay để các chương tiếp theo sẵn sàng ngay khi mở bài.
- Hỗ trợ học chung nhiều định dạng tài liệu nhanh chóng với chuyển ngữ `EN | VI`, năm giao diện dịu mắt và xoay vòng nhiều API key.

---

## Điểm Khác Biệt

| Chat AI & Trình Đọc PDF Thông Thường | Lemma |
| :--- | :--- |
| Dự đoán văn bản dễ sai dấu, sai công thức và thiếu kiểm chứng | Chạy vòng kiểm tra sâu sau khi giảng dạy bằng toán học ký hiệu |
| Mất mạch bài giảng mỗi khi bạn hỏi chen ngang ngoài lề | Tách câu hỏi phụ riêng biệt và quay lại đúng bước đang dừng |
| Tự đoán điểm yếu người học hoặc quên sạch sau mỗi buổi | Chỉ lưu lỗi sai có bằng chứng trực tiếp trên đồ thị tri thức |
| Hay gộp nhầm khái niệm đối lập khi nạp nhiều tài liệu | Giữ tách biệt khái niệm dễ nhầm với liên kết đối chiếu rõ ràng |
| Dễ nghẽn hoặc lỗi hạn mức khi xử lý tài liệu lớn | Xoay vòng linh hoạt nhiều API key và tự dự phòng model thị giác |

---

## Phù Hợp Với Ai

- Sinh viên học các môn toán, khoa học máy tính, vật lý hoặc kỹ thuật từ slide và giáo trình.
- Kỹ sư và người nghiên cứu đọc bài báo chuyên sâu cần suy luận từng bước được kiểm chứng.
- Người tự học muốn có điểm kiểm chứng chủ động, chấm nét nháp và ôn tập đúng chỗ hổng.

---

## Chạy Nhanh

Lemma chạy cục bộ trên `Python 3.11+` và `Node.js 20+` mà không cần cài Docker.

### 1. Tạo file `.env` ở thư mục gốc

Cấu hình **Google Gemini** để dùng đầy đủ đọc hình tài liệu và chấm chữ viết tay.

```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-3.5-flash
GOOGLE_API_KEY=your_api_key_1,your_api_key_2

LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```

> [!TIP]
> Điền nhiều API key cách nhau bằng dấu phẩy trong `.env` hoặc dán danh sách key tại **Hồ sơ → `AI & Keys`** để tự xoay vòng tải qua Gemini, OpenAI, Claude, DeepSeek, Groq và Ollama.

Bạn cũng có thể chạy ngoại tuyến bằng **Ollama**.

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

Mở `http://localhost:5173` trên trình duyệt, hoặc chạy `docker compose up -d` nếu muốn kết nối thêm container Qdrant và Neo4j.

---

## Kiến Trúc & Cấu Trúc Thư Mục

```mermaid
flowchart LR
    UI["Frontend Studio (:5173)"] <-->|"REST & WebSocket"| API["FastAPI Backend (:8000)"]
    API --> Facade["Application Facade"]
    Facade --> Ingest["Multi-Format Ingestion & Syllabus Builder"]
    Facade --> Agents["Tutor, Verifier & Simulation Agents"]
    Agents --> Memory["Evidence Guard & Graph-FSRS Memory"]
    Ingest & Agents --> Pool["Multi-Provider API Key Pool"]
    Facade --> Store["Qdrant + Neo4j / Local Disk"]
```

```text
.
├── main.py                        # Entrypoint khởi chạy FastAPI (:8000)
├── api/                           # API REST, WebSocket streaming và route quản lý API key
├── application/                   # Điều phối khóa học, nạp tài liệu và ghép mục lục
├── agents/                        # Các agent gia sư, mô phỏng, kiểm chứng và đánh giá
├── runtime/                       # Động cơ trạng thái giảng dạy, sandbox toán và tổng hợp nền
├── orchestrator/                  # Pool đa API key, điều tiết tốc độ và định tuyến thị giác
├── database/                      # Bộ tách tài liệu, kho ảnh, lưu trữ Qdrant và Neo4j
├── core/                          # Bộ lọc bằng chứng, lịch ôn FSRS và tiện ích song ngữ
├── config/                        # Cấu hình môi trường (.env)
├── frontend/                      # Giao diện React + TypeScript + KaTeX (:5173)
├── docs/                          # Tài liệu kiến trúc và hướng dẫn kỹ thuật
├── promo/                         # GIF minh họa cho README
└── tests/                         # Bộ kiểm thử backend độc lập
```

---

## Kiểm Thử & Tài Liệu Liên Quan

Chạy unit test backend độc lập không cần Docker hay API key ngoài.

```bash
pytest tests/unit -q
```

Chạy kiểm tra lint và build gói sản phẩm frontend.

```bash
cd frontend
npm run lint && npm run build
```

Xem trạng thái backend và chỉ số pool key tại `GET http://localhost:8000/api/health`.

- [English README](../README.md)
- [Giới hạn hệ thống Base & Cách giải quyết (A–Z)](./base_limitations_and_solutions.md)
- [Kiến trúc chi tiết & Handover dự án](./HANDOVER.md)
- [Đặc tả giao diện UI (DESIGN.md)](./DESIGN.md)
- [Lộ trình nghiên cứu Learner World Model](./world-model/01_roadmap_v1_and_v2_pro_notes.md)
