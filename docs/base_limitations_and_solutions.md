# Tổng Hợp Giới Hạn Hệ Thống Base & Giải Pháp Của Lemma (A–Z)

Tài liệu đối chiếu ngắn gọn từ A đến Z các giới hạn cố hữu của một hệ thống **AI Tutor / Naive RAG / Chat-with-PDF thông thường (Base)** và cách **Lemma** giải quyết ở từng khâu. Mọi đường dẫn bên dưới trỏ tới mã nguồn đang chạy.

---

## Bảng Tóm Tắt Nhanh (A → Z)

| Khâu | Hệ thống Base bình thường | Giải pháp của Lemma |
| :--- | :--- | :--- |
| **1. Bóc tách tài liệu** | Cắt chunk mù theo số token, vỡ công thức/bảng biểu/2 cột | Định tuyến đa phương thức theo loại tài liệu (`PAPER`/`BOOK`/`SLIDE`) + tái tạo KaTeX |
| **2. Số trang & chung trang** | LLM tự bịa số trang hoặc nhân đôi text khi nhiều mục chung trang | `PageBoundsValidator` chặn biên toán học + tách ranh giới cùng trang |
| **3. Hình vẽ & sơ đồ** | Mù hình ảnh hoặc cắt lệch trang, mất ngữ cảnh | `box_2d` + `hotspots` chuẩn `0..1000`, map `page_offset`, cắt ảnh `250 DPI` |
| **4. Mục dài & chờ Nạp** | Ghi đè `parent_id` trong Vector DB, treo UI chờ nạp cả cuốn | Gộp `_consolidate_sections`, cửa sổ `<= 4` trang, Instant-Start `~5s` + nhảy VIP |
| **5. Đồ thị Tri thức (KG)** | Nút trùng lặp (`SVM` vs `Máy vector hỗ trợ`) hoặc gộp nhầm (`L1` vs `L2`) | `AnchorEntityResolver` + Sibling Contrast Guard sinh cạnh `VERSUS` |
| **6. Học nhiều tài liệu** | Học rời từng file, lặp kiến thức trùng, đụng độ số trang | **Course Workspace** & **Giáo án Hợp nhất** (`source_slices` + khóa kép) |
| **7. Điều phối Hội thoại** | 1 luồng chat phẳng gây loãng mạch giảng, phải bật/tắt phạm vi | Kiến trúc 4 tầng (`Sảnh → Mạch Chính → Section Pop → Nháp`) + Call-Stack `PUSH/POP` |
| **8. Sư phạm & Giữ nhịp** | Đổ tường chữ 1 chiều, cắt ngang phép chứng minh | `TeachingBeat` ngữ nghĩa, 2 chế độ (`Chuyên sâu`/`Cấp tốc`), Socratic & ngắt giữa chừng |
| **9. Bảng & Thực hành** | Chatbox thụ động, tách rời giáo trình/mô phỏng | Lớp học 6 bề mặt `[[BOARD]]`, Magic Lens, **Nháp của em** + chấm mực đỏ/xanh, **Project Studio** |
| **10. Toán học chính xác** | Đoán token dễ sai đại số, đạo hàm, ma trận | 4 công cụ ReAct `[[TOOL_CALL]]`, trong đó `verify_math` chạy `SymPy` + `NumPy` whitelist AST |
| **11. Đa ngôn ngữ `VI \| EN`** | Khóa cứng 1 ngôn ngữ hoặc dịch nát mục lục gốc | Giữ nguyên mục lục gốc, sinh sẵn `3 VI + 3 EN` HyDE lúc nạp, đổi UI/Đồ thị `0ms` |
| **12. Trí nhớ & Ôn tập** | Quên sạch qua hôm sau; Flashcard mù quan hệ tiên quyết | Unified Tri-Graph + `SleepTimeConsolidator` + **Graph-FSRS** lan truyền tiên quyết |
| **13. Hạ tầng & Quota API** | Lệ thuộc Docker cứng; dính bão `429 RPM`/`503` khi chạy song song | Dual-Mode Local (`data/`) + **KeyPool đa nhà cung cấp** (6 provider, xoay key, cách ly key lỗi) + RPM cửa sổ trượt theo từng key |
| **14. Chủ động & Điều khiển UI** | Hoặc im lặng chờ lệnh, hoặc gọi LLM theo timer gây phiền và tốn token | Cổng 0-token 3 chế độ + **UI Action Bus** 67 ops 2 tầng, Undo 1 chạm, vòng kín tối đa 3 bước, `HUMAN_BARGE_IN` |
| **15. Viết hộ bài** | Chatbot viết luôn bài luận/chứng minh khi được nhờ | Anti-Ghostwriting tại biên schema + rubric hai trích dẫn kiểm bằng `EvidenceGuard` + `SymPy` |

