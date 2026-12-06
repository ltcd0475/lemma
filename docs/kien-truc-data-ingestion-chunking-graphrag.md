# BÁO CÁO KỸ THUẬT: KIẾN TRÚC DATA INGESTION VÀ CHUNKING BẢO TOÀN NGỮ CẢNH ĐA TẦNG CHO HỆ THỐNG GIA SƯ THÔNG MINH DỰA TRÊN GRAPHRAG

> **Trạng thái:** Mục 1 là khảo sát các trường phái chunking. Mục 2 đến 5 mô tả pipeline đang chạy trong Lemma, đối chiếu trực tiếp với mã nguồn. Mục 6 liệt kê những phần của bản đề xuất ban đầu chưa được triển khai.

Các Hệ thống Gia sư Thông minh (Intelligent Tutoring Systems - ITS) thế hệ mới đòi hỏi sự kết hợp chặt chẽ giữa hai mô hình tổ chức tri thức: lộ trình học tập phân cấp tuyến tính (Curriculum Hierarchy: Chương -> Mục -> Bài) giúp định hướng người học, và Đồ thị Tri thức (Knowledge Graph - KG) cho phép thực hiện suy luận đa nhảy (multi-hop reasoning) và cá nhân hóa lộ trình [1, 2]. Tuy nhiên, tầng xử lý dữ liệu đầu vào (Data Ingestion & Chunking) thường tạo ra điểm nghẽn kiến trúc nghiêm trọng. Việc cắt nhỏ văn bản theo ranh giới mục lục thuần túy dẫn đến biến động kích thước chunk không kiểm soát, gây ra hiện tượng mất sót thông tin (Lost in the Middle) hoặc đứt gãy ngữ cảnh của khái niệm [3, 4]. Nhu cầu cấp thiết hiện nay là một kiến trúc ingestion đa tầng có khả năng đồng thời bảo toàn khung sư phạm vĩ mô và hỗ trợ bóc tách thực thể vi mô đạt độ sạch tối đa.

---

## 1. SO SÁNH CÁC TRƯỜNG PHÁI CHUNKING TRONG GRAPHRAG

Việc lựa chọn chiến lược chia nhỏ văn bản quyết định trực tiếp đến độ chính xác của quá trình trích xuất đồ thị (Graph Extraction) và hiệu năng tìm kiếm thông tin (Retrieval Performance). Dưới đây là phân tích chuyên sâu các trường phái chunking hàng đầu thế giới hiện nay dưới góc độ kiến trúc GraphRAG.

### 1.1. Phân Tích Chuyên Sâu Các Phương Pháp Chunking

#### Fixed-Size & Overlapping Chunking
Phương pháp cắt văn bản theo cửa sổ token cố định (như 600–1200 tokens với overlap 10–20%) áp dụng thuật toán cửa sổ trượt cơ học. Cách tiếp cận này giúp tối ưu hóa chi phí tính toán ($O(N)$) và đảm bảo kích thước các khối văn bản đồng đều cho các mô hình nhúng (embedding models) [3]. Tuy nhiên, nhược điểm cốt lõi của nó trong các hệ thống sư phạm là phá vỡ hoàn toàn ranh giới ngữ nghĩa và cấu trúc chương mục. Các câu văn định nghĩa khái niệm cốt lõi có thể bị cắt đôi ở ranh giới giữa hai chunk, khiến mô hình ngôn ngữ lớn (LLM) không thể nhận diện được mối quan hệ giữa các thực thể, đồng thời loại bỏ hoàn toàn khả năng định vị vị trí bài học của sinh viên trên cây giáo trình [3, 4].

