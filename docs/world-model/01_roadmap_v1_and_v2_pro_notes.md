# GHI CHÉP NGHIÊN CỨU & LỘ TRÌNH CÔNG NGHỆ LÕI: GRAPH-GROUNDED LEARNER WORLD MODEL (`G-LWM v1` → `G-LWM v2 Pro`)

> **Tài liệu lưu trữ kiến trúc R&D của dự án `your-learning`**
> Mục đích: Ghi chép đầy đủ cơ sở khoa học, sự khác biệt bản chất, giới hạn toán học và lộ trình nâng cấp đồng tâm giữa hai thế hệ Công nghệ lõi:
> - **`G-LWM v1` (Minimalist Scalar-Edge Causal World Model):** Phiên bản tối giản, giải thích trắng 100% (*White-box*), 1 tham số học được trên mỗi cạnh, khởi đầu nghiên cứu ngay lập tức không lo thiếu dữ liệu.
> - **`G-LWM v2 Pro` (Semantic Latent Graph-JEPA + ZPD MCTS):** Phiên bản trần công nghệ (*Flagship SOTA*), kết hợp khởi tạo ngữ nghĩa Zero-Shot, mạng chú ý đồ thị đa quan hệ theo thời gian liên tục, tối ưu vùng thử thách vàng (*ZPD*) và tìm kiếm cây chiến thuật đa nhịp (*MCTS*).

---

## 1. Bối Cảnh Hệ Thống & Lý Do Hình Thành Công Nghệ Lõi

### 1.1. Tài sản nền tảng đã có của dự án
Hệ thống `your-learning` đã xây dựng hoàn chỉnh tầng **Biểu diễn Cấu trúc, Giác quan & Cơ cấu Chấp hành** vượt trội so với các hệ thống GraphRAG thông thường:
1. **Đồ thị Tri-Graph hợp nhất ([database/semantic_dag.py](../../database/semantic_dag.py)):** Dung hợp 3 lớp đồ thị trên cùng một không gian nút (Dual-Write `data/graph_local.json` ↔ `Neo4j`):
   - *Đồ thị Tri thức Sư phạm:* 7 loại quan hệ có hướng/đối xứng (`PREREQUISITE_OF`, `VERSUS`, `PART_OF`, `DESCRIBES`, `EXEMPLIFIES`, `APPLIED_IN`, `RELATES_TO`) kèm khử chu trình `prune_prerequisite_cycles`.
   - *Đồ thị Trạng thái & Call-Stack:* Lưu `:HAS_LEARNED` (kèm thẻ FSRS), `:HAS_MISCONCEPTION`, và `:LessonSession -[:PAUSED_AT]-> :Concept` quản lý Call-Stack 3 tầng (`Course Trunk` ↔ `Section Pop` ↔ `Side Frame`).
   - *Đồ thị Ký ức & Cầu nối Ngầm:* Chuỗi `:ChatTurn`, `:SectionHandover` và `:AnticipatoryBridge` tính sẵn trong [runtime/sleep_consolidator.py](../../runtime/sleep_consolidator.py).
2. **Phân giải thực thể chống gộp ẩu ([database/entity_resolver.py](../../database/entity_resolver.py)):** Giữ tách biệt các khái niệm anh em dễ nhầm (`L1` vs `L2`, `Gauss` vs `Gauss-Jordan`, `Eigendecomposition` vs `SVD`) nhờ chốt `has_sibling_contrast` và tự động tiêm cạnh đối chiếu `VERSUS`.
3. **Đa kênh tương tác & ReAct chuẩn hóa ([runtime/protocols.py](../../runtime/protocols.py), [runtime/react_tools.py](../../runtime/react_tools.py)):** Bảng nháp đồng bộ dòng `[[BOARD]]`, chấm nháp ngầm `SCRATCHPAD_WATCH (10s)`, mô phỏng tương tác `SimulationSandbox`, và vòng lặp ReAct Multi-Turn Prefix-Cached.

