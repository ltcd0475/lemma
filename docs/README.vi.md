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
- Kiểm tra phép biến đổi bằng toán học ký hiệu và rà từng bước giảng với giáo trình trước khi bạn dựa vào nó.
- Dựng mô phỏng tương tác trực tiếp trên bảng cho những công thức và vấn đề trừu tượng.
- Hỗ trợ khoanh vùng hỏi ngang ngay trên trang tài liệu mà không làm đứt mạch bài giảng chính.
- Hợp nhất nhiều định dạng giáo trình, slide và bài báo thành một lộ trình, tự nhắc ôn lại đúng chỗ hổng.
- Biến mỗi môn học thành một Project Studio gắn theo chương, bạn tự viết sản phẩm và nhận nhận xét theo rubric đối chiếu giáo trình.
- Chủ động hỏi han khi bạn ngồi im, gợi ý bài kế tiếp, cột mốc Project hay thẻ ôn đến hạn và mở ngay chỉ với một cú bấm.

---

## Điểm Khác Biệt

| Chatbot & Công Cụ Đọc PDF Thông Thường | Người Thầy 1-1 Trên Lemma |
| :--- | :--- |
| Giải hộ cả trang văn bản khiến người học ảo giác đã hiểu bài | Dẫn dắt từng bước ngắn và dừng lại bắt bạn tự suy luận |
| Ngồi im chờ câu lệnh ngay cả khi bạn đang tắc tị | Chủ động phát hiện lúc bạn bí và bù đắp ngay kiến thức gốc |
| Đoán mò biến đổi toán hoặc chỉ so kết quả cuối cùng | Kiểm chứng bằng toán ký hiệu và gạch đỏ đúng dòng nháp sai |
| Trôi mất mạch bài chính mỗi khi bạn hỏi chen ngang | Tách câu hỏi phụ ra nháp riêng rồi quay về đúng bước đang học |
| Quên sạch lịch sử vấp ngã ngay sau khi đóng cửa sổ chat | Ghi nhớ lỗi sai thực tế và lên lịch ôn tập từ nền tảng yếu |
| Viết hộ bài luận hay chứng minh khi bị nhờ | Phản biện bản nháp của chính bạn theo rubric, không bao giờ viết hộ |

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
flowchart TB
    subgraph Client["Studio (:5173)"]
        UI["Bảng, Giáo trình, Nháp, Bản đồ, Ôn tập, Project Studio"]
    end

    subgraph Guards["Runtime Tất Định (:8000)"]
        Gate["Cổng chủ động: 3 chế độ, 0 token"]
        Bus["UI Action Bus: 67 ops định kiểu, 2 tầng, K_max = 3"]
        Stack["Ngăn xếp hội thoại: Sảnh, Trunk, Section Pop, Nhánh phụ"]
        Sandbox["Sandbox AST toán: SymPy + NumPy"]
        EvGuard["Bộ lọc bằng chứng nguyên văn"]
    end

    subgraph Team["BlackboardState dùng chung"]
        Prof["Professor: nhịp giảng Socratic + công cụ ReAct"]
        Critic["Critic: sửa, kiểm chứng, bắc cầu"]
        Sim["Simulation: phòng thí nghiệm canvas"]
        Ctx["Graph + Memory: nạp ngữ cảnh song song"]
    end

    subgraph Assess["Các đường chấm bài"]
        Scratch["Quan sát bản nháp"]
        Check["Thang checkpoint"]
        Quiz["Quiz + Grader"]
    end

    subgraph Store["Tri thức & Trí nhớ"]
        Merger["Bộ hợp nhất giáo án"]
        DB["Qdrant: mục + câu hỏi HyDE | Neo4j: đồ thị 7 loại cạnh"]
        FSRS["FSRS-4.5 + tín dụng tiên quyết"]
        Sleep["Sleep-Time Consolidator"]
    end

    Pool["KeyPool: 6 provider, RPM theo key, failover"]

    UI <-->|"REST + WebSocket"| Gate & Bus & Stack
    Stack --> Prof
    Ctx --> Prof
    Prof <--> Critic
    Prof --> Sim
    Prof --> Sandbox
    Scratch & Check --> Sandbox
    Scratch & Check & Quiz --> EvGuard
    EvGuard --> DB & FSRS
    Merger --> DB
    DB --> Ctx
    Sleep --> DB
    Prof & Critic & Sim --> Pool