#### Semantic Chunking
Semantic Chunking đo lường sự biến đổi ngữ nghĩa bằng cách tính toán khoảng cách cosine giữa vector nhúng của các câu liên tiếp, sau đó chia chunk tại các điểm có sự chuyển tiếp chủ đề vượt ngưỡng (threshold) [3]. Phương pháp này tạo ra các khối văn bản có nội dung đồng nhất, giúp LLM trích xuất các bộ ba thực thể - quan hệ (triplets) sạch hơn [3]. Mặc dù vậy, hạn chế của nó nằm ở việc kích thước chunk đầu ra rất thất thường. Đối với các tài liệu kỹ thuật dài, một chủ đề có thể kéo dài qua nhiều trang, dẫn đến chunk vượt quá giới hạn ngữ cảnh hiệu quả của LLM. Chi phí tính toán nhúng ở giai đoạn tiền xử lý cũng tăng lên do phải nhúng từng câu đơn lẻ trước khi gom nhóm [3].

#### Parent-Child / Hierarchical Chunking
Phương pháp phân cấp tạo ra mối liên kết logic giữa các khối văn bản con (Child Chunks, khoảng 200–400 tokens) và khối văn bản cha (Parent Chunks, đại diện cho một Section hoặc Chapter) [5]. Khối con nhỏ gọn được sử dụng để tối ưu hóa điểm số tìm kiếm vector (retrieval precision), trong khi toàn bộ khối cha được trả về cho LLM nhằm cung cấp bối cảnh đầy đủ khi sinh câu trả lời [5]. Điểm yếu của phương pháp này trong bài toán GraphRAG là nếu khối cha quá lớn, LLM vẫn gặp khó khăn khi trích xuất đồ thị tri thức do nhiễu thông tin, đồng thời chi phí lưu trữ chỉ mục gia tăng đáng kể.

#### Contextual Retrieval (Anthropic)
Được giới thiệu bởi Anthropic, chiến lược này giải quyết triệt để tình trạng mất ngữ cảnh bằng cách sử dụng LLM để tạo ra một đoạn tóm tắt bối cảnh ngắn (50–100 tokens) cho từng chunk nhỏ trước khi đưa vào chỉ mục vector và BM25 [6, 7]. Đoạn tóm tắt này giải thích rõ vai trò của chunk trong toàn bộ tài liệu (ví dụ: *"Đoạn này thuộc Chương 3, giải thích thuật toán Gradient Descent trong ngữ cảnh khóa học Machine Learning"*) [6]. Kết hợp với thuật toán Reranking, phương pháp này giúp giảm tới 67% các lỗi truy vấn thất bại [7]. Mặc dù mang lại hiệu năng cao nhất về độ chính xác ngữ cảnh, Contextual Retrieval đòi hỏi chi phí token và độ trễ cực cao trong giai đoạn Ingestion do phải gọi LLM cho hàng nghìn chunk, dù chi phí này có thể được tối ưu một phần nhờ cơ chế Prompt Caching (xuống khoảng 1.02 USD/triệu token tài liệu) [7, 8].

#### Late Chunking (Jina AI)
Do Günther và các cộng sự tại Jina AI phát triển (2024), Late Chunking đảo ngược quy trình truyền thống: thay vì chia nhỏ văn bản rồi mới nhúng, hệ thống đưa toàn bộ văn bản dài (hoặc một macro-chunk lên tới 8192 tokens) qua mô hình Long-Context Embedding (như jina-embeddings-v3) [3, 9, 10]. Chuỗi biểu diễn ẩn (hidden states) của tất cả các token được giữ lại trước tầng gom trung bình (mean pooling) [3, 11]. Sau đó, các ranh giới chunk mới được áp dụng để thực hiện mean pooling trên các đoạn token tương ứng [3, 11]. Do mỗi token vector đã tiếp thu thông tin ngữ cảnh toàn cục hai chiều từ tất cả các token khác trong tài liệu, các chunk thu được mang đầy đủ ngữ cảnh vĩ mô mà không bị đứt gãy liên kết đại từ (anaphora resolution) [4, 10, 12]. Đây là phương pháp tối ưu nhất về chi phí tính toán và bảo toàn ngữ cảnh cho GraphRAG [3, 10].