### 1.2. Khoảng trống cốt lõi cần lấp đầy
Trước khi có `Learner World Model`, toàn bộ đồ thị giàu thông tin trên mới đóng vai trò **Sổ cái lưu trữ thụ động (Passive Ledger)**, còn hệ thống giảng dạy vận hành theo kiểu **Phản xạ Không Mô Hình (Model-Free Reactive)**:
- Khi bắt đầu dạy một nhịp (`TeachingBeat`), `ProfessorAgent` chỉ nhận 2 mảng chữ phẳng `learned = [...]` và `unlearned = [...]` rồi giảng tuần tự theo thói quen ngôn ngữ của LLM.
- Cạnh `VERSUS`, độ rơi trí nhớ tức thời `R(t)`, hay sự khác biệt giữa *"học thật"* và *"bấm Bỏ qua (Skip)"* chưa tham gia vào việc **dự báo rủi ro trước khi mở lời**.
- Hệ thống phải đợi học sinh làm sai 2 lần liên tiếp (hoặc đơ 35 giây) mới chạy quy tắc chữa cháy thụ động.

### 1.3. Nguyên lý "World Model" trong Giáo dục & Tách bạch `World Model` vs `Planner`
Trong xe tự lái hay robot, "thế giới bên ngoài" là không gian vật lý 3D. Trong hệ thống gia sư thông minh, **"thế giới bên ngoài" mà Agent tác động vào chính là Trạng thái Nhận thức của Người học trên Đồ thị Tri-Graph**.

Hệ thống được tách làm **2 khối độc lập về toán học** (giúp thiết kế cực gọn và linh hoạt):
1. **`Learner World Model` ($W_\theta$ — Mô hình được HỌC từ dữ liệu đồ thị):**
   - Chỉ làm đúng 1 nhiệm vụ khách quan: *Nhận trạng thái đồ thị hiện tại $Z_t$ + một hành động dạy giả định $a$ → Dự đoán kết quả quan sát $\hat{o}_{t+1}$ và trạng thái đồ thị kế tiếp $\hat{Z}_{t+1}$.*
2. **`Pedagogical Planner` (Bộ lập kế hoạch — KHÔNG cần train model riêng):**
   - Trước khi `ProfessorAgent` phát chữ đầu tiên, `Planner` gọi thử `World Model` qua các phương án dạy khả dĩ, chấm điểm kỳ vọng theo mục tiêu (`Chuyên sâu` hay `Cấp tốc`), rồi chọn hành động tối ưu $a^*$ giao xuống cho `ProfessorAgent` thi hành.

---

## 2. Phiên Bản 1: `G-LWM v1` — Minimalist Scalar-Edge Causal World Model

> **Tài liệu đặc tả chi tiết của bản `v1` nằm tại:** [02_g_lwm_v1_specification.md](./02_g_lwm_v1_specification.md)

### 2.1. Cấu trúc cốt lõi của `v1`
- **Trạng thái Nút (`3` con số thực trong `[0, 1]` cho mỗi khái niệm $i$ của học viên):**
  1. `mastery` ($m_i$): Độ hiểu bản chất khái niệm.
  2. `retrievability` ($r_i$): Độ nhớ tức thời tại thời điểm hiện tại (lấy từ đường cong quên FSRS).
  3. `uncertainty` ($u_i$): Độ chưa chắc chắn của hệ thống về $m_i$ (cao khi mới tạo hoặc học viên bấm `Skip` chưa kiểm chứng; thấp khi đã giải bài thật).
- **Tham số Cạnh (`1` con số thực học được duy nhất $w_{ij} \in [0, 1]$ trên mỗi cạnh):**
  - Trên cạnh `PREREQUISITE_OF` / `PART_OF`: $w_{ij}$ là **độ bắt buộc tiên quyết** (*Causal Bottleneck Weight*).
  - Trên cạnh `VERSUS`: $w_{ij}$ là **độ dễ nhầm lẫn sang nhau** (*Sibling Interference Weight*). Nhờ đặt $w_{ij}$ trực tiếp trên cạnh `VERSUS`, không cần lưu thêm biến `confusion_risk` rời rạc trên nút.
