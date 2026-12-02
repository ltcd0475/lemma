# <img src="../frontend/public/lemma-icon.svg" width="36" height="36" align="absmiddle" alt="Lemma" /> Lemma

[English](../README.md) | **Tiếng Việt**

**Lemma** là một người thầy kèm 1-1 thực thụ cho tài liệu của bạn, không phải một chatbot giải bài hộ.

Chatbot xả sẵn lời giải khiến bạn đọc tưởng hiểu nhưng gặp đề mới vẫn tắc, còn **Lemma** dẫn dắt từng bước trên bảng và rèn bạn tự giải được bài.

![Lemma Interactive Classroom Demo](../promo/your-learning-promo.gif)

---

## Điểm Nổi Bật

- Giảng từng bước ngắn trên bảng và dừng lại đúng chỗ mấu chốt cho bạn tự suy luận tiếp.
- Chủ động nhận ra lúc bạn bí và mở bảng nháp phụ vá ngay kiến thức nền mà không lộ đáp án.
- Chấm từng dòng nháp viết tay hoặc công thức và gạch chỉ đích danh bước biến đổi sai.
- Tự chạy vòng kiểm tra sâu bằng toán học ký hiệu để đảm bảo mọi phép biến đổi đều chính xác.
- Dựng mô phỏng tương tác trực tiếp trên bảng cho những công thức và vấn đề trừu tượng.
- Hỗ trợ khoanh vùng hỏi ngang ngay trên trang tài liệu mà không làm đứt mạch bài giảng chính.
- Hợp nhất nhiều định dạng giáo trình, slide và bài báo thành một lộ trình, tự nhắc ôn lại đúng chỗ hổng.

---

## Điểm Khác Biệt

| Chatbot & Công Cụ Đọc PDF Thông Thường | Người Thầy 1-1 Trên Lemma |
| :--- | :--- |
| Giải hộ cả trang văn bản khiến người học ảo giác đã hiểu bài | Dẫn dắt từng bước ngắn và dừng lại bắt bạn tự suy luận |
| Ngồi im chờ câu lệnh ngay cả khi bạn đang tắc tị | Chủ động phát hiện lúc bạn bí và bù đắp ngay kiến thức gốc |
| Đoán mò biến đổi toán hoặc chỉ so kết quả cuối cùng | Kiểm chứng bằng toán ký hiệu và gạch đỏ đúng dòng nháp sai |
| Trôi mất mạch bài chính mỗi khi bạn hỏi chen ngang | Tách câu hỏi phụ ra nháp riêng rồi quay về đúng bước đang học |
| Quên sạch lịch sử vấp ngã ngay sau khi đóng cửa sổ chat | Ghi nhớ lỗi sai thực tế và lên lịch ôn tập từ nền tảng yếu |

---

## Phù Hợp Với Ai

- Sinh viên học toán, khoa học máy tính, vật lý và kỹ thuật từ giáo trình hoặc slide bài giảng.
- Kỹ sư và nhà nghiên cứu cần bóc tách các bài báo khoa học nặng công thức một cách chắc chắn.
- Người tự học muốn có thầy kèm sát từng dòng nháp thay vì đọc lời giải thụ động từ chatbot.

---

## Chạy Nhanh

Lemma chạy cục bộ trên `Python 3.11+` và `Node.js 20+` không cần Docker, tích hợp sẵn chuyển ngữ `EN | VI` tức thì và năm giao diện dịu mắt.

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