### 1.2. Bảng So Sánh Tổng Hợp Các Trường Phái Chunking

| Tiêu Chí Đánh Giá | Fixed-Size Window | Semantic Chunking | Parent-Child Chunking | Contextual Retrieval (Anthropic) | Late Chunking (Jina AI) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Độ chính xác Ngữ cảnh Vi mô** | Thấp | Trung bình - Cao | Trung bình | Tối ưu | Tối ưu |
| **Độ chính xác Ngữ cảnh Vĩ mô** | Rất thấp | Thấp | Cao | Tối ưu | Cao |
| **Chi phí Token Ingestion** | Tối thiểu ($O(1)$) | Thấp (chỉ tốn embedding câu) | Trung bình | Rất cao (gọi LLM + Prompt Caching) [7] | Rất thấp (chỉ tốn Long Embedding) [10, 11] |
| **Độ trễ Xử lý (Latency)** | Rất thấp | Trung bình | Trung bình | Rất cao | Thấp |
| **Bảo toàn Cấu trúc Giáo trình** | Không có | Phân mảnh | Tốt | Tối ưu (nhờ Prompting) [6] | Gián tiếp (qua token span) |
| **Chất lượng Trích xuất Entity** | Dễ gãy quan hệ | Tốt ở cấp đoạn | Dễ sót quan hệ xa | Rất cao | Tối ưu |
| **Hiệu năng Truy vấn (nDCG@10)** | Baseline | +5% đến 10% | +10% đến 15% | +20% đến 30% [7] | +15% đến 25% [3, 12] |

---

## 2. KIẾN TRÚC THỰC TẾ ĐANG CHẠY TRONG LEMMA

> Từ mục này trở đi, mọi mô tả được đối chiếu trực tiếp với mã nguồn. Mục 1 ở trên là khảo sát tài liệu; mục 6 liệt kê các ý tưởng trong bản đề xuất ban đầu chưa được triển khai.

Lemma không chọn hẳn một trường phái ở mục 1. Hệ thống dùng **mục học (Section) làm đơn vị lưu trữ chuẩn**, đánh chỉ mục bằng **câu hỏi giả định (HyDE) làm vector con**, và chuyển phần "ngữ cảnh vĩ mô" sang **đồ thị tiên quyết** thay vì nhồi vào embedding. Về bản chất đây là một biến thể Parent-Child, trong đó child là câu hỏi chứ không phải đoạn văn.

### 2.1. Định tuyến theo định dạng (`database/document_router.py`)

| Định dạng | Đường xử lý chính | Dự phòng |
| :--- | :--- | :--- |
| `.pdf` | `GeminiStructureExtractor` (`database/gemini_extractor.py`) đọc cả file, trả về `DocumentStructure` với loại `SLIDE`, `PAPER` hoặc `BOOK` và cây 3 tầng `Chapter > Section > SubSection`; `PageBoundsValidator` chuẩn hóa trang; PyMuPDF render trang `180 DPI`; trích văn bản theo thứ tự 2 cột | Khi offline hoặc dính quota: phát hiện slide ngang (`w > 1.12 h` trên `>= 60%` số trang) để tách 1 slide/trang, ngược lại dùng `MathAwareDocumentProcessor` (PyMuPDF, pdfplumber, pypdf) kèm 4 lớp dựng lại tiêu đề Markdown |
| `.pptx` | `python-pptx`, sắp shape theo `(top, left)`, bảng sang Markdown, giữ Speaker Notes, ảnh nhúng vào `AssetStore`; mỗi slide là một đơn vị | |
| `.ppt` | LibreOffice headless chuyển sang `.pptx` (timeout `30s`) | Parser thuần Python CFBF/OLE2 (`database/ppt_ole_parser.py`) đọc trực tiếp luồng `PowerPoint Document` |
| `.docx` | `python-docx`, giữ Heading 1/2/3, chuyển công thức OMML (`<m:oMath>`) sang `$...$`, bảng sang Markdown, ảnh nhúng | |
| `.md`, `.txt` | `MarkdownHeaderTextSplitter` (`#`, `##`, `###`) có bảo vệ code fence | |