- **Cơ học dự đoán & tự học:**
  - Dùng mô hình đồ thị xác suất khả vi (*Differentiable Noisy-AND Bottleneck* cho tiên quyết kết hợp *Noisy-OR Interference* cho cạnh đối lập `VERSUS`).
  - Có đạo hàm giải tích đóng ($\frac{\partial \mathcal{L}}{\partial w_{ij}}$) cập nhật trực tuyến ngay sau mỗi lượt trả lời checkpoint/quiz của người học mà không cần GPU hay thư viện học sâu nặng.
- **Bộ Quy hoạch `Planner v1`:** Duyệt nhìn trước 1–2 bước trên 6 chiến lược sư phạm chuẩn (`DIRECT_TEACH`, `PRE_BRIDGE_PREREQ`, `CONTRAST_VERSUS`, `SPAWN_SIMULATION`, `WORKED_EXAMPLE`, `DIAGNOSTIC_PROBE`).

### 2.2. Tại sao bắt đầu nghiên cứu từ `v1`?
1. **Không đói dữ liệu (Zero Overfitting):** Đồ thị một môn học chỉ có `80–300` nút và `150–500` cạnh. Với 1 tham số $w_{ij}$ trên mỗi cạnh, chỉ cần vài lượt tương tác thật là đạo hàm đã hội tụ đúng hướng.
2. **Giải thích trắng 100% (*White-box Interpretability*):** Nhìn vào cạnh `Orthogonal Matrix -> SVD` thấy `w = 0.88`, người nghiên cứu hiểu ngay ý nghĩa vật lý của tham số, dễ dàng gỡ lỗi và làm đối chứng khoa học (*Strong Baseline*).
3. **Độ trễ siêu nhỏ (`< 2ms` CPU, `0` LLM token):** Không ảnh hưởng dù chỉ 1 mili-giây tới tốc độ stream chữ đầu tiên (TTFT).

### 2.3. Ba bức tường giới hạn của `v1` (Lý do cần tiến lên `v2 Pro` ở giai đoạn sau)
1. **Mù ngữ nghĩa trên tài liệu mới tinh (Content-Blind Cold-Start):** Khi nạp một file PDF mới chưa ai học, `v1` chỉ có thể gán trọng số khởi tạo theo quy tắc tĩnh/tương đồng bề mặt chứ chưa hiểu sâu độ chênh lệch độ khó khái niệm bên trong văn bản.
2. **Không biểu diễn được tương tác tổ hợp phi tuyến nhiều nút cha:** `v1` nhân/cộng độc lập từng cạnh đơn, chưa mô hình hóa được trường hợp học sinh giỏi rời rạc từng nút cha `A` và `B` nhưng tắc khi phải phối hợp đồng thời `A + B` trong một phép chứng minh.
3. **Chưa tách biệt "Đậu ngắn hạn" với "Nhớ sâu dài hạn" (*Desirable Difficulty*) & Tầm nhìn nhiều nhịp:** Nếu chỉ tối ưu `p_pass` của câu hỏi ngay trước mắt, hệ thống dễ thiên về gợi ý quá đà thay vì lập mưu nhiều nhịp để học sinh tự ngộ ra bản chất.

---

## 3. Phiên Bản 2: `G-LWM v2 Pro` — Semantic Latent Graph-JEPA + ZPD MCTS (Bản Trần Công Nghệ)

Khi hệ thống đã thu thập được kho quỹ đạo tương tác (`InteractionTransitionRecord`) từ `v1` kết hợp dữ liệu tiền huấn luyện, `G-LWM v2 Pro` mở khóa toàn bộ sức mạnh của một kiến trúc **World Model hiện đại bậc nhất (cỡ MuZero / LeCun JEPA trên Đồ thị Nhận thức)** thông qua **4 tầng nâng cấp**:

```mermaid
flowchart LR
    subgraph T1 ["Tầng 1: Zero-Shot Semantic Prior"]
        Emb["Vector 384D Qdrant + Mật độ LaTeX + BeatArchetype"] --> Hyper["Semantic Edge/Node Encoder"]
    end

    subgraph T2 ["Tầng 2: Temporal Latent Graph State"]
        Hyper --> RGAT["Continuous-Time Relational Graph Transformer\n(Node Z_i in R^32, Edge E_ij in R^16, 7 Edge Types)"]
        Telemetry["Luồng Hành Vi Thời Gian Thực (ws.py)\n(Latency, Nét xóa Nháp, Kéo Simulation)"] --> SeqEnc["User Working-Memory & Style GRU\nh_user(t) in R^16"]
        SeqEnc --> RGAT
    end

    subgraph T3 ["Tầng 3: Dual-Horizon JEPA Predictor"]
        RGAT --> PredZ["Dự phóng Trạng thái Ẩn kế tiếp Z_hat_t+1"]
        RGAT --> PredShort["Ngắn hạn: p_pass & Phân loại Lỗi p_err_type"]
        RGAT --> PredLong["Dài hạn: Tăng trưởng Độ bền 7-30 ngày (Delta S_7d)\n(Tối ưu Vùng Thử Thách Vàng ZPD)"]
    end

    subgraph T4 ["Tầng 4: Multi-Beat MCTS Planner"]
        PredZ & PredShort & PredLong <--> MCTS["Monte Carlo Tree Search (3-4 Beats)\nLập cây chiến thuật cho cả Mục học (< 25ms)"]
    end
```

### 3.1. Tầng 1 — Zero-Shot Semantic Prior (Hiểu độ khó cạnh ngay giây thứ `0` khi nạp sách mới)
- **Đầu vào tận dụng sẵn từ Ingestion:** Vector nhúng ngữ nghĩa `384 chiều` của FastEmbed trong [database/structural_db.py](../../database/structural_db.py), định nghĩa 1 câu của `Concept`, tỷ lệ công thức LaTeX/chữ trong `TeachingBeat`, và nhãn `BeatArchetype`.
- **Cơ chế:** Mạng chiếu nhẹ $g_\psi(e_u, e_v, \text{rel\_type}, \text{beat\_stats}) \to h_{uv}^{(0)} \in \mathbb{R}^{16}$ sinh ra ngay đặc trưng độ khó & độ giao thoa ban đầu của từng cạnh ngay khi vừa ingest tài liệu.
- **Giá trị:** Giải quyết triệt để bài toán *Cross-Document Zero-Shot Generalization* — sách vừa upload chưa ai học, World Model đã biết chính xác chỗ nào là "vách đá nhận thức", cặp `VERSUS` nào dễ gây lú lẫn.

### 3.2. Tầng 2 — Biểu Diễn Ẩn Đa Chiều & Động Lực Học Chuỗi Thời Gian (`Temporal Heterogeneous Graph Transformer`)
- **Trạng thái Nút Ẩn có Cổng Giải Mã Minh Bạch ($z_{u,i}(t) \in \mathbb{R}^{32}$):**
  - Ba chiều đầu tiên vẫn được neo trực tiếp vào `(mastery, retrievability, uncertainty)` qua đầu giải mã có giám sát (*Interpretable Bottleneck*), 29 chiều còn lại biểu diễn cấu trúc vi mô (ví dụ: *vững trực giác hình học nhưng yếu biến đổi ký hiệu ma trận*, *nhớ công thức nhưng hay quên điều kiện biên*).
- **Truyền tin Đa Quan Hệ Liên Tục Thời Gian (`Continuous-Time R-GAT`):**
  - Attention trên 7 loại cạnh có nhân suy giảm thời gian thực $\phi(\Delta t)$ giúp mô hình học được **cổng tổ hợp phi tuyến nhiều nút cha** (ví dụ cả nhánh *Đại số* lẫn nhánh *Hình học* phải đồng thời vượt ngưỡng mới mở khóa nút con).
- **Trạng thái Trí nhớ Làm việc & Phong cách Tức thời của Học viên ($h_{\text{user}}(t) \in \mathbb{R}^{16}$):**
  - Mã hóa chuỗi sự kiện từ [api/routes/ws.py](../../api/routes/ws.py) (nhịp gõ phím, số vết gạch xóa trên `Nháp của em`, thời gian kéo thanh trượt `Simulation`, tần suất ngắt lời) để đo **Độ mỏi nhận thức tức thời (*Cognitive Load / Fatigue*)** và **Độ nhạy kênh biểu diễn** của người học ngay trong phiên.