---

## A. Nạp & Bóc Tách Học Liệu Đa Định Dạng (Ingestion & Spatial Grounding)

1. **Cắt văn bản mù bố cục & vỡ công thức/bảng biểu**
   - *Giới hạn Base:* Dùng splitter độ dài cố định hoặc regex cứng làm đứt gãy chứng minh toán, nát bảng biểu, lẫn cột ở paper 2 cột và bỏ sót Speaker Notes của slide.
   - *Giải pháp:* [document_router.py](../database/document_router.py) kết hợp [gemini_extractor.py](../database/gemini_extractor.py) phân loại `PAPER` / `BOOK` / `SLIDE`; giữ nguyên cấu trúc bảng/GroupShape/`<m:oMath>` ở `.ppt`/`.pptx`/`.docx`; tái tạo KaTeX + Markdown 1 lượt qua `analyze_section_multimodal` trong [llm_service.py](../orchestrator/llm_service.py) và tự dự phòng `MathAwareDocumentProcessor` khi chạy offline.

2. **Ảo giác số trang & nhân đôi nội dung khi chung trang**
   - *Giới hạn Base:* LLM hay đoán nhầm `start_page > end_page`, lệch tổng số trang hoặc copy nguyên chữ cả trang cho 2–3 mục nhỏ cùng nằm trên 1 trang vật lý.
   - *Giải pháp:* [page_validator.py](../database/page_validator.py) ép ràng buộc tất định `1 <= start_page <= end_page <= total_pages`, giữ tính đơn điệu, bao phủ cha-con và bật `is_same_page` để chẻ sạch văn bản theo đúng tiêu đề mục trên cùng trang.

3. **Bỏ sót hình vẽ hoặc cắt ảnh lệch tọa độ**
   - *Giới hạn Base:* RAG chỉ đọc text nên bỏ qua kiến trúc/đồ thị, hoặc cắt ảnh sai trang do nhầm chỉ số trang cục bộ với số trang toàn sách.
   - *Giải pháp:* Tọa độ chuẩn hóa `[ymin, xmin, ymax, xmax]` thang `0..1000` kèm `hotspots` theo `page_offset` cục bộ của từng lát cắt PDF, map lại trang gốc và cắt PNG sắc nét `250 DPI` lưu tại [asset_store.py](../database/asset_store.py).

4. **Ghi đè mục dài & treo UI chờ nạp toàn bộ sách**
   - *Giới hạn Base:* Chia nhỏ 1 chương dài thành nhiều chunk cùng `parent_id` khiến bản ghi sau ghi đè bản ghi trước trong Vector DB; người học phải đợi xử lý xong cả file mới được vào học.
   - *Giải pháp:* [ingestion_service.py](../application/ingestion_service.py) gom chunk về đúng 1 đơn vị mục qua `_consolidate_sections`, ghép kết quả theo cửa sổ `<= 4` trang (`_build_section_windows`), trả ngay khung bài học trong `~5s` qua `ingest_fast_start` và cho phép nhảy cóc ưu tiên VIP (`prioritize_section`).

---

## B. Đồ Thị Tri Thức & Hợp Nhất Đa Tài Liệu (Knowledge Graph & Multi-File Course)