Giới hạn tải lên: `50 MB` mỗi file (`api/routes/documents.py`).

### 2.2. Chặn ảo giác số trang (`database/page_validator.py`)

`PageBoundsValidator` ép các bất biến tất định lên kết quả của LLM: $1 \le \text{start} \le \text{end} \le \text{total}$, đảo lại khi `start > end`, `start` đơn điệu không giảm, mục cha bao trọn khoảng trang của mục con, và `ensure_full_page_coverage()` lấp mọi khoảng trang bị bỏ sót (tạo mục `Preamble & Overview` hoặc `Slide N`) để không trang vật lý nào bị rơi. Khi nhiều mục chung một trang, `is_same_page` kích hoạt việc chẻ văn bản theo đúng tiêu đề.

### 2.3. Gộp mục, cửa sổ trang và làm giàu đa phương thức (`application/ingestion_service.py`)

1. **Sub-chunk rồi gộp lại.** Mục dài hơn `1200` từ được chia thành khối `700` từ, chồng lấn `150` từ. Sau đó `_consolidate_sections` gộp các khối cùng `(Chapter, Section)` về **một Section duy nhất**, bỏ phần chồng lấn bằng `_merge_non_overlapping_text`, và lưu các tiểu mục vào metadata. Lý do: Qdrant khóa theo `parent_id`, nên nhiều khối cùng mục sẽ ghi đè lẫn nhau.
2. **Cửa sổ `<= 4` trang.** Mỗi Section PDF được chia thành các cửa sổ tối đa 4 trang vật lý. Mỗi cửa sổ gọi `LLMService.analyze_section_multimodal` một lượt để lấy `rich_markdown` (KaTeX), `figures` với `box_2d` chuẩn hóa `0..1000` và `hotspots`, `main_entities`, `teaching_beats`, đồ thị khái niệm và 6 câu hỏi HyDE song ngữ (3 VI + 3 EN). Hình được cắt lại ở `250 DPI` (`AssetStore.crop_pdf_figure`). Đường text dự phòng dùng `extract_section_curriculum_and_dag` và `generate_hypothetical_questions`.
3. **Stitch-Then-Segment.** Với mục nhiều cửa sổ, kết quả được ghép lại trước, rồi `plan_section_beats` lập kế hoạch nhịp giảng trên cả mục và `slice_section_into_beats` cắt Markdown theo kế hoạch đó, không bao giờ cắt giữa `$$...$$` hay code fence. `BeatArchetype` có 7 loại: `intuition`, `definition_formula`, `derivation_proof`, `worked_example`, `algorithm_trace`, `comparison`, `synthesis`.
4. **Instant-Start.** Khung mục lục được trả về trước, phần làm giàu chạy nền theo hàng đợi ưu tiên; người học có thể đẩy một mục lên đầu (`POST /api/documents/{file_name}/prioritize`, WS `PRIORITIZE_SECTION`).

### 2.4. Chỉ mục vector (`database/structural_db.py`)