### 3.3. Tầng 3 — Dự Phóng Kép Kiểu JEPA & Tối Ưu "Vùng Thử Thách Vàng" (*Zone of Proximal Development — ZPD*)
Thay vì dự đoán câu chữ thô đầy nhiễu của học sinh, `v2 Pro` dự phóng trực tiếp trong không gian trạng thái đồ thị (tương tự triết lý *Joint-Embedding Predictive Architecture — JEPA* của Yann LeCun) với **Đầu ra Kép Ngắn hạn – Dài hạn**:
1. **Chuyển tiếp ẩn:** $\hat{Z}_{t+1} = W_\theta(Z_t, h_{\text{user}}(t), a_t)$ cho phép xếp chồng mô phỏng nhiều bước liên tiếp.
2. **Dự báo Ngắn hạn:** Xác suất qua bài $\hat{p}_{\text{pass}}$ + Vector phân phối nguyên nhân lỗi $\hat{\mathbf{p}}_{\text{err}} \in \Delta^3$ (*Hổng gốc* / *Nhầm `VERSUS`* / *Sai thao tác biến đổi*).
3. **Dự báo Dài hạn ($\widehat{\Delta S}_{7\text{d}}$ — Chống bẫy "Gợi ý mớm đáp án"):**
   - Dựa trên nguyên lý *Desirable Difficulty* trong khoa học nhận thức: nếu gia sư giải hộ gần hết, $\hat{p}_{\text{pass}} \to 99\%$ nhưng độ tăng độ bền trí nhớ 7 ngày sau $\widehat{\Delta S}_{7\text{d}} \approx 0$.
   - Ngược lại, nếu đặt thử thách vừa khít tầm với ($\hat{p}_{\text{pass}} \approx 75\%–85\%$) để học sinh tự suy luận vượt qua, $\widehat{\Delta S}_{7\text{d}}$ đạt cực đại.
   - Nhờ đầu ra kép này, `v2 Pro` tự động điều tiết mức độ gợi mở Socratic để tối đa hóa **trí nhớ dài hạn thật sự**, không chạy theo điểm số ảo ngắn hạn!

### 3.4. Tầng 4 — Quy Hoạch Cây Tìm Kiếm Monte Carlo Đa Nhịp (`Multi-Beat Pedagogical MCTS`)
- Thay vì chỉ chọn hành động cho 1 nhịp đơn lẻ, khi bắt đầu một mục gồm $K$ nhịp (`Beat 1 .. Beat K`), bộ **Pedagogical MCTS** mở rộng cây tìm kiếm sâu $H = 3\text{–}4$ bước (`~60–100` lượt gọi $W_\theta$ trong `< 25ms` nhờ tính toán tensor gom lô):
  - Tự động vạch ra **Cây kịch bản thích ứng (Contingency Policy Tree)**: ví dụ *"Nhịp 1 thả mô phỏng kích thích trực giác → Nếu học sinh bắt được quy luật thì Nhịp 2 gài câu hỏi bẫy `VERSUS` → Nhịp 3 chứng minh tổng quát rút gọn; còn nếu học sinh lúng túng ở Nhịp 1 thì Nhịp 2 hạ xuống ví dụ số $2 \times 2$ trước"*.

---

## 4. Bảng Đối Chiếu Toàn Diện & Kiến Trúc Nâng Cấp Đồng Tâm (`v1` → `v2 Pro`)

### 4.1. Bảng so sánh hai phiên bản