5. **Phân mảnh nút trùng lặp hoặc gộp nhầm khái niệm đối lập**
   - *Giới hạn Base:* KG thô tạo nhiều nút rời cho cùng khái niệm (`SVM`, `Support Vector Machine`, `Máy vector hỗ trợ`), hoặc ngược lại gộp bừa cặp có vector rất gần nhau (`L1` vs `L2`, `BFS` vs `DFS`, `Gauss` vs `Gauss-Jordan`).
   - *Giải pháp:* [entity_resolver.py](../database/entity_resolver.py) lọc trước bằng Qdrant (`similarity >= 0.92`), gom phân giải theo chương và dùng luật định hướng viết tắt; kết hợp **Sibling Contrast Guard** giữ tách biệt các biến thể đối lập và tiêm cạnh `VERSUS` vào [semantic_dag.py](../database/semantic_dag.py).

6. **Học nhiều file rời rạc, lặp kiến thức & đụng độ số trang**
   - *Giới hạn Base:* Upload Slide + Giáo trình + Bài tập tạo ra nhiều mục lục tách rời, người học phải học lặp lại cùng một khái niệm ở nhiều file và trình đọc hay nhảy nhầm sang trang `5` của file khác.
   - *Giải pháp:* Mỗi môn là một **Course Workspace** dùng **Giáo án Hợp nhất** tại [syllabus_merger.py](../application/syllabus_merger.py): gom nhiều lát cắt (`source_slices`) vào **1 `LearningUnit` duy nhất** cho mỗi vùng kiến thức, sắp thứ tự tô-pô theo cạnh `PREREQUISITE_OF`, giữ nguyên tiêu đề mục đã dạy (`_locked_title`), và định danh trang đọc bằng khóa kép `(sourceFile, pageNumber)` ở [StudentReferenceReader.tsx](../frontend/src/components/canvas/StudentReferenceReader.tsx).

---

## C. Điều Phối Không Gian Học & Ngữ Cảnh Hội Thoại (4-Tier Workspace & Call-Stack)

7. **Một luồng chat phẳng duy nhất gây loãng mạch & buộc chọn scope thủ công**
   - *Giới hạn Base:* Hỏi rẽ nhánh hay hỏi xuyên nhiều file làm loãng context bài đang học; người dùng phải tự bật/tắt nút *"Chỉ trong mục"* vs *"Toàn tài liệu"*.
   - *Giải pháp:* Kiến trúc **4 tầng** (`Sảnh chính` → `Mạch chính môn / Course Trunk` → `Section Pop` → `Pop nháp / Side Clarification`) điều phối bởi [engine.py](../runtime/engine.py) và [agent_runtime.py](../runtime/agent_runtime.py): dùng Call-Stack `PUSH/POP` lưu trên Neo4j (`:LessonSession`, tốn `0` RAM khi tạm dừng), tự động dò vector `5ms` theo 3 tầng `section -> document/course -> library` (`AUTO_QA`) và tự leo thang lên tầng trên bằng sentinel `[[ESCALATE_GLOBAL]]`.

---

## D. Sư Phạm Socratic, Bảng Sống Đa Chiều & Độ Chính Xác Toán Học

8. **Đổ tường chữ một chiều & cắt ngang phép chứng minh**
   - *Giới hạn Base:* Gia sư base xả một khối text dài khó nuốt, không biết lúc nào học sinh cần hiểu sâu hay ôn nhanh, và dễ cắt đứt giữa phép chứng minh.
   - *Giải pháp:* [professor_agent.py](../agents/professor_agent.py) và [protocols.py](../runtime/protocols.py) giảng theo từng `TeachingBeat` ngữ nghĩa (không cắt ngang chứng minh/ví dụ), hỗ trợ 2 nhịp **Chuyên sâu** / **Cấp tốc**, đan xen checkpoint `fill_blank` và cho phép học sinh bấm ngắt tức thì (`"✋ Khoan đã Thầy!"`) rồi nối tiếp đúng con trỏ bước.