- Embedder: `fastembed` với `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, `384` chiều, cosine.
- 3 collection: `math_curriculum_v4` (neo Section, `id = md5(file__chapter__section)`), `math_curriculum_v4_questions` (câu hỏi HyDE, mỗi câu trỏ về `parent_id`), `user_memory_v1` (tóm tắt lượt hỏi đáp theo `user_id`).
- Hai đường truy hồi:
  - `probe_candidate_sections`: tìm trên câu hỏi con, lấy điểm cao nhất theo `parent_id`, không gọi LLM. Dùng để dò phạm vi trong `AUTO_QA` (`section -> document -> library`).
  - `search_candidates_and_fetch_parent`: lấy top-5 câu hỏi con, LLM rerank, trả về 2 Section cha.
- Không có BM25 hay sparse vector.
- Chạy không cần Docker: luôn có Qdrant nhúng tại `data/qdrant_local`; khi Qdrant từ xa sẵn sàng thì ghi kép và đồng bộ hai chiều theo lô `128` điểm.

### 2.5. Đồ thị khái niệm và hợp nhất thực thể (`database/entity_resolver.py`, `database/semantic_dag.py`)

- **`AnchorEntityResolver`:** tự hấp thụ khi cosine `>= 0.92`, xét ứng viên từ `0.80`, so khớp từ viết tắt (nâng điểm lên `>= 0.95`), giải quyết theo lô `15` khái niệm mỗi lần gọi LLM và gom theo chương (`flush_chapter_deferred`). Khi không có embedder, dùng vector băm trigram ký tự `128` chiều để vẫn chạy được offline.
- **Sibling Contrast Guard:** `has_sibling_contrast` chặn gộp các cặp đối lập (`L1/L2`, `BFS/DFS`, `1D/2D/3D`, `v1/v2`, các cặp trái nghĩa và tiền tố chuyên biệt hóa) và tự sinh cạnh `VERSUS`.
- **7 loại cạnh** giữa các `Concept`: `PREREQUISITE_OF`, `RELATES_TO`, `PART_OF`, `DESCRIBES`, `VERSUS`, `EXEMPLIFIES`, `APPLIED_IN`. Mỗi khái niệm mang `source_locators` dạng `file::chapter::section`, nhờ đó đồ thị có thể khoanh theo mục, chương, file hoặc cả môn học.
- **Duyệt ngược tiên quyết:** `MATCH (p)-[:PREREQUISITE_OF*1..k]->(target)` với `k = 2` cho khái niệm chưa học và `k = 3` cho khái niệm đã học (bản offline dùng BFS ngược trên `data/graph_local.json`). Bước kiểm tra trước buổi giảng (`RuntimeEngine.inspect_section_prerequisites`) còn loại các khái niệm thuộc chính mục đó hoặc chỉ xuất hiện ở mục sau trong giáo án, để trang mở đầu không bị chặn bởi kiến thức chương cuối.
- **Trạng thái người học** nằm cùng đồ thị: `HAS_LEARNED` (kèm thẻ FSRS-4.5), `HAS_MISCONCEPTION` (chỉ ghi khi qua `core/evidence_guard.py`), `LessonSession` cho ngăn xếp hội thoại, `ChatTurn` cho trí nhớ hội thoại.

---

## 3. HỢP NHẤT NHIỀU TÀI LIỆU THÀNH MỘT GIÁO ÁN (`application/syllabus_merger.py`)

Khi một môn học có cả giáo trình, slide, bài báo và phiếu bài tập, `CourseSyllabusBuilder` dựng **một lộ trình duy nhất** mà không gọi LLM ở bước chính:

1. **Phân vai lát cắt:** `skeleton` (slide, tóm tắt), `deep_theory` (giáo trình, bài báo), `practice` (bài tập, worksheet), dựa trên tiêu đề, mật độ gạch đầu dòng và mẫu đánh số bài tập.
2. **Điểm căn chỉnh cặp** (`_pair_alignment_score`): trả về `0` ngay nếu hai lát cắt cùng file, là chủ đề boilerplate (Introduction, References, ...) hoặc vướng Sibling Contrast; còn lại xét theo thứ tự tiêu đề chuẩn hóa trùng nhau, từ viết tắt, Jaccard tiêu đề kết hợp cosine embedding, khớp chủ đề đầu cho cặp lý thuyết và bài tập, và tổ hợp `0.45 · entity + 0.55 · embedding` khi đủ ngưỡng.
3. **Gom cụm tham lam bằng union-find:** duyệt cạnh theo điểm giảm dần, bỏ qua mọi phép hợp làm một cụm chứa hai lát cắt cùng file, và kiểm tra lại Sibling Contrast giữa **mọi** cặp thành viên của hai cụm trước khi hợp.
4. **Sắp thứ tự:** trong cụm theo vai `skeleton -> deep_theory -> practice`; giữa các cụm bằng thuật toán Kahn trên cạnh `PREREQUISITE_OF` xuyên tài liệu, nhưng không cho cạnh nào đảo ngược thứ tự mục mà chính tác giả đã viết trong cùng một file.
5. **Đọc nguồn an toàn:** trình đọc định danh trang bằng khóa kép `(sourceFile, pageNumber)` để trang 5 của slide không bị nhầm với trang 5 của giáo trình.

---

## 4. TỪ CHỈ MỤC TỚI BÀI GIẢNG

- `RuntimeEngine.process_action("LEARNING")` lấy nội dung mục (hoặc đơn vị giáo án hợp nhất `course::{id}`), cắt theo `teaching_beats`, rồi `MultiAgentRuntime` nạp song song ngữ cảnh đồ thị (`GraphAgent`) và trí nhớ (`MemoryAgent`) trước khi `ProfessorAgent` giảng.
- Hỏi giữa buổi học đi vào frame phụ của `ProfessorAgent`; hỏi ngoài buổi học hoặc ở cấp môn đi qua `SupportAgent` với cơ chế dò phạm vi ở 2.4 và sentinel `[[ESCALATE_GLOBAL]]` khi ngữ cảnh mục không đủ.

---

## 5. ĐÁNH GIÁ

Kết quả RAGAS cũ (đo trên dự án tiền thân) đã được gỡ bỏ; benchmark cho pipeline hiện tại đang được thiết kế lại. Bộ unit test liên quan: `test_document_router.py`, `test_page_validator.py`, `test_document_processor_upgrade.py`, `test_progressive_ingestion_and_relay.py`, `test_entity_resolver.py`, `test_sibling_guard_and_bilingual_graph.py`, `test_unified_course_syllabus.py`.

---

## 6. ĐỐI CHIẾU ĐỀ XUẤT BAN ĐẦU VỚI MÃ NGUỒN

Phiên bản trước của tài liệu này mô tả một kiến trúc đề xuất như thể đã triển khai. Bảng dưới ghi rõ trạng thái thực tế.

| Đề xuất ban đầu | Trạng thái trong code |
| :--- | :--- |
| Late Chunking với `jina-embeddings-v3` | Không triển khai. Dùng `paraphrase-multilingual-MiniLM-L12-v2` (384-d) trên Section và câu hỏi HyDE |
| Docling / Marker / MinerU, phân cụm k-means cỡ chữ, Qwen kiểm TOC | Không triển khai. Dùng Gemini structured extraction + `PageBoundsValidator`; offline dùng PyMuPDF/pdfplumber/pypdf/MarkItDown |
| `chunk_id` băm MD5 kèm offset ký tự | Không. Section dùng `md5(file__chapter__section)`, câu hỏi dùng `uuid5`, vị trí lưu theo `start_page`/`end_page` |
| DBSCAN + Levenshtein cho hợp nhất thực thể | Không. Dùng `AnchorEntityResolver` (ngưỡng cosine, từ viết tắt, lô LLM) + Sibling Contrast Guard |
| Cạnh `INTRODUCED_IN`, `EXEMPLIFIED_IN`, `ASSESSED_IN` | Không có. Đồ thị chỉ có 7 cạnh Concept-Concept ở 2.5; liên kết với mục đi qua `source_locators` |
| Gộp slide liên tiếp thành Macro-Slide | Không. Slide được xử lý từng trang rồi gộp theo tiêu đề mục |
| Trích xuất 2 giai đoạn theo ontology, Milvus/HydraDB | Không. Một lượt làm giàu mỗi cửa sổ; lưu trữ chỉ Qdrant + Neo4j (hoặc bản local) |
| Các model Pydantic `CurriculumNode`, `TextChunk`, `EntityNode`, `KnowledgeEdge`, ... | Không tồn tại. Schema thật nằm ở `core/schemas.py` (`DocumentStructure`, `Concept`, `TeachingBeat`, ...) |

Các ý tưởng Late Chunking và Contextual Retrieval vẫn là hướng thử nghiệm hợp lệ cho bài toán truy hồi tài liệu dài, nhưng cần benchmark trên pipeline hiện tại trước khi đưa vào.

---

## TÀI LIỆU THAM KHẢO

1. Best GraphRAG Platforms for Pydantic AI in 2026 - HydraDB, https://hydradb.com/blog/graphrag-platforms-pydantic-ai
2. K12-KGraph: A Curriculum-Aligned Knowledge Graph for ... - HyperAI, https://hyper.ai/en/papers/2605.09635
3. Late Chunking: Contextual Chunk Embeddings Using Long-Context Embedding Models - arXiv, https://arxiv.org/pdf/2409.04701
4. Late Chunking: Contextual Chunk Embeddings Using Long-Context Embedding Models - arXiv, https://arxiv.org/html/2409.04701v1
5. Advanced RAG Chunking 2026: Late, Semantic, Parent-Child - Future AGI, https://futureagi.com/blog/advanced-chunking-techniques-for-rag/
6. Cross-Document Topic-Aligned Chunking for Retrieval-Augmented Generation - arXiv, https://arxiv.org/html/2601.05265v1
7. Anthropic Contextual Retrieval (2024) Explained, With Code - CallSphere, https://callsphere.ai/blog/vw6g-anthropic-contextual-retrieval-2026-revisit
8. Contextual Retrieval: Anthropic's RAG Fix Explained | MemX, https://memx.app/glossary/contextual-retrieval/
9. Late Chunking: Contextual Chunk Embeddings Using Long-Context Embedding Models | OpenReview, https://openreview.net/forum?id=74QmBTV0Zf
10. What Late Chunking Really Is & What It's Not: Part II, https://jina.ai/news/what-late-chunking-really-is-and-what-its-not-part-ii/
11. Paper page - Late Chunking: Contextual Chunk Embeddings Using Long-Context Embedding Models - Hugging Face, https://huggingface.co/papers/2409.04701
12. GitHub - jina-ai/late-chunking: Code for explaining and evaluating late chunking (chunked pooling), https://github.com/jina-ai/late-chunking
13. RAGU: A Multi-Step GraphRAG Engine with a Compact Domain-Adapted LLM - arXiv, https://arxiv.org/html/2607.11683v1
14. Ontology Generation & Entity Extraction Tools 2026 - Cognee, https://www.cognee.ai/automatic-ontology-generation-tools
15. Entity extraction with LLMs – from document to knowledge graph - Till Freitag, https://till-freitag.com/en/blog/entity-extraction-llm-knowledge-graph-en
16. GraphRAG Implementation with LlamaIndex | Developer Documentation, https://developers.llamaindex.ai/python/examples/cookbooks/graphrag_v1/
17. arXiv:2501.17887v1 [cs.CL] 27 Jan 2025, https://arxiv.org/pdf/2501.17887
18. Advanced Layout Analysis Models for Docling - arXiv, https://arxiv.org/html/2509.11720v1
19. Parsing PDFs for LLM input – Nicolas Brosse, https://nbrosse.github.io/posts/pdf-parsing/pdf-parsing.html
20. docling-workshops/workshops/2025_09_24/docling_lab_1.ipynb at main - GitHub, https://github.com/docling-project/docling-workshops/blob/main/workshops/2025_09_24/docling_lab_1.ipynb
21. API Documentation — neo4j-graphrag-python documentation, https://neo4j.com/docs/neo4j-graphrag-python/current/api.html
22. Docling vs MinerU vs Marker (2026): Code and Model Licenses - Particula Tech, https://particula.tech/blog/docling-vs-mineru-vs-marker-pdf-parser