```

```text
.
├── main.py                        # Entrypoint khởi chạy FastAPI (:8000)
├── api/                           # 7 router: môn học/tài liệu, chat, người học & FSRS, Project Studio, API key, health, WebSocket
├── application/                   # Facade, nạp tài liệu, hợp nhất giáo án, nhận diện ngành, đổi chế độ và Project Studio
├── agents/                        # Các agent professor, critic, mô phỏng, quiz, chấm điểm, đồ thị, trí nhớ và supervisor
├── runtime/                       # Runtime ngăn xếp hội thoại, cổng chủ động, UI Action Bus, công cụ ReAct và tổng hợp nền
├── orchestrator/                  # Pool API key đa provider, giới hạn RPM theo key và dịch vụ LLM
├── database/                      # Định tuyến định dạng, kiểm số trang, hợp nhất thực thể, Qdrant và Neo4j có bản local
├── core/                          # Schema, bộ lọc bằng chứng, lịch ôn FSRS-4.5 và song ngữ
├── config/                        # Cấu hình môi trường (.env)
├── frontend/                      # Studio React + TypeScript + KaTeX (:5173)
├── ppcm_research/                 # Gói nghiên cứu độc lập Pre-Play Causal Memory
├── docs/                          # Tài liệu kiến trúc, thiết kế và Learner World Model
├── promo/                         # GIF minh họa cho README
└── tests/                         # Unit test backend, E2E tầng 1-5 (tầng trình duyệt dùng Playwright) và bộ khung đánh giá
```

---

## Kiến Trúc Hệ Thống & Nghiên Cứu

Phần lớn gia sư AI để một mô hình xác suất cầm lái rồi tin rằng prompt sẽ giữ cho phép biến đổi toán, thao tác giao diện và hình dung của nó về học sinh luôn đúng. Lemma đảo quyền điều khiển. Mã tất định quyết định **khi nào** mô hình được nói, **khẳng định nào** về toán hay về người học vượt qua kiểm chứng, và **trạng thái nào** của không gian học nó được phép chạm vào. LLM chỉ lo phần sư phạm bên trong các giới hạn đó.

### 1. Đội Tutor–Critic trên một blackboard chung

Điều phối đội Professor–Critic–Simulation trên một `BlackboardState` dùng chung, neo vào mục tài liệu vừa truy hồi và đồ thị tiên quyết (`agents/`, `runtime/agent_runtime.py`):

- **Professor** giảng từng nhịp lên bảng phấn có DSL 17 thao tác (`write_eq`, `transform_eq`, `trace_step`, `fill_blank`, `pin_figure`, `pin_simulation`, ...) kèm điểm dừng Socratic, gọi bốn công cụ ReAct ngay giữa luồng (`verify_math`, `diagnose_gap`, `lookup_section`, `inspect_project_studio` chỉ đọc; tối đa 3 bước mỗi lượt) và dựng mô phỏng ngay trong bài.
- **Critic** chạy sau mỗi nhịp giảng chính: sửa KaTeX lỗi ngay trên bảng, đối chiếu bản nháp với nguồn vừa truy hồi và các kiến thức tiên quyết người học chưa có, rồi duyệt, bổ sung một đoạn bắc cầu, thay bằng bản đính chính, hoặc yêu cầu chạy lại. Tối đa một lượt sửa tiếp theo, nên vòng kiểm chứng không bao giờ lặp vô hạn.
- **Simulation** biên dịch phòng thí nghiệm tham số HTML5/Canvas lên bảng; telemetry thanh trượt sau khi đã ổn định (chờ `2s`, cooldown `45s`) quay lại làm chất liệu gợi mở tại các điểm tới hạn.
- **Graph** và **Memory** nạp song song ngữ cảnh tiên quyết và trí nhớ hội thoại trước khi Professor lên tiếng. **Supervisor** viết bằng Python thuần, gắn nhãn chế độ làm việc mà không gọi LLM.

Việc chấm bài tách thành ba đường ưu tiên tất định thay vì một LLM chấm chung:

- **Quan sát bản nháp** (`RuntimeEngine.observe_student_scratchpad`) xem từng dòng gõ máy hoặc nét viết tay, dùng SymPy cho chuỗi `=` và `=>`, rồi đánh dấu từng dòng hợp lệ hoặc gạch đỏ. Cờ báo lỗi chỉ được giữ khi trích dẫn mô hình đưa ra xuất hiện nguyên văn trong dòng của học sinh; ngược lại bị loại như một ảo giác.
- **Thang checkpoint** (`MultiAgentRuntime.resume_learning`) chấm ô trống bằng khớp chính xác hoặc tương đương SymPy. Lần sai 1 nhận gợi ý; lần 2, hoặc `35s` loay hoay, chạy `diagnose_gap` rồi mở frame ôn nhanh bên lề hoặc giàn giáo ngay trong bài; lần 3 lộ đáp án và đi tiếp. Câu trả lời bằng cách bấm vùng hình được chấm theo dung sai tâm (±40 trên lưới 0–1000) hoặc IoU ≥ 0.15.
- **Chấm quiz** hoàn toàn tất định (ngưỡng đạt `0.75`); phương án nhiễu người học đã chọn chính là trích dẫn bằng chứng cho lỗi hiểu sai được ghi lại.

Mọi phép kiểm tra ký hiệu chạy trong sandbox AST giới hạn (`runtime/react_tools.py`): tối đa `120` nút AST và `600` ký tự, timeout `2.0s`, cấm import, dunder, lambda, định nghĩa hàm/lớp, vòng lặp và `try`/`with`. Hai biểu thức tương đương khi `simplify(a - b) == 0` hoặc sai khác số học dưới `1e-4`.

### 2. Trí nhớ người học không thể bị ghi bằng phỏng đoán

- **Hợp đồng bằng chứng nguyên văn** (`core/evidence_guard.py`). Gia sư chạy lâu dài thường trôi lệch khi suy đoán của mô hình về *lý do* học sinh ngập ngừng bị lưu thành sự thật. Lemma chuẩn hóa văn bản (NFKC, gạch nối, dấu nháy, ký hiệu LaTeX, khoảng trắng) và chỉ ghi cạnh `HAS_MISCONCEPTION` khi khẳng định đi kèm trích dẫn nguyên văn từ tin nhắn, dòng nháp, ô trống, cú bấm vùng hình, phương án nhiễu đã chọn hoặc bản nháp Project Studio của người học. Câu như *"em quên rồi"* hay *"I don't know"* được xếp vào lỗ hổng chưa học, không bao giờ thành lỗi hiểu sai. Cùng bộ lọc này chặn các cập nhật phong cách học trong lúc tổng hợp nền.
- **FSRS-4.5 gắn với đồ thị** (`core/fsrs_scheduler.py`). Bộ lập lịch 19 tham số dùng đường quên dạng lũy thừa

  $$R(t, S) = \left(1 + \frac{t}{9S}\right)^{-1}$$

  và một thẻ đến hạn khi quá hạn, đang mang lỗi hiểu sai, hoặc $R$ tụt dưới $0.90$. Lỗi hiểu sai đã xác minh kích hoạt một lần "quên" ngay lập tức (ôn lại sau 10 phút). Khi người học vượt qua một khái niệm phụ thuộc với mức tăng độ bền $\Delta S > 0$, mỗi khái niệm tiên quyết cách 1 cạnh đã học và không có lỗi hiểu sai nhận tín dụng ngầm

  $$\Delta S_{\text{prereq}} = \min\big(1.5\,S_{\text{prereq}},\ \max(0.15,\ 0.35\,\Delta S)\big)$$

  nhờ vậy lịch ôn bắt đầu từ nền yếu nhất thay vì bắt ôn lại thứ mà thành công ở tầng trên đã chứng minh.
- **Tính toán lúc nghỉ** (`runtime/sleep_consolidator.py`). Một worker chạy trong tiến trình, có debounce, không cần hàng đợi ngoài, kích hoạt khi xong bài, nghỉ `90s` hoặc ngắt kết nối. Nó hợp nhất hồ sơ người học, tính sẵn ghi chú cầu nối cho mục kế tiếp để mở ngay lập tức, và cắt các vòng tự trỏ và chu trình 2 cạnh trên `PREREQUISITE_OF`.

### 3. Hội thoại là một ngăn xếp lời gọi

Trạng thái hội thoại là một ngăn xếp tường minh chứ không phải một luồng chat phẳng (`runtime/agent_runtime.py`, `frontend/src/utils/tutorStreamBlocks.ts`):

| Tầng | Phạm vi | Vòng đời |
| :--- | :--- | :--- |
| Sảnh chính | Cố vấn học tập xuyên môn | Mỗi lượt vào |
| Frame 0: Course Trunk | Cả môn: mốc đã chốt, bài đang gác, hỏi đáp toàn môn | Theo môn |
| Frame 1: Section Pop | Một mục học và các lát cắt nguồn đã hợp nhất | Lưu thành `LessonSession` trong đồ thị, bài tạm dừng không giữ RAM và sống sót qua khởi động lại |
| Frame 2: Nhánh phụ | Một câu hỏi làm rõ trên tờ bảng riêng `sheet_side_*` | Tới khi pop |

`POP_STACK_FRAME` nén nhánh phụ thành một câu tóm tắt bàn giao rồi khôi phục bài cha đúng bước đang dừng. Nếu người học ngắt lời khi gia sư còn đang giảng, phần lời và nét bảng chưa hiện được cắt thành "đuôi chưa nói" và câu hỏi được trả lời ngay trong mạch hoặc trong nhánh phụ. Câu hỏi cần nhiều hơn mục hiện tại sẽ leo lên Course Trunk (qua dò vector hoặc sentinel `[[ESCALATE_GLOBAL]]` do mô hình phát ra), bài đang tạm dừng không bị đụng tới.

### 4. Chủ động không tốn token, điều khiển giao diện không viết hộ

- **Cổng 0-token** (`evaluate_proactive_gate`, `runtime/telemetry_observer.py`). Các luật thuần trên telemetry WebSocket quyết định có cần hỏi tới LLM hay không:
  1. `FLOW_PROTECTED`: đang gõ nhanh hơn `15` ký tự/phút, đang vẽ, đang soạn tin nhắn hoặc đang trong bài giảng. Lemma im lặng.
  2. `COLD_START_STALL`: `12s` không có tương tác nào ở Sảnh chính hoặc Course Trunk, một lần mỗi lượt vào. Gợi ý được xếp hạng tất định: bài đang gác, cột mốc Project đang mở, thẻ ôn đến hạn, mục chưa học kế tiếp. Chế độ này được xét trước chế độ bế tắc nên không bao giờ bị che khuất.
  3. `WHEEL_SPINNING`: `>= 5` lần đổi tab trong `60s` mà bản nháp không dài thêm, `>= 2` lần nộp vẫn thiếu tiêu chí rubric, hoặc `>= 2` lần đổi đáp án trong quiz.

  Các quan sát ngầm (ngập ngừng khi làm quiz, bấm vào nút đang có lỗi hiểu sai, ở lại một trang khó `>= 45s`) bị giới hạn theo dấu vân tay (`180s`), theo phiên (`90s`) và tối đa 6 lần mỗi phiên.
- **Điều khiển giao diện định kiểu và hoàn tác được** (`runtime/ui_action_bus.py`, `frontend/src/hooks/useUIActionBus.ts`). Agent điều khiển giao diện qua 67 thao tác định kiểu: 54 thao tác Tầng 1 áp dụng ngay kèm Undo 1 chạm (ngăn xếp 10), 13 thao tác Tầng 2 chờ xác nhận rõ ràng (kho chờ gắn với phiên, người dùng và mã thao tác, TTL `300s`), và 4 thao tác Tầng 1 tự nâng lên cần xác nhận khi có nguy cơ ghi đè việc đang làm. Hướng dẫn nhiều bước chạy theo vòng giới hạn `Observe -> UI_ACTION -> UI_ACTION_RESULT đã lắng -> Continue` với $K_{\max} = 3$ bước, dừng khi lặp chữ ký thao tác, gặp thao tác mở bài, hoặc khi có `HUMAN_BARGE_IN`; tín hiệu này chỉ bật trong lúc vòng lặp đang chạy và chỉ khi người học có chủ đích (gõ chat, gõ bản nháp, tự đổi tab, bấm Undo hoặc Stop), không bao giờ vì rê chuột hay cuộn trang.
- **Chống viết hộ từ cấu trúc.** Gọi $A_{\mathrm{agent}}$ là tập thao tác agent được dùng và $A_{\mathrm{edit}}$ là tập thao tác ghi vào sản phẩm của người học. Lemma cưỡng chế $A_{\mathrm{agent}} \cap A_{\mathrm{edit}} = \emptyset$ ở ba lớp: 12 thao tác viết hộ bị bus loại bỏ, các trường như `draft_content`, `status`, `passed` bị gỡ khỏi thao tác Project Studio, và các route REST của Project Studio trả `403` cho tác nhân tutor. Agent chỉ được đọc bản nháp (`inspect_project_studio`). Nhận xét rubric chỉ được tính khi cả trích dẫn từ bản nháp học sinh lẫn trích dẫn từ giáo trình đều qua bộ lọc bằng chứng, kèm kiểm tra SymPy khi có toán và gợi ý chống lộ đáp án 3 mức.

### 5. Một giáo án từ nhiều nguồn

- **Nạp tài liệu** (`database/document_router.py`, `application/ingestion_service.py`). PDF được Gemini dựng cấu trúc `Chương > Mục > Tiểu mục`, sau đó `PageBoundsValidator` tất định ép $1 \le \text{start} \le \text{end} \le \text{total}$, trang bắt đầu đơn điệu, mục cha bao mục con và không rơi trang nào. Mỗi mục được làm giàu theo cửa sổ tối đa 4 trang (Markdown KaTeX, hình cắt ở 250 DPI, nhịp giảng, đồ thị khái niệm). Mỗi mục lưu đúng một lần trong Qdrant và được đánh chỉ mục bằng câu hỏi HyDE song ngữ (3 VI + 3 EN mỗi mục trên đường thị giác) làm vector con trỏ về mục cha (`paraphrase-multilingual-MiniLM-L12-v2`, 384 chiều). Hỗ trợ `.pptx`, `.docx` có công thức OMML và `.ppt` đời cũ (parser OLE2 thuần Python).
- **Hợp nhất** (`application/syllabus_merger.py`). Lát cắt từ giáo trình, slide, bài báo và phiếu bài tập được gán vai `skeleton`, `deep_theory` hoặc `practice`, chấm điểm theo cặp (tiêu đề trùng hoặc viết tắt, Jaccard tiêu đề, độ trùng thực thể, cosine embedding) và gom cụm bằng union-find tham lam theo điểm giảm dần. Hai bất biến luôn đúng: một cụm không bao giờ chứa hai lát cắt cùng file, và **Sibling Contrast Guard** được kiểm lại trên mọi cặp thành viên trước khi hợp, nên BFS không bao giờ bị gộp với DFS, Ridge không bao giờ bị gộp với Lasso. Các cụm được sắp bằng thuật toán Kahn trên cạnh `PREREQUISITE_OF` xuyên tài liệu nhưng không cạnh nào được đảo thứ tự mục mà chính tác giả đã viết.
- **Kiểm tra lỗ hổng trước buổi giảng** (`RuntimeEngine.inspect_section_prerequisites`). Kiến thức tiên quyết chưa học được tìm bằng duyệt ngược `PREREQUISITE_OF` (độ sâu 2), loại các khái niệm thuộc chính mục đó hoặc chỉ xuất hiện ở mục sau trong giáo án, để trang mở đầu không bao giờ bị chặn bởi khái niệm của chương cuối.

### 6. Chạy cục bộ và chịu được giới hạn quota

- **Pool API key** (`orchestrator/key_pool.py`). Sáu provider (Gemini, OpenAI, Claude, DeepSeek, Groq, Ollama). Mỗi lời gọi chọn key chưa chạm trần cửa sổ, có ít request đang bay nhất và tải 60 giây thấp nhất, hòa thì xoay vòng. `401/403` đánh dấu key hỏng, hết quota ngày hoặc hết tiền thì cách ly một giờ, `429` và lỗi `5xx` cho key nghỉ và chuyển ngay sang key khác nếu có key sẵn sàng. Luồng stream chỉ đổi key trước token đầu tiên nên người học không bao giờ thấy câu trả lời bị bắt đầu lại giữa chừng. Đầu vào ảnh và PDF tự chuyển sang provider có thị giác (`gemini -> openai -> claude`).
- **Không cần Docker.** Qdrant nhúng (`data/qdrant_local`) và bản chụp đồ thị JSON (`data/graph_local.json`) phục vụ mọi lượt đọc ghi khi offline, được ghi kép khi Qdrant và Neo4j từ xa sẵn sàng, và đồng bộ hai chiều khi kết nối lại.

### 7. Không gian nghiên cứu: Pre-Play Causal Memory & Learner World Models

`ppcm_research/` là gói nghiên cứu độc lập, không phụ thuộc thư viện ngoài (ứng dụng không import), nghiên cứu **Pre-Play Causal Memory (PPCM)** như một lựa chọn thay cho nén ngữ cảnh mất mát và truy hồi vector phẳng trên chân trời dài ($T = 20 \dots 1000$). Gói kết hợp nhật ký chỉ-ghi-thêm `EpisodicLog` với `CausalStateGraph` (xuất tensor PyG), trong đó `AnalyticalCausalWorldModel` ghép điều kiện tiên quyết bằng Noisy-AND và các lời giải thích thay thế bằng Noisy-OR, rồi xếp hạng ký ức theo $\mathrm{Score}(e_k \mid q_t) = \mathrm{Need}_t(V_k) \times \mathrm{Gain}(e_k)$. Lập luận cận Fano hình thức và phép kiểm Monte-Carlo nằm ở `ppcm_research/docs/` và `ppcm_research/experiments/`. `docs/world-model/` đặc tả Graph-Grounded Learner World Model (G-LWM) sẽ thay cho cách xếp hạng lỗ hổng bằng luật hiện nay.

---

## Kiểm Chứng, Đánh Giá & Tài Liệu Liên Quan

Bộ unit test backend (387 test: hợp đồng bằng chứng, sandbox AST, lan truyền FSRS, tôpô giáo án, cổng chủ động, UI Action Bus, ngăn xếp hội thoại), chạy offline không cần API key:

```bash
pytest tests/unit -q
```

Lint frontend, bộ test hợp đồng (75 test trong 23 suite) và build sản phẩm:

```bash
cd frontend
npm run lint && node --experimental-strip-types --test tests/*.test.ts && npm run build
```

Bộ test nghiên cứu PPCM và mô phỏng Định lý 5.1:

```bash
python -m pytest ppcm_research/tests -q
python ppcm_research/experiments/verify_theorem_5_1.py
```

Các tầng E2E trình duyệt (Playwright) nằm ở `tests/e2e/` và cần chạy cả hai server. Trạng thái backend và pool key: `GET http://localhost:8000/api/health`.

- [English README](../README.md)
- [Giới hạn hệ thống Base & Cách giải quyết (A–Z)](./base_limitations_and_solutions.md)
- [Kiến trúc chi tiết & Handover dự án](./HANDOVER.md)
- [Đặc tả giao diện UI (DESIGN.md)](./DESIGN.md)
- [Kiến trúc nạp dữ liệu, chunking & Graph-RAG](./kien-truc-data-ingestion-chunking-graphrag.md)
- [Báo cáo kiến trúc Agent LLM chủ động](./bao-cao-kien-truc-agent-llm-chu-dong-lemma.md)
- [Pre-Play Causal Memory Engine](./preplay_causal_memory_engine.md)
- [Mệnh đề 5.1 PPCM: chứng minh hình thức](../ppcm_research/docs/01_theorem_5_1_formal_proof.md)
- [Lộ trình nghiên cứu Learner World Model](./world-model/01_roadmap_v1_and_v2_pro_notes.md)
- [Đặc tả G-LWM v1](./world-model/02_g_lwm_v1_specification.md)