9. **Chatbox tách rời khỏi Giáo trình, Bảng nháp và Mô phỏng**
   - *Giới hạn Base:* Học sinh chỉ gõ vào 1 khung chat; muốn vẽ nháp, bấm mô phỏng hay khoanh vùng hỏi PDF đều rời rạc.
   - *Giải pháp:* Lớp học tương tác 6 bề mặt: Bảng phấn sống `[[BOARD]]` (17 board ops) đồng bộ từng `step_no`, ghim ảnh/mô phỏng ngay lên bảng (`pin_figure`, `pin_simulation`), **Magic Lens** khoanh PDF/bôi chữ hỏi thẳng, **Bảng Nháp cá nhân (`Nháp của em`)** hỗ trợ gõ KaTeX + vẽ tay để AI chấm mực đỏ/xanh, Ambient Co-Pilot tự quan sát `10s` (`SCRATCHPAD_WATCH`) / `35s` (`CHECKPOINT_STRUGGLE`) có thể tắt/bật, và **Project Studio** ([ProjectStudioPanel.tsx](../frontend/src/components/canvas/ProjectStudioPanel.tsx), [project_studio_service.py](../application/project_studio_service.py)) nơi người học tự viết sản phẩm theo cột mốc gắn chương và ghim khối nội dung từ bảng/giáo trình (`Pin to Project`).

10. **Ảo giác tính toán đại số, đạo hàm & xác suất**
    - *Giới hạn Base:* LLM dự đoán token số học thuần nên dễ sai dấu, tính nhầm định thức hay đạo hàm phức tạp.
    - *Giải pháp:* [react_tools.py](../runtime/react_tools.py) cung cấp `ReActToolExecutor` streaming `[[TOOL_CALL]]` (tối đa 3 bước mỗi lượt) với 4 công cụ: `verify_math` (SymPy/NumPy qua whitelist AST: tối đa `120` nút, `600` ký tự, timeout `2.0s`; so tương đương bằng `simplify(a - b) == 0` hoặc `evalf` sai số `1e-4`), `diagnose_gap` (chẩn đoán lỗ hổng tiên quyết trên đồ thị + FSRS), `lookup_section` (tra nguyên văn mục khác, tối đa `1800` ký tự) và `inspect_project_studio` (chỉ đọc bản nháp và tiêu chí Project Studio).

11. **Khóa cứng một ngôn ngữ hoặc làm hỏng tên mục lục gốc**
    - *Giới hạn Base:* Hoặc chỉ nói 1 thứ tiếng, hoặc dịch máy đè luôn tiêu đề chương/mục gốc làm mất thuật ngữ chuyên ngành.
    - *Giải pháp:* Chuyển đổi `VI | EN` tức thì `0ms` trên UI, Đồ thị (`canonical_name` vs `display_label`) và FSRS; giữ nguyên văn TOC gốc tài liệu; sinh sẵn `title_en` + `3 VI + 3 EN` câu hỏi HyDE ngay lúc ingest (`0` lời gọi LLM phát sinh khi đổi ngôn ngữ).

---

## E–Z. Trí Nhớ Dài Hạn, Ôn Tập Đồ Thị & Vận Hành Bền Bỉ Không Chết Quota

12. **Mất trí nhớ qua ngày mới & Flashcard mù cấu trúc tiên quyết**
    - *Giới hạn Base:* Tải lại trang hoặc sang ngày mới là quên sạch lỗi sai cũ; flashcard xếp lịch rời từng thẻ như học vẹt.
    - *Giải pháp:* Unified Tri-Graph (`:ChatTurn`, `:HAS_MISCONCEPTION`, `:AnticipatoryBridge`) kết hợp củng cố nền ở [sleep_consolidator.py](../runtime/sleep_consolidator.py) và **Graph-FSRS** tại [core/fsrs_scheduler.py](../core/fsrs_scheduler.py): lan truyền trọng số `0.35x` tới các khái niệm tiên quyết liên đới 1 hop qua `PREREQUISITE_OF` và ưu tiên thẻ đang có misconception lên đầu hàng đợi.