| Hạng mục kỹ thuật | `G-LWM v1` (Bản Tối Giản Khởi Đầu) | `G-LWM v2 Pro` (Bản Trần Công Nghệ Đích) |
| :--- | :--- | :--- |
| **Biểu diễn Nút ($x_i / z_i$)** | 3 số tường minh `(mastery, retrievability, uncertainty)` | Vector ẩn `32D` (có cổng giải mã tường minh ra `m, r, u`) |
| **Biểu diễn Cạnh** | **1 tham số vô hướng học được `w_ij`** trên mỗi cạnh | Vector cạnh `16D` điều biến theo ngữ cảnh & khoảng cách thời gian |
| **Khởi tạo trên sách PDF mới** | Theo loại cạnh + độ tương đồng tên/embedding cơ bản | **Zero-Shot Semantic Hypernetwork** đọc thẳng Embedding `384D` + mật độ LaTeX |
| **Mô hình hóa người học** | Vector nhạy cảm tĩnh/bán tĩnh cập nhật lúc `Sleep-Time` | Chuỗi trạng thái động $h_{\text{user}}(t)$ bắt cả độ mỏi não tức thời trong phiên |
| **Hàm dự phóng ($W_\theta$)** | *Differentiable Noisy-AND + VERSUS Interference* (toán giải tích đóng) | Cộng dư: `W_v1` (Prior nhân quả) + `Delta_W_v2` (*Continuous-Time R-GAT*) |
| **Mục tiêu tối ưu (Reward)** | Tối đa tăng trưởng `Mastery` hiệu dụng trừ rủi ro kẹt & thời gian | Tối ưu **Vùng ZPD**: cân bằng `p_pass` ngắn hạn với **độ bền $\Delta S_{7\text{d}}$ dài hạn** |
| **Thuật toán Planner** | Duyệt đầy đủ 6 hành động (`H = 1..2` bước, `< 2ms`) | **Monte Carlo Tree Search (MCTS)** đa nhịp xuyên suốt cả mục (`< 25ms`) |
| **Yêu cầu dữ liệu & Phần cứng** | Chạy chuẩn từ `0` dữ liệu, hội tụ sau vài chục lượt, thuần Python/NumPy | Tiền huấn luyện trên Gym + Dataset KT mở (Junyi/XES3G5M), chạy PyTorch / ONNX |

### 4.2. Kiến trúc Nâng cấp Đồng tâm (Không bao giờ phải đập bỏ `v1` khi lên `v2 Pro`)
Điểm then chốt nhất trong thiết kế kỹ thuật của dự án là **`v1` không phải bản nháp vứt đi, mà chính là Lõi Cơ Học Nhân Quả (`Prior Backbone`) nằm bên trong `v2 Pro`** theo phương trình cộng dư:

$$W_{\text{v2\_Pro}}(Z_t, h_{\text{user}}(t), a_t) = \underbrace{W_{\text{v1}}\big((m, r, u),\, w_{ij},\, a_t\big)}_{\text{Cơ học nhân quả tường minh của v1}} \;+\; \underbrace{\Delta W_{\phi}^{\text{R-GAT}}\big(Z_t,\, h_{\text{user}}(t),\, a_t\big)}_{\text{Phần dư học sâu đa chiều của v2 Pro (Zero-Init)}}$$

Nhờ thiết kế đồng tâm này:
1. **Chung 100% Database Schema & Trajectory Log:** Bảng `InteractionTransitionRecord` sinh ra ở `v1` chính là tập dữ liệu huấn luyện trực tiếp cho `v2 Pro`.
2. **Chung 100% Runtime Interface (`ILearnerWorldModel`):** `MultiAgentRuntime`, `ProfessorAgent`, `ReActToolExecutor` và giao diện Frontend gọi cùng một giao thức duy nhất; nâng từ `v1` lên `v2 Pro` chỉ là cắm thêm module `Delta_W_RGAT` và đổi `Greedy/Rollout Planner` sang `MCTSPlanner`.
3. **Sẵn sàng cho Thực nghiệm Khoa học (*Ablation Study*):** Cho phép đặt lên bàn cân đo đạc sòng phẳng 3 thế hệ trên cùng một benchmark:
   - *Baseline 0:* Hệ thống luật đếm cứng (`wrong_attempts == 2` + `FSRS 0.35x`).
   - *Model 1:* `G-LWM v1` (1 tham số vô hướng `w_ij` trên cạnh).
   - *Model 2:* `G-LWM v2 Pro` (`v1 Prior` + `Semantic Latent R-GAT` + `ZPD MCTS`).