13. **Lệ thuộc Docker cứng & sập luồng vì bão `429 RPM` / `503` từ Cloud API**
    - *Giới hạn Base:* Thiếu Docker là không chạy được DB; khi nạp PDF nhiều trang bằng nhiều luồng song song, các request nổ đồng thời vượt giới hạn Free Tier (`15 RPM`) hoặc gặp đỉnh tải `503 UNAVAILABLE` khiến ingest gãy ngang hoặc lặp retry mù gây "đánh đúp" quota.
    - *Giải pháp:*
      - Chạy song song **Dual-Mode Local Persistence** (`data/qdrant_local` + `data/graph_local.json`) tự đồng bộ 2 chiều khi có Docker.
      - **`KeyPoolManager` + `RotatingLLMProxy`** tại [key_pool.py](../orchestrator/key_pool.py) quản lý 6 nhà cung cấp (`gemini`, `openai`, `claude`, `deepseek`, `groq`, `ollama`), chọn key theo cờ chạm trần cửa sổ, số request đang bay, tải `60s` gần nhất rồi round-robin; key `401/403` bị đánh dấu `invalid`, hết quota ngày bị cách ly `1h`, `429` nhảy key khác ngay nếu còn key sẵn sàng, lỗi `502/503/504`/timeout cooldown key tối thiểu `15s`. Stream chỉ đổi key trước token đầu tiên. Ảnh/PDF tự chuyển sang nhà cung cấp có thị giác theo thứ tự `gemini -> openai -> claude`.
      - **Sliding-Window RPM Rate Limiter + Smart Retry** tại [rate_limiter.py](../orchestrator/rate_limiter.py) gắn theo từng key slot, bọc các cửa ra SDK ([llm_factory.py](../orchestrator/llm_factory.py), [llm_service.py](../orchestrator/llm_service.py), [gemini_extractor.py](../database/gemini_extractor.py)): giữ `0ms` cho 3 lượt chat burst đầu phiên, giãn nhịp đều trong cửa sổ `60s`, chia sẻ thời gian chờ `cooldown` theo đúng `retryDelay` của server khi dính `429`, backoff mũ khi gặp `503`, thoát nhanh nếu lỗi `401`/`PerDay`, và tự hạ `ThreadPoolExecutor` trong [ingestion_service.py](../application/ingestion_service.py) xuống `1` luồng khi RPM thấp.

14. **Hoặc thụ động, hoặc làm phiền**
    - *Giới hạn Base:* Gia sư chỉ trả lời khi được hỏi, hoặc gọi LLM theo timer và chen vào đúng lúc người học đang tập trung.
    - *Giải pháp:* `evaluate_proactive_gate` tại [telemetry_observer.py](../runtime/telemetry_observer.py) phân loại telemetry trên CPU, không tốn token: `FLOW_PROTECTED` (gõ `> 15 cpm`, đang vẽ, đang soạn chat hoặc đang trong bài), `COLD_START_STALL` (`12s` chưa tương tác, một lần mỗi lượt vào) và `WHEEL_SPINNING` (`>= 5` lần đổi tab trong `60s` mà bản nháp không dài thêm, nộp lại `>= 2` lần vẫn còn tiêu chí chưa đạt, hoặc đổi đáp án quiz `>= 2` lần). Agent điều khiển giao diện qua [ui_action_bus.py](../runtime/ui_action_bus.py): 67 ops định kiểu (54 Tier-1 tự chạy kèm Undo, 13 Tier-2 phải xác nhận, 4 ops tự nâng bậc khi sắp ghi đè tiến trình), vòng kín `Observe -> UI_ACTION -> UI_ACTION_RESULT -> Continue` tối đa 3 bước, và `HUMAN_BARGE_IN` khi người học gõ chat, gõ bản nháp, tự đổi tab, bấm Undo hoặc Stop.

15. **Viết hộ bài luận, chứng minh hay đồ án**
    - *Giới hạn Base:* Được nhờ là chatbot viết luôn toàn bộ sản phẩm, người học không còn quyền tác giả.
    - *Giải pháp:* 12 ops viết hộ (`write_project_draft`, `submit_deliverable`, `complete_project_milestone`, ...) bị loại ngay tại bus, các tham số `draft_content`, `force_complete`, `status`, `passed`, `evidence_guard_passed` bị gỡ khỏi ops Project Studio, và [project_studio.py](../api/routes/project_studio.py) trả `403` cho tác nhân tutor. Agent chỉ có quyền đọc qua `inspect_project_studio`. Nhận xét rubric chỉ được tính khi có cả trích dẫn bài làm và trích dẫn giáo trình khớp nguyên văn (`EvidenceGuard`), kèm kiểm tra `SymPy` và gợi ý Socratic 3 mức chống lộ đáp án.
