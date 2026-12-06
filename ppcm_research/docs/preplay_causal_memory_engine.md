# BẢN PHÁC THẢO KIẾN TRÚC & HƯỚNG NGHIÊN CỨU ĐỘC LẬP: `PRE-PLAY CAUSAL MEMORY (PPCM)`

> **Định vị tài liệu:** Bản thiết kế độc lập dành cho **Bộ nhớ Nhân quả Dự phóng & Bộ định tuyến Chuyên gia Cấp hệ thống** (*Domain-Agnostic Agent Memory & Cognitive Router*), hoàn toàn tách biệt khỏi nhánh đặc tả sư phạm `G-LWM v1` / `v2 Pro` trong `./world-model/`.
>
> **Mục tiêu cốt lõi:** Thay thế cơ chế nén lịch sử mất mát (`/compact`) và truy xuất tương đồng bị động (Vector/Graph RAG tĩnh) bằng một **Mô hình Thế giới Đồ thị Trạng thái Khả vi siêu nhẹ (`< 5ms` CPU, `0` LLM token)** chạy mô phỏng trước mỗi lượt trả lời để chủ động gắp đúng ký ức rủi ro và kích hoạt đúng chuyên gia/bộ công cụ.

---

## 1. Đặt Vấn Đề & Ranh Giới Kiến Trúc

### 1.1. Bốn điểm nghẽn của các kiến trúc Memory hiện tại cho Long-Horizon Agent

Khi một AI Agent làm việc qua hàng chục đến hàng trăm lượt (sửa mã nguồn dự án lớn, vận hành hạ tầng, nghiên cứu dài ngày, đồng hành cá nhân hóa), 4 hướng tiếp cận phổ biến hiện nay đều bộc lộ giới hạn cấu trúc:

1. **Context Compaction (`/compact` — Tóm tắt cuốn chiếu lịch sử):**
   - **Mù tương lai (*Future-Blind Lossy Compression*):** Tại lượt 20, bộ tóm tắt không thể biết lượt 80 Agent sẽ chạm lại module nào nên thường lược bỏ các **ràng buộc âm** (*negative constraints*, ví dụ: *"tuyệt đối không ghi vào thư mục `data/` khi server đang mở cổng `:8000`"*).
   - **Trôi dạt đệ quy (*Compounding Drift*):** Tóm tắt chồng lên bản tóm tắt làm biến dạng dần tên biến, mã lỗi và điều kiện biên.
   - **Phá hủy Prefix KV-Cache:** Mỗi lần viết lại phần đầu ngữ cảnh buộc LLM phải tính toán lại toàn bộ KV-Cache từ đầu, gây tốn kém chi phí và độ trễ.

2. **Reactive Vector / Hybrid Memory (`Mem0`, `Letta`, Naive RAG):**
   - Chỉ truy xuất ký ức có từ vựng hoặc ngữ nghĩa **giống câu lệnh hiện tại** ($\text{sim}(q_t, m_k)$).
   - **Mù hệ quả bậc 2–3:** Khi người dùng yêu cầu *"Đổi kiểu `user_id` sang `UUID`"*, tìm kiếm tương đồng không thể lôi ra ký ức từ 3 ngày trước rằng *"Hàm chia shard trong `billing.py` dùng phép chia dư `user_id % 16`"* vì câu lệnh không hề nhắc tới `billing` hay `modulo`.

3. **Static / Bi-Temporal Graph Memory (`HippoRAG 2`, `Zep / Graphiti`):**
   - Giải quyết tốt việc giữ liên kết đa bước nhảy (Personalized PageRank, cạnh có hiệu lực thời gian), nhưng cơ chế lan truyền vẫn **mù độ bất định thông tin** (*không phân biệt được nút đã kiểm chứng thật với nút Agent mới đoán mò*) và **không tự học lại trọng số nhân quả** từ kết quả thành/bại thực tế của môi trường.

4. **`LLM-as-a-World-Model` (`RAP`, `WebDreamer`, `CWM`):**
   - Dùng chính LLM sinh văn bản/code để "tưởng tượng" nhiều bước trước khi làm. Cách này tiêu tốn hàng nghìn token, tăng độ trễ gấp `5–10x` và dễ tích lũy ảo giác qua các bước tự suy diễn.

---

### 1.2. Quy tắc Ranh giới Thiết kế (*Where to Put the World Model*)

Để tránh **Over-engineering**, `PPCM` đặt ranh giới cứng giữa 2 tầng:

- **KHÔNG nhúng vào ruột Transformer để gác cổng FFN Mixture-of-Experts (Token-level MoE):**
  Các FFN Expert bên trong LLM vận hành ở thang mili-giây trên từng token (xử lý cú pháp, từ loại, biểu diễn cục bộ), trong khi World Model vận hành ở thang **trạng thái, thực thể và hệ quả nhân quả**. Can thiệp vào tầng FFN vừa lệch thang thời gian vừa đòi hỏi pretrain lại hàng trăm tỷ token.
- **ĐẶT làm Tầng Điều khiển Nhận thức Tiền Sinh (`Pre-Play Cognitive Control Layer`) ngay bên ngoài LLM:**
  Chạy hoàn toàn trên CPU trong `< 5ms` trước khi gọi bất kỳ LLM đóng/mở nào để quyết định **2 việc**:
  1. **Gắp ký ức nhân quả (`What to Remember`):** Bơm đúng `200–400` tokens mảnh ký ức có giá trị phòng ngừa rủi ro cao nhất vào sát đuôi prompt (bảo toàn `100%` Prefix KV-Cache).
  2. **Định tuyến Chuyên gia Cấp hệ thống (`Which System Expert to Wake Up`):** Chọn đúng `Skill`, `Toolset`, `Sub-Agent` hoặc `LoRA Adapter` phù hợp với cấu trúc rủi ro của bước sắp tới.

---

## 2. Kiến Trúc Tổng Quát 3 Lớp (`Core Engine` ↔ `Pre-Play Router` ↔ `Domain Adapters`)

```mermaid
flowchart TD
    Task["Tác vụ / Sự kiện đầu vào q_t"] --> AdapterIn["Domain Adapter: Ánh xạ sang tập nút mục tiêu V_target"]
    AdapterIn --> Subgraph["1. Trích xuất Đồ thị con K-hop quanh V_target\nNút i: (validity v_i, freshness f_i, uncertainty u_i)\nCạnh (i, j): REQUIRES / CONFLICTS / SUPPORTS với trọng số w_ij"]
    Subgraph --> PrePlay["2. Pre-Play Causal World Model (< 5ms CPU)\n- Lan truyền rủi ro phụ thuộc Noisy-AND (F_j)\n- Lan truyền nguy cơ xung đột Noisy-OR (I_j)\n- Tính điểm phản thực tế EVB = Need(k) x Gain(m_k)"]
    PrePlay --> Router["3. Memory & System-Expert Router\n- Lọc Top-K MemoryAtom theo ngân sách token\n- Chọn chế độ chuyên gia: Explorer / ConflictGuard / Verifier / FastDirect"]
    Router --> Prompt["4. Ghép vào ĐUÔI Working Context\n(Giữ nguyên 100% Prefix KV-Cache ở đầu — KHÔNG cần /compact)"]
    Prompt --> LLM["5. Thực thi LLM + System Expert / Toolset"]
    LLM --> Env["6. Môi trường trả về Tín hiệu Kết quả thật y_t in [0, 1]"]
    Env --> Backprop["7. Cập nhật Ngược Giải tích Đóng\n- Cập nhật (v_i, f_i, u_i) & truy trách nhiệm nút cha\n- Học trực tuyến trọng số cạnh w_ij theo đạo hàm dL/dw_ij\n- Lưu sự kiện thô vào Cold Episodic Store"]
```

### Bảng Ánh Xạ Khái Quát Hóa Đa Miền (*1 Lõi Toán Học — Nhiều Bài Toán*)

Lõi `PPCM` hoàn toàn không biết khái niệm chuyên ngành của từng miền; mọi miền đều quy về cùng một cấu trúc đồ thị trạng thái $\mathcal{G}_t = (\mathcal{V}_t, \mathcal{E}_t, \mathcal{M}_t)$:

| Thành phần Lõi `PPCM` | Ý nghĩa Toán học Tổng quát | Miền 1: Coding / Autonomous Agent *(Thay thế `/compact`)* | Miền 2: Cognitive Tutoring *(Mô hình hóa Người học)* | Miền 3: SRE / Cloud Ops & Enterprise Agent |
| :--- | :--- | :--- | :--- | :--- |
| **State Node $i$** | Thực thể trạng thái cần theo dõi | File/Module, Schema, API Contract, Quy tắc của User | Khái niệm kiến thức trong đầu học viên | Microservice, Database, Chính sách vận hành |
| **`validity` ($v_i$)** | Độ vững chắc / hiệu lực hiện tại | Module đang pass test (`0.95`) hay vừa sửa chưa test (`0.30`) | Độ hiểu bản chất (`mastery`) | Sức khỏe dịch vụ / độ tuân thủ SLA |
| **`freshness` ($f_i$)** | Độ tươi thông tin theo thời gian & biến động | Số lượt/thời gian từ lần cuối đọc file hoặc chạy test | Độ nhớ tức thời theo đường cong quên (`retrievability`) | Độ mới của metric / cấu hình vừa thu thập |
| **`uncertainty` ($u_i$)** | Độ mù thông tin (*Epistemic Uncertainty*) | Mới đoán qua tên hàm (`0.85`) hay đã mở file/test thật (`0.10`) | Học sinh bấm *Skip* tự khai (`0.85`) hay đã giải bài (`0.10`) | Chưa có log kiểm chứng (`0.80`) hay đã trace thật (`0.10`) |
| **Cạnh `REQUIRES`** | Phụ thuộc nhân quả (Noisy-AND) | `router.py` phụ thuộc cứng vào schema của `auth.py` | Kiến thức tiên quyết `PREREQUISITE_OF` | `payment-api` phụ thuộc `redis-lock` |
| **Cạnh `CONFLICTS`** | Xung đột / Ràng buộc cấm (Noisy-OR) | Ràng buộc âm (*"Cấm đụng `data/` khi daemon `:8000` chạy"*) | Cặp khái niệm anh em dễ lộn `VERSUS` (`L1` vs `L2`) | Quy tắc an toàn (*"Cấm restart node chính giờ cao điểm"*) |
| **Tín hiệu $y_t \in [0,1]$** | Phản hồi khách quan từ môi trường | `pytest` Pass/Fail, Build Exit Code, User duyệt/sửa lưng | Học sinh trả lời đúng ngay / sai / đơ 35s | Cảnh báo hạ nhiệt hay gây lỗi dây chuyền |

---

### 2.2. Kiến trúc Lưu trữ Kép 2 Tầng Nối Bằng Con Trỏ (`Raw Episodic Log` ↔ `Sparse Causal Graph`)

Để vừa **không mất một chữ nào của cuộc trò chuyện**, vừa **không biến đồ thị thành đống rác mạng nhện (*Hairball*)**, dữ liệu được tách thành 2 tầng liên kết qua khóa `turn_id`:

```text
Mọi lượt tương tác (Turn 1 -> Turn N)
 │
 ├──► Tầng 1: KHO LẠNH NGUYÊN VĂN (SQLite / episodes.jsonl trên đĩa)
 │      • Lưu 100% nguyên văn lời User, phản hồi Agent, lệnh gọi tool, diff, stacktrace.
 │      • Nằm trên ổ cứng nên tốn 0 LLM token, không bao giờ xóa hay /compact.
 │              ▲
 │              │  (Con trỏ source_turn_id giúp truy xuất nguyên văn O(1) khi cần soi sâu)
 │              │
 └──► Tầng 2: ĐỒ THỊ CHỈ MỤC NHÂN QUẢ THƯA (Event-Triggered HeteroData)
        • Khung xương thực thể (Entity Nodes + cạnh REQUIRES) lấy tất định 0 đồng từ AST/Import hoặc TOC.
        • Bỏ qua ~80% lượt trao đổi trung gian thông thường.
        • Chỉ đúc nút ký ức (MemoryNode, 50-150 tokens) khi xuất hiện Sự kiện Đáng nhớ ("Surprise"):
            (1) User đặt quy tắc cấm / sửa lưng / chốt quyết định kiến trúc
            (2) Lệnh chạy tool làm thay đổi trạng thái hoặc nổ lỗi runtime / test fail
            (3) Phát hiện mâu thuẫn hoặc lỗ hổng kiến thức thực tế
```

Khi truy xuất ở lượt thứ $t$, hệ thống hỗ trợ **2 mức lấy thông tin**:
- **Mức 1 — Tóm tắt nguyên tử (`Summary Capsule`, 90% trường hợp):** Đưa thẳng đoạn văn bản cô đọng (`50–150` tokens) nằm trên `MemoryNode` thắng cuộc vào cuối prompt.
- **Mức 2 — Mở băng ghi hình gốc (`Verbatim Drill-Down`, 10% trường hợp):** Khi chế độ `EXPLORER_PROBE` cần đối chiếu từng dòng log lỗi hay đoạn code cũ, hệ thống nhảy thẳng qua con trỏ `source_turn_id` xuống Tầng 1 để đọc nguyên văn lượt hội thoại gốc.

---

## 3. Cơ Học Toán Học Giải Tích Của `PPCM` (`Zero-Param Baseline & Inductive Bias`)

Xét đồ thị con cục bộ bán kính $K$-hop (thường $K \in \{2, 3\}$) quanh tập nút mục tiêu $V_{\text{target}}$ của tác vụ hiện tại.

### 3.1. Biểu diễn Trạng thái Nút & Suy giảm Độ tươi

Mỗi nút $i \in \mathcal{V}_t$ mang vector trạng thái $s_i(t) = (v_i, f_i, u_i) \in [0, 1]^3$. Độ tươi $f_i(t)$ suy giảm tự nhiên theo khoảng cách sự kiện $\Delta \tau_i$ (tính bằng thời gian hoặc số biến động môi trường kể từ lần xác thực gần nhất):

$$f_i(t) = \left(1 + \frac{\Delta \tau_i}{\tau_0 \cdot S_i}\right)^{-1}$$

trong đó $S_i > 0$ là độ bền ổn định của nút $i$ (cấu hình tĩnh ít đổi có $S_i$ lớn; file đang sửa liên tục có $S_i$ nhỏ).

**Độ sẵn sàng tin cậy thực chất (`Effective Reliability`)** của nút $i$ sau khi chiết khấu độ mù thông tin:

$$e_i = v_i \cdot f_i \cdot (1 - \lambda_u u_i) \in [0, 1], \qquad (\lambda_u \in [0.3, 0.5])$$

---

### 3.2. Dự phóng Rủi ro Trước Hành động (`Forward Risk Rollout`)

Với mỗi nút mục tiêu $j \in V_{\text{target}}$ có độ phức tạp nội tại $\delta_j$:

1. **Độ vững bệ đỡ phụ thuộc $F_j$ (*Differentiable Noisy-AND* trên tập `REQUIRES` $\mathcal{N}_{\text{req}}(j)$):**
   $$F_j(s, w) = \prod_{i \in \mathcal{N}_{\text{req}}(j)} \Big(1 - w_{ij}(1 - e_i)\Big) \in (0, 1]$$
   Chỉ cần một mắt xích phụ thuộc cốt tử ($w_{ij} \to 1$) đang hỏng hoặc quá cũ/mù ($e_i \to 0$), toàn bộ tích $F_j$ lập tức sụt mạnh để báo động.

2. **Nguy cơ vi phạm ràng buộc / xung đột $I_j$ (*Differentiable Noisy-OR* trên tập `CONFLICTS` $\mathcal{N}_{\text{conf}}(j)$):**
   $$I_j(s, w) = 1 - \prod_{k \in \mathcal{N}_{\text{conf}}(j) \setminus \mathcal{C}_{\text{active}}} \Big(1 - w_{kj} \cdot \psi_{kj}(s)\Big) \in [0, 1)$$
   trong đó $\mathcal{C}_{\text{active}}$ là tập các ràng buộc đã nằm sẵn trong cửa sổ hội thoại gần nhất, và $\psi_{kj}(s) \in [0, 1]$ đo cường độ kích hoạt nguồn xung đột:
   - Với **ràng buộc cấm của hệ thống/người dùng** (*Hard Invariant*): $\psi_{kj}(s) = v_k$ (luôn cao chừng nào quy tắc cấm còn hiệu lực).
   - Với **nhiễu chuyển di âm** (*Negative Transfer* giữa 2 quy trình/khái niệm na ná nhau): $\psi_{kj}(s) = v_k f_k (1 - v_j)$.

3. **Xác suất thành công cơ sở nếu hành động ngay mà KHÔNG nạp thêm ký ức ($\hat{p}_{\text{base}}$):**
   $$\hat{p}_{\text{base}}(j) = \sigma\!\Big(\gamma_0 + \gamma_F F_j(s, w) - \gamma_I I_j(s, w) - \delta_j\Big)$$

---

### 3.3. Tuyển chọn Ký ức Phản thực tế theo Nguyên lý `EVB = Need × Gain`

Thay vì xếp hạng mảnh ký ức $m_k$ theo độ giống văn bản với câu hỏi, `PPCM` mở rộng công thức **Expected Value of Backup** (Mattar & Daw, 2018) sang không gian đồ thị nhân quả:

1. **$\text{Need}(k)$ — Xác suất quỹ đạo sắp chạm tới nút/cạnh $k$:**
   Gọi $w_{k \leadsto j}$ là trọng số đường truyền nhân quả mạnh nhất từ $k$ tới $j \in V_{\text{target}}$ trong $K$ bước nhảy (với hệ số suy giảm bước nhảy $\gamma_{\text{hop}} \approx 0.65$):
   $$\text{Need}(k) = 1 - \prod_{j \in V_{\text{target}}} \big(1 - w_{k \leadsto j}\big)$$

2. **$\text{Gain}(m_k)$ — Mức tăng xác suất thành công nếu nạp mảnh ký ức $m_k$ vào Prompt:**
   Mô phỏng phép bơm ký ức giả định $\tilde{s}, \tilde{w} = \text{Inject}(s, w, m_k)$:
   - Nếu $m_k$ là ký ức xác thực trạng thái của nút phụ thuộc $k$: khôi phục độ tươi $\tilde{f}_k \leftarrow \max(f_k, 0.95)$ và giảm độ mù $\tilde{u}_k \leftarrow 0.5 \, u_k$.
   - Nếu $m_k$ là mảnh cảnh báo trên cạnh xung đột $(k, j)$: dập tắt nguy cơ vi phạm vô ý $\tilde{w}_{kj}^{\text{conf}} \leftarrow 0.15 \, w_{kj}$.

   Độ lợi kỳ vọng của mảnh ký ức $m_k$:
   $$\text{Gain}(m_k) = \max_{j \in V_{\text{target}}} \Big[\hat{p}\big(j \mid \tilde{s}, \tilde{w}\big) - \hat{p}_{\text{base}}(j)\Big]$$

3. **Điểm ưu tiên chuẩn hóa theo chi phí Token ($\text{Score}$):**
   $$\text{Score}(m_k) = \frac{\text{Need}(k) \times \text{Gain}(m_k)}{\big(\text{Tokens}(m_k)\big)^\alpha}, \qquad (\alpha \approx 0.5)$$

> [!IMPORTANT]
> **Hệ quả tự nhiên của công thức `Need × Gain`:**
> - **Chống nạp thừa:** Nút phụ thuộc rất quan trọng ($\text{Need} \approx 0.95$) nhưng vừa mới đọc ở ngay lượt trước ($e_k \approx 0.95 \implies \text{Gain} \approx 0$) sẽ có $\text{Score} \approx 0$ — không tốn thêm 1 token nào.
> - **Bắt trúng mìn ẩn xa câu hỏi:** Một quy tắc cấm hoặc phụ thuộc ngầm cách 2 bước nhảy không chung bất kỳ từ khóa nào với câu lệnh hiện tại nhưng có $w_{kj}$ cao và đang bị khuất ($I_j$ cao hoặc $f_k$ thấp) sẽ cho cả $\text{Need}$ lẫn $\text{Gain}$ lớn $\implies$ được gắp chính xác vào đầu bảng ưu tiên.

---

### 3.4. Định tuyến Chuyên gia Cấp Hệ thống (`System-Level Expert Routing`)

Từ bộ chỉ số rủi ro $(F_j, I_j, u_i)$ vừa tính trong cùng lượt Pre-Play, Router chọn ngay chế độ thực thi và chuyên gia tương ứng trước khi gọi LLM:

| Điều kiện kích hoạt trên Đồ thị con | Chế độ Expert được bật | Hành vi điều phối cụ thể |
| :--- | :--- | :--- |
| $\max_{i \in \mathcal{N}_{\text{req}}(j)} (w_{ij} \cdot u_i) \ge \theta_{\text{probe}}$ | **`EXPLORER_PROBE`** | Chặn sinh câu trả lời/sửa code mù; bắt buộc gọi tool thu thập thông tin thật (`read_file`, query schema, hoặc đặt 1 câu hỏi chẩn đoán ngắn) để xóa $u_i$ trước. |
| $I_j \ge \theta_{\text{conflict}}$ | **`CONFLICT_GUARD`** | Đính kèm mảnh ký ức ràng buộc âm vào đuôi prompt + bật checklist kiểm tra hậu điều kiện (Critic / Guardrail). |
| $F_j < \theta_{\text{verify}}$ hoặc tác vụ hình thức | **`VERIFIER_SANDBOX`** | Cấp quyền cho bộ công cụ kiểm chứng tất định (`pytest`, trình biên dịch, `SymPy`, linter) chạy vòng lặp xác minh trước khi chốt. |
| $F_j \ge \theta_{\text{safe}},\; I_j < \theta_{\text{conflict}},\; u_{\max} < \theta_{\text{probe}}$ | **`FAST_DIRECT`** | Tắt các sub-agent/tool phụ trợ không cần thiết, gọi thẳng đường nhanh nhất để tiết kiệm tối đa độ trễ và token. |

### 3.5. Cấu trúc Ngữ cảnh Bảo toàn 100% Prefix KV-Cache

Thay vì dùng `/compact` cắt gọt làm hỏng đầu chuỗi prompt, ngữ cảnh gửi tới LLM luôn giữ bố cục bất biến ở phần đầu:

```text
┌──────────────────────────────────────────────────────────────┐
│ 1. System Instructions & Core Tool Schemas (Bất biến - Cache)│
├──────────────────────────────────────────────────────────────┤
│ 2. Cửa sổ Lượt Hội thoại Gần nhất (Append-only Sliding Tail) │
├──────────────────────────────────────────────────────────────┤
│ 3. [PRE-PLAY CAPSULE: 200-400 tokens gắp từ EVB Top-K +      │
│     Chỉ thị ngắn của System Expert vừa được chọn]            │
└──────────────────────────────────────────────────────────────┘
```

---

### 3.6. Học Ngược Giải Tích Đóng Từ Kết Quả Thật ($y_t \in [0, 1]$)

Sau khi LLM/Agent hành động và nhận kết quả thực tế $y_t \in [0, 1]$ (ví dụ `1.0` nếu test xanh / user hài lòng ngay; `0.0` nếu lệnh lỗi, vi phạm ràng buộc hoặc bị user sửa lưng):

1. **Cập nhật trạng thái nút & Truy vết nút gây lỗi:**
   - Giảm độ mù tại các nút vừa được kiểm chứng thật: $u_j \leftarrow \max(0.05,\; 0.5 \, u_j)$, đặt lại $f_j \leftarrow 1.0$.
   - Nếu thất bại ($y_t = 0.0$), phân bổ trọng số nghi ngờ ngược về các nút phụ thuộc $i \in \mathcal{N}_{\text{req}}(j)$:
     $$\beta_i = \frac{w_{ij}(1 - e_i)(0.5 + u_i)}{\sum_{q \in \mathcal{N}_{\text{req}}(j)} w_{qj}(1 - e_q)(0.5 + u_q) + \epsilon}$$
     Nút nào có $w_{ij}$ lớn mà trước đó chưa kiểm chứng kỹ ($u_i$ cao) sẽ bị hạ $v_i$ và đẩy độ ưu tiên kiểm tra lên cao nhất ở lượt kế tiếp.

2. **Cập nhật trực tuyến trọng số cạnh $w_{ij}$ bằng Đạo hàm Đóng:**
   Với hàm mất mát Cross-Entropy $\mathcal{L}(y_t, \hat{p}) = -[y_t \ln \hat{p} + (1 - y_t)\ln(1 - \hat{p})]$ trên xác suất dự báo $\hat{p}$ lúc thực thi:
   - Trên cạnh phụ thuộc `REQUIRES`:
     $$\frac{\partial \mathcal{L}}{\partial w_{ij}} = (\hat{p} - y_t) \cdot \gamma_F \cdot F_j \cdot \frac{-(1 - e_i)}{1 - w_{ij}(1 - e_i)}$$
   - Trên cạnh xung đột `CONFLICTS` (với $\rho_{\text{act}} = 0.15$ nếu đã tiêm cảnh báo, ngược lại $1.0$):
     $$\frac{\partial \mathcal{L}}{\partial w_{kj}} = (\hat{p} - y_t) \cdot (-\gamma_I) \cdot (1 - I_j) \cdot \frac{\rho_{\text{act}} \, \psi_{kj}}{1 - \rho_{\text{act}} w_{kj} \psi_{kj}}$$
   - Chiếu về miền hợp lệ:
     $$w \leftarrow \text{clip}\!\left(w - \eta_w \frac{\partial \mathcal{L}}{\partial w},\; 0.05,\; 0.98\right)$$

   Nhờ cơ chế này, bất kỳ mối phụ thuộc ngầm hay ràng buộc nào từng làm Agent vấp ngã thực tế ($y_t = 0$ khi mô hình chủ quan đoán $\hat{p}$ cao) đều tự động tăng mạnh $w_{ij}$ — tạo ra **"phản xạ có điều kiện"** ở các phiên làm việc sau.

---

## 4. Kiến Trúc `Counterfactual Graph-JEPA` & Quy Trình Huấn Luyện 2 Pha Trên `PyTorch Geometric`

### 4.1. Từ GNN Chấm điểm Tĩnh đến `Counterfactual Graph-JEPA` Chuẩn World Model

Để mô hình thực sự là một **World Model dự đoán chuyển dịch trạng thái** (thay vì chỉ là một bộ xếp hạng tĩnh 1 bước trên GraphRAG) đồng thời **khái quát hóa Zero-Shot sang dự án mới**, tầng học sâu trên `PyTorch Geometric (PyG)` được thiết kế theo kiến trúc **Joint-Embedding Predictive Architecture (Graph-JEPA)** gồm **4 khối** (`~3M–5M` tham số, suy luận CPU `< 5ms`):

```mermaid
flowchart LR
    Gt["Đồ thị hiện tại G_t"] --> Enc["Context Encoder E_theta\n(HGTConv trên HeteroData)"]
    Enc --> Zt["Trạng thái ẩn Z_t"]
    Zt --> PredNull["Latent Predictor P_phi\n(Kịch bản m = null, cuộn H bước)"]
    Zt --> PredMem["Latent Predictor P_phi\n(Kịch bản bơm thử m = m_k, cuộn H bước)"]
    PredNull --> ValNull["Value Readout V_psi(Z_hat_null)"]
    PredMem --> ValMem["Value Readout V_psi(Z_hat_mk)"]
    ValNull --> Diff["EVB(m_k) = V_psi(Z_hat_mk) - V_psi(Z_hat_null)"]
    ValMem --> Diff
    Gt1["Đồ thị bước kế G_{t+1}\n(Chỉ dùng lúc Train)"] -.-> Ema["EMA Target Encoder E_theta_bar\n(Stop-Gradient)"]
    Ema -.-> LossJ["Khớp biểu diễn ẩn L_JEPA + VICReg"]
    PredNull -.-> LossJ
```

1. **Context Encoder $E_\theta(\mathcal{G}_t) \to \mathbf{Z}_t$:** Ánh xạ đồ thị dị thể hiện tại sang không gian biểu diễn ẩn của các nút thực thể và nút ký ức.
2. **Action- & Memory-Conditioned Latent Predictor $P_\phi(\mathbf{Z}_t, \mathbf{a}_t, \mathbf{z}_m) \to \widehat{\mathbf{Z}}_{t+1}^{(m)}$:**
   Dự phóng **trạng thái ẩn kế tiếp của các nút thực thể** dưới tác động của ý định hành động $\mathbf{a}_t = \text{Proj}(\mathbf{q}_t)$ và can thiệp ký ức $m \in \{\varnothing\} \cup \mathcal{M}_{\text{sub}}$. Có thể cuộn lặp $H$ bước ($H \in \{1, 2\}$) hoàn toàn trong không gian vector ẩn để bắt hiệu ứng dây chuyền bậc cao:
   $$\widehat{\mathbf{Z}}_{t+h}^{(m)} = P_\phi\!\Big(\widehat{\mathbf{Z}}_{t+h-1}^{(m)},\; \mathbf{a}_t,\; \mathbf{z}_m\Big), \qquad \widehat{\mathbf{Z}}_t^{(m)} = \mathbf{Z}_t$$
3. **EMA Target Encoder $E_{\bar{\theta}}(\mathcal{G}_{t+1}) \to \mathbf{Z}_{t+1}^*$ *(Chỉ tồn tại lúc Huấn luyện)*:**
   Mã hóa đồ thị thực tế ở bước $t+1$ làm mục tiêu tự giám sát cho $P_\phi$. Trọng số $\bar{\theta}$ cập nhật bằng trung bình động mũ $\bar{\theta} \leftarrow \tau \bar{\theta} + (1 - \tau)\theta$ ($\tau = 0.996$, ngắt gradient) và bị loại bỏ hoàn toàn lúc suy luận.
4. **Value & Expert Readout $V_\psi(\widehat{\mathbf{Z}}_{t+H}^{(m)}) \to \hat{p}_{\text{pass}}^{(m)}$:**
   Đánh giá xác suất thành công ngay trên **trạng thái tương lai dự phóng**. Khi đó độ lợi phản thực tế của mảnh ký ức $m_k$ là hiệu số giá trị giữa hai tương lai:
   $$\widehat{\text{EVB}}(m_k) = V_\psi\!\Big(\widehat{\mathbf{Z}}_{t+H}^{(+m_k)}\Big) - V_\psi\!\Big(\widehat{\mathbf{Z}}_{t+H}^{(\varnothing)}\Big)$$

---

### 4.2. Đơn vị Dữ liệu Huấn luyện & Nguồn Thu thập Tự giám sát

- **Quỹ đạo gốc (*Raw Trajectory*):** Một phiên làm việc dài hạn gồm $T \in [30, 150]$ bước tương tác liên tiếp:
  $$\tau = \Big(\big(o_1, a_1, y_1\big),\; \big(o_2, a_2, y_2\big),\; \dots,\; \big(o_T, a_T, y_T\big)\Big)$$
- **Hai dạng mẫu huấn luyện trích từ quỹ đạo:**
  1. **Mẫu chuyển tiếp tự giám sát cho Pha 1 (`Transition Tuple` — tận dụng 100% mọi bước $t$):**
     $$\text{Trans}_t = \Big(\mathcal{G}_t,\; \mathbf{q}_t,\; \mathcal{C}_t,\; \mathcal{G}_{t+1},\; y_t\Big)$$
  2. **Mẫu phản thực tế cho Pha 2 (`Counterfactual Tuple` — chỉ đào tại các bước nhạy cảm/vấp lỗi):**
     $$\text{CF}_t = \Big(\mathcal{G}_t,\; \mathbf{q}_t,\; V_{\text{target}}^{(t)},\; y_t^{(\varnothing)},\; \big\{\Delta y(m_k)\big\}_{m_k \in \mathcal{M}_{\text{sub}}}\Big)$$
- **Nguồn dữ liệu thực tế (100% chấm tự động, không gán nhãn tay):**
  1. **Coding & Tool-Use Trajectories:** Quỹ đạo giải bài nhiều bước trên *SWE-bench*, *SWE-smith*, *AppWorld* hoặc log chạy Agent công khai (*OpenHands / SWE-agent trajectories*) có bộ `pytest` chấm tự động.
  2. **Human / Learner Trajectories:** Chuỗi tương tác dài hạn trên *EdNet*, *ASSISTments* hoặc log thực nghiệm của `Your-Learning`.
  3. **Multi-Session Conversational State:** Các bộ hội thoại dài có cập nhật trạng thái/mâu thuẫn theo thời gian như *LoCoMo* và *LongMemEval*.

---

### 4.3. Đặc tả Tensor Đặc trưng trong `torch_geometric.data.HeteroData`

Với mô hình nhúng văn bản nền có số chiều $d_s = 384$ (ví dụ `FastEmbed` / `bge-small` / `CodeBERT` chạy CPU), mỗi snapshot $\mathcal{G}_{<t}$ là một đối tượng `HeteroData` gồm **2 loại nút** và **4 loại cạnh**:

#### A. Tensor Nút Thực thể Môi trường — `data["entity"].x` $\in \mathbb{R}^{N_e \times (384 + 8)}$

Ghép nối vector ngữ nghĩa tĩnh $\mathbf{h}_i^{\text{sem}} \in \mathbb{R}^{384}$ (tên file/hàm + chữ ký hoặc định nghĩa ngắn) với **8 đặc trưng động lực học trạng thái $\mathbf{s}_i^{\text{dyn}}(t) \in \mathbb{R}^8$**:

| Chỉ số chiều | Tên đặc trưng | Công thức / Miền giá trị | Ý nghĩa vật lý cho GNN học |
| :---: | :--- | :---: | :--- |
| `0` | `validity_rate` | $[0, 1]$ | Tỷ lệ thành công trung bình động (EMA) của các hành động chạm tới thực thể $i$. |
| `1` | `turns_since_verified` | $\ln(1 + \Delta t_{\text{ver}}) / 5$ | Khoảng cách số lượt từ lần cuối đọc hoặc chạy kiểm tra trực tiếp thực thể $i$ (*độ cũ*). |
| `2` | `edits_since_verified` | $\ln(1 + n_{\text{mut}}) / 3$ | Số biến động sửa đổi trên $i$ hoặc hàng xóm 1-hop kể từ lần test xanh cuối (*nguy cơ thối trạng thái*). |
| `3` | `epistemic_uncertainty` | $[0, 1]$ | Khởi tạo `1.0` nếu Agent chưa từng mở đọc/test trực tiếp $i$; giảm dần về `0.05` khi đã kiểm chứng. |
| `4` | `past_fail_count` | $\ln(1 + n_{\text{fail}}) / 3$ | Số lần thực thể $i$ từng xuất hiện trong stacktrace lỗi hoặc pha sửa lưng trước đó. |
| `5` | `in_degree_norm` | $\ln(1 + \deg_{\text{in}}(i)) / 4$ | Số lượng thành phần khác phụ thuộc vào $i$ (*bán kính nổ nếu $i$ gãy*). |
| `6` | `out_degree_norm` | $\ln(1 + \deg_{\text{out}}(i)) / 4$ | Mức độ phụ thuộc của $i$ vào các thành phần nền bên dưới. |
| `7` | `query_cos_sim` | $[-1, 1]$ | Độ tương đồng trực tiếp $\cos(\mathbf{h}_i^{\text{sem}}, \mathbf{q}_t)$ với tác vụ hiện tại. |

#### B. Tensor Nút Ký ức Nguyên tử — `data["memory"].x` $\in \mathbb{R}^{N_m \times (384 + 9)}$

Ghép nối vector ngữ nghĩa mảnh ký ức $\mathbf{h}_m^{\text{sem}} \in \mathbb{R}^{384}$ với **9 đặc trưng siêu dữ liệu ký ức $\mathbf{s}_m^{\text{meta}}(t) \in \mathbb{R}^9$**:

| Chỉ số chiều | Tên đặc trưng | Công thức / Miền giá trị | Ý nghĩa vật lý cho GNN học |
| :---: | :--- | :---: | :--- |
| `0..2` | `mem_type_onehot` | $\{0, 1\}^3$ | One-hot 3 nhóm: `HARD_CONSTRAINT` (quy tắc cấm), `FAILURE_SCAR` (vết lỗi cũ), `STATE_FACT` (quyết định/trạng thái). |
| `3` | `age_turns` | $\ln(1 + t - t_m) / 5$ | Độ trôi thời gian kể từ lượt tạo ra mảnh ký ức $m$. |
| `4` | `is_active_valid` | $\{0, 1\}$ | Cờ hiệu lực hai chiều thời gian (`0` nếu đã bị một mảnh ký ức mới hơn phủ định/thay thế). |
| `5` | `surprise_severity` | $[0, 1]$ | Cường độ bất ngờ lúc tạo nút (crash cứng / user nhắc nhở trực tiếp $= 1.0$; ghi chú thường $= 0.3$). |
| `6` | `token_cost_norm` | $\text{Tokens}(m) / 250$ | Chi phí độ dài token chuẩn hóa để mô hình cân đối lợi ích trên mỗi token. |
| `7` | `in_recent_window` | $\{0, 1\}$ | Bằng `1` nếu lượt gốc `source_turn_id` vẫn đang nằm trong cửa sổ chat ngắn hạn (giúp GNN tự học $\text{Gain} \approx 0$). |
| `8` | `query_cos_sim` | $[-1, 1]$ | Độ tương đồng bề mặt $\cos(\mathbf{h}_m^{\text{sem}}, \mathbf{q}_t)$ (kết hợp liền mạch RAG từ khóa và suy luận đồ thị). |

#### C. Bốn Loại Cạnh Dị thể (`edge_index` & `edge_attr` $\in \mathbb{R}^{E \times 4}$)

| Bộ ba kiểu cạnh trong PyG (`EdgeType`) | Nguồn khởi tạo | Ý nghĩa truyền tin |
| :--- | :--- | :--- |
| `("entity", "requires", "entity")` | Tự động `0` đồng từ AST (`imports`, `calls`, schema) hoặc cây tiên quyết | Truyền rủi ro sập bệ đỡ và độ mù thông tin dọc theo chuỗi phụ thuộc. |
| `("entity", "co_failed", "entity")` | Tự động từ stacktrace / commit sửa lỗi chung | Đánh dấu hai thành phần có tương tác ngầm lúc chạy dù không gọi nhau trực tiếp trong AST. |
| `("memory", "governs", "entity")` | Lúc sinh `MemoryNode` từ sự kiện Surprise | Gắn mảnh ký ức/ràng buộc $m$ vào các thực thể chịu sự chi phối của nó *(cùng cạnh ngược `rev_governs` để truyền tin 2 chiều)*. |
| `("memory", "supersedes", "memory")` | Khi quyết định/trạng thái mới ghi đè quyết định cũ | Triệt tiêu điểm số của các ký ức đã hết hiệu lực thời gian. |

Mỗi cạnh mang vector thuộc tính 4 chiều `edge_attr = [confidence_init, time_gap_norm, co_fail_freq, is_conflict_flag]`.

---

### 4.4. Quy trình Huấn luyện 2 Pha (*Self-Supervised JEPA + Counterfactual Finetuning*)

Thiết kế 2 pha giải quyết trọn vẹn bài toán chi phí tính toán: tận dụng hàng chục nghìn bước chuyển tiếp log tĩnh miễn phí ở Pha 1, và chỉ cần một lượng nhỏ mẫu chạy lại sandbox ở Pha 2:

#### Pha 1 — Tiền huấn luyện Động lực học Tự giám sát (`Self-Supervised JEPA Pretraining` — `0` đồng LLM)
- Trên mọi cặp bước chuyển tiếp $(\mathcal{G}_t, \mathbf{q}_t, \mathcal{C}_t) \to \mathcal{G}_{t+1}$ có sẵn trong kho log lịch sử, $P_\phi$ dự đoán biểu diễn ẩn của các nút thực thể ở bước $t+1$ khớp với đầu ra $\mathbf{Z}_{t+1}^* = \text{sg}\big(E_{\bar{\theta}}(\mathcal{G}_{t+1})\big)$ của nhánh EMA.
- Để **chống sập không gian ẩn (*Representation Collapse*)**, hàm mất mát kết hợp khoảng cách dự đoán chuẩn hóa L2 với điều chuẩn phương sai – hiệp phương sai **VICReg** ($\mathcal{L}_{\text{VICReg}}$ ép độ lệch chuẩn từng chiều ẩn $\ge 1$ và khử tương quan giữa các chiều):
  $$\mathcal{L}_{\text{Pha 1}}(\theta, \phi) = \frac{1}{|V_{\text{shared}}|} \sum_{i \in V_{\text{shared}}} \left\| \frac{\widehat{\mathbf{z}}_{i, t+1}}{\|\widehat{\mathbf{z}}_{i, t+1}\|_2} - \text{sg}\!\left(\frac{\mathbf{z}_{i, t+1}^*}{\|\mathbf{z}_{i, t+1}^*\|_2}\right) \right\|_2^2 + \beta_{\text{vic}} \, \mathcal{L}_{\text{VICReg}}(\mathbf{Z}_t)$$
- Kết thúc Pha 1 (chạy vài giờ trên 1 GPU đơn lẻ), $E_\theta$ và $P_\phi$ đã nắm vững quy luật lan truyền trạng thái của môi trường mà chưa tốn bất kỳ lần chạy lại sandbox nào.

#### Pha 2 — Tinh chỉnh Giá trị Phản thực tế (`Hindsight Counterfactual Finetuning`)
- Sử dụng **1 model mở nhỏ chạy local** (như `Qwen-2.5-7B` hoặc `Llama-3.1-8B`) để khai phá khoảng `1,000 – 2,000` tình huống vấp lỗi thật ($y_t^{(\varnothing)} = 0$). Dùng thông báo lỗi hậu nghiệm dò ngược các mảnh ký ức ứng viên $m \in \mathcal{M}_{<t}$, thử chèn $m$ vào bước $t$ trong sandbox để thu nhãn độ lợi nhân quả tự động:
  $$\Delta y(m) = \max\!\big(0,\; y_t^{(+m)} - y_t^{(\varnothing)}\big) \in [0, 1]$$
  *(Các mảnh có $\cos(\mathbf{h}_m^{\text{sem}}, \mathbf{q}_t)$ cao nhưng $\Delta y(m) = 0$ đóng vai trò **Hard Negatives**).*
- Tinh chỉnh đồng thời $(\theta, \phi, \psi)$ với hàm mục tiêu tổng hợp:
  $$\mathcal{L}_{\text{Pha 2}} = \mathcal{L}_{\text{Pha 1}} + \lambda_{\text{val}} \mathcal{L}_{\text{BCE}}\!\Big(V_\psi(\widehat{\mathbf{Z}}_{t+H}^{(\varnothing)}),\, y_t^{(\varnothing)}\Big) + \lambda_{\text{cf}} \mathcal{L}_{\text{ListNet}}\!\Big(\widehat{\text{EVB}}(\mathcal{M}_{\text{sub}}),\, \Delta y(\mathcal{M}_{\text{sub}})\Big) + \lambda_{\text{exp}} \mathcal{L}_{\text{CE}}\big(\hat{\mathbf{z}}_{\text{expert}},\, c_t^*\big)$$
- **Lúc Suy luận thực tế (`Frozen Model + Dynamic Graph`):** Bỏ nhánh $E_{\bar{\theta}}$, đóng băng hoàn toàn $(\theta, \phi, \psi)$ để chạy CPU `< 5ms` cho **bất kỳ họ LLM nào** (`Claude`, `Gemini`, `GPT`, `DeepSeek`), trong khi tri thức mới của phiên hiện tại được cập nhật trực tiếp vào cấu trúc và các chiều động của `HeteroData`.

---

### 4.5. Mã Nguồn Khung `CounterfactualGraphJEPA` Chuẩn `PyTorch Geometric`

```python
import copy
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch_geometric.data import HeteroData
from torch_geometric.nn import HGTConv, Linear


class HeteroContextEncoder(nn.Module):
    """Encodes heterogeneous state + memory graph into latent node representations Z_t."""

    def __init__(
        self,
        metadata: tuple[list[str], list[tuple[str, str, str]]],
        sem_dim: int = 384,
        ent_dyn_dim: int = 8,
        mem_meta_dim: int = 9,
        hidden_dim: int = 128,
        num_heads: int = 4,
        num_layers: int = 3,
    ) -> None:
        super().__init__()
        self.ent_proj = nn.Sequential(
            Linear(sem_dim + ent_dyn_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
        )
        self.mem_proj = nn.Sequential(
            Linear(sem_dim + mem_meta_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
        )
        self.convs = nn.ModuleList(
            [HGTConv(hidden_dim, hidden_dim, metadata, heads=num_heads) for _ in range(num_layers)]
        )
        self.norms = nn.ModuleList([nn.LayerNorm(hidden_dim) for _ in range(num_layers)])

    def forward(self, data: HeteroData) -> dict[str, torch.Tensor]:
        x_dict = {
            "entity": self.ent_proj(data["entity"].x),
            "memory": self.mem_proj(data["memory"].x),
        }
        for conv, norm in zip(self.convs, self.norms):
            out_dict = conv(x_dict, data.edge_index_dict)
            for ntype in x_dict:
                if ntype in out_dict and out_dict[ntype] is not None:
                    x_dict[ntype] = norm(x_dict[ntype] + F.gelu(out_dict[ntype]))
        return x_dict


class LatentTransitionPredictor(nn.Module):
    """Rolls entity latent state Z_t forward H steps under action a_t and memory intervention z_m."""

    def __init__(self, hidden_dim: int = 128) -> None:
        super().__init__()
        self.null_mem_token = nn.Parameter(torch.zeros(1, hidden_dim))
        self.step_gru = nn.GRUCell(hidden_dim * 2, hidden_dim)
        self.neighbor_gate = nn.Sequential(
            Linear(hidden_dim * 2, hidden_dim),
            nn.GELU(),
            Linear(hidden_dim, hidden_dim),
        )
        self.norm = nn.LayerNorm(hidden_dim)

    def forward(
        self,
        z_ent: torch.Tensor,          # [N_e, D]
        req_edge_index: torch.Tensor, # [2, E_req] ('entity', 'requires', 'entity')
        action_h: torch.Tensor,       # [1, D]
        mem_interventions: torch.Tensor,  # [B, D] where B = 1 (null) or N_m candidates
        rollout_steps: int = 2,
    ) -> torch.Tensor:
        bsz, n_ent, dim = mem_interventions.size(0), z_ent.size(0), z_ent.size(1)
        state = z_ent.unsqueeze(0).expand(bsz, -1, -1).contiguous()  # [B, N_e, D]
        cond = torch.cat(
            [action_h.expand(bsz, -1), mem_interventions], dim=-1
        ).unsqueeze(1).expand(-1, n_ent, -1)                         # [B, N_e, 2D]

        src, dst = req_edge_index[0], req_edge_index[1]
        for _ in range(rollout_steps):
            agg = torch.zeros_like(state)
            if src.numel() > 0:
                msg = self.neighbor_gate(torch.cat([state[:, src], state[:, dst]], dim=-1))
                agg.index_add_(1, dst, msg)
            updated = self.step_gru(
                cond.reshape(bsz * n_ent, dim * 2),
                (state + agg).reshape(bsz * n_ent, dim),
            ).view(bsz, n_ent, dim)
            state = self.norm(state + updated)
        return state  # [B, N_e, D]


class CounterfactualGraphJEPA(nn.Module):
    """Full 2-Phase Graph-JEPA World Model with EMA Target Encoder and Counterfactual EVB Readout."""

    def __init__(
        self,
        metadata: tuple[list[str], list[tuple[str, str, str]]],
        sem_dim: int = 384,
        hidden_dim: int = 128,
        num_experts: int = 4,
        rollout_steps: int = 2,
    ) -> None:
        super().__init__()
        self.rollout_steps = rollout_steps
        self.online_encoder = HeteroContextEncoder(metadata, sem_dim=sem_dim, hidden_dim=hidden_dim)
        self.target_encoder = copy.deepcopy(self.online_encoder)
        for p in self.target_encoder.parameters():
            p.requires_grad = False

        self.action_proj = Linear(sem_dim, hidden_dim)
        self.predictor = LatentTransitionPredictor(hidden_dim=hidden_dim)

        self.value_head = nn.Sequential(
            Linear(hidden_dim * 2 + 1, hidden_dim),
            nn.GELU(),
            Linear(hidden_dim, 1),
        )
        self.expert_head = nn.Sequential(
            Linear(hidden_dim * 2, hidden_dim // 2),
            nn.GELU(),
            Linear(hidden_dim // 2, num_experts),
        )

    @torch.no_grad()
    def update_ema(self, tau: float = 0.996) -> None:
        for p_on, p_tg in zip(self.online_encoder.parameters(), self.target_encoder.parameters()):
            p_tg.data.mul_(tau).add_(p_on.data, alpha=1.0 - tau)

    def forward(
        self,
        data: HeteroData,
        query_emb: torch.Tensor,       # [384]
        target_ent_idx: torch.Tensor,  # [M]
    ) -> dict[str, torch.Tensor]:
        z_dict = self.online_encoder(data)
        z_ent, z_mem = z_dict["entity"], z_dict["memory"]
        a_h = F.gelu(self.action_proj(query_emb.unsqueeze(0)))  # [1, D]

        req_edges = data["entity", "requires", "entity"].edge_index
        # Batch index 0 = null intervention (no memory); indices 1..N_m = candidate memories
        all_interventions = torch.cat([self.predictor.null_mem_token, z_mem], dim=0)  # [1 + N_m, D]
        z_future_all = self.predictor(
            z_ent, req_edges, a_h, all_interventions, rollout_steps=self.rollout_steps
        )  # [1 + N_m, N_e, D]

        z_target_future = z_future_all[:, target_ent_idx, :].mean(dim=1)              # [1 + N_m, D]
        token_costs = torch.cat(
            [
                torch.zeros(1, 1, device=z_ent.device),
                data["memory"].x[:, 384 + 6 : 384 + 7],
            ],
            dim=0,
        )
        val_in = torch.cat(
            [z_target_future, a_h.expand(z_target_future.size(0), -1), token_costs],
            dim=-1,
        )
        v_logits = self.value_head(val_in).squeeze(-1)  # [1 + N_m]
        v_null_logit = v_logits[0]
        v_mem_logits = v_logits[1:]

        # Counterfactual EVB = predicted future value with m_k minus baseline future value without memory
        evb_scores = torch.sigmoid(v_mem_logits) - torch.sigmoid(v_null_logit)
        expert_logits = self.expert_head(
            torch.cat([z_target_future[0:1], a_h], dim=-1)
        ).squeeze(0)

        return {
            "z_ent_t": z_ent,
            "z_future_null": z_future_all[0],
            "p_null_logit": v_null_logit,
            "evb_scores": evb_scores,
            "expert_logits": expert_logits,
        }


def vicreg_anti_collapse_loss(z: torch.Tensor, eps: float = 1e-4) -> torch.Tensor:
    """Prevents representation collapse during Phase-1 self-supervised Graph-JEPA pretraining."""
    if z.size(0) < 2:
        return z.new_tensor(0.0)
    std = torch.sqrt(z.var(dim=0) + eps)
    var_loss = F.relu(1.0 - std).mean()
    z_centered = z - z.mean(dim=0, keepdim=True)
    cov = (z_centered.T @ z_centered) / (z.size(0) - 1)
    off_diag = cov - torch.diag(torch.diag(cov))
    cov_loss = off_diag.pow(2).sum() / z.size(1)
    return var_loss + 0.04 * cov_loss
```

---

## 5. Mệnh Đề Lý Thuyết, Lộ Trình 4 Chặng & Thiết Kế Package (`causal_memory`)

### 5.1. Cơ sở Lý thuyết Đối chứng với `/compact` (*Theoretical Proposition*)

Bài báo đặt nền móng lý thuyết qua phép so sánh dung lượng thông tin giữa **Nén tóm tắt Markovian (`/compact`)** và **Truy hồi Phản thực tế Cục bộ (`Counterfactual Graph-JEPA`)**:

> **Mệnh đề (Giới hạn Mất mát Thông tin của Context Compaction vs. Độ bất biến theo Chiều dài phiên của `PPCM`):**
> Xét một phiên tương tác độ dài $T$ sinh ra $K = \Theta(T)$ ràng buộc/biến đổi trạng thái độc lập, nhưng mỗi hành động tại bước $t$ chỉ chịu chi phối nhân quả bởi một đồ thị con cục bộ có bậc phụ thuộc tối đa $d \ll K$ trong bán kính $H$ bước nhảy.
> 1. Bất kỳ bộ nén lịch sử Markovian dung lượng cố định $B$ bits nào dạng $C_t = \Phi(C_{t-1}, o_t)$ (như `/compact` hoặc RNN state cố định) khi $K > B$ đều chịu cận dưới xác suất bỏ sót ràng buộc kích hoạt trễ tăng đơn điệu theo $1 - O(B / T)$.
> 2. Ngược lại, cơ chế lưu trữ tách rời Kho lạnh nguyên văn $O(T)$ trên đĩa kết hợp bộ dự phóng phản thực tế bán kính $H$ trên đồ thị nhân quả thưa đạt xác suất thu hồi đúng ràng buộc chỉ phụ thuộc vào kích thước lân cận cục bộ $O(d^H)$ — **bất biến với tổng độ dài phiên $T \to \infty$** với ngân sách token bơm vào prompt cố định $O(d^H)$.

### 5.2. Lộ trình Thực thi Nghiên cứu 4 Chặng (`8–9` tuần, vừa sức 1 GPU)

1. **Chặng 1 (Tuần 1–2) — Core `causal_memory/` & Kiểm chứng Lý thuyết:** Hoàn thiện kho lạnh `episodes.jsonl`, trình dựng `HeteroData` tất định từ AST/sự kiện, baseline giải tích (Mục 3) và chứng minh Mệnh đề 5.1.
2. **Chặng 2 (Tuần 3–4) — Pretrain Pha 1 (`Graph-JEPA + VICReg`):** Huấn luyện tự giám sát trên các kho quỹ đạo mở có sẵn (*SWE-agent / OpenHands logs, LoCoMo, EdNet*) trên 1 GPU đơn lẻ, tốn `0` chi phí gọi LLM.
3. **Chặng 3 (Tuần 5–6) — Đào `~1,500` Mẫu Phản thực tế & Finetune Pha 2:** Dùng 1 model mở nhỏ chạy local (`Qwen-2.5-7B` / `Llama-3.1-8B`) chạy lại các bước lỗi trong sandbox để lấy nhãn $\Delta y(m)$ và tinh chỉnh đầu đọc giá trị $V_\psi$.
4. **Chặng 4 (Tuần 7–9) — Đóng băng Model `4M` tham số & Đánh giá Đa miền / Đa LLM:** Cắm nguyên xi cục `Graph-JEPA` đã đóng băng lên trước các họ LLM lớn (`Claude`, `Gemini`, `GPT`, `Qwen`) để xuất đủ 5 bảng thực nghiệm chuẩn NeurIPS/ICLR.

### 5.3. Cấu trúc Package Độc Lập (`causal_memory`)

```text
causal_memory/
├── types.py          # StateNode, CausalEdge, MemoryAtom, EpisodicPointer, PrePlayPlan
├── episodic_log.py   # Kho lạnh append-only SQLite/JSONL lưu 100% nguyên văn hội thoại
├── engine_analytic.py# Chế độ giải tích đóng 0-tham-số (Baseline Mục 3, chạy ngay không cần train)
├── jepa_pyg.py       # CounterfactualGraphJEPA (Mục 4: Encoder, Latent Predictor, EMA, VICReg)
├── trainer_jepa.py   # Pipeline 2 Pha: Self-Supervised JEPA Pretrain + Hindsight CF Finetune
├── router.py         # Cắt ngân sách token Top-K + chọn SystemExpert + drill-down turn_id
└── adapters.py       # Giao diện DomainAdapter + CodingAgentAdapter / TutorAdapter
```

### Giao diện `DomainAdapter` tối giản (4 phương thức)

```python
from typing import Protocol, Sequence
from .types import EventDelta, MemoryAtom, PrePlayPlan


class DomainAdapter(Protocol):
    def extract_target_nodes(self, task_input: str, context_meta: dict) -> Sequence[str]:
        """Ánh xạ yêu cầu hiện tại sang danh sách ID các nút mục tiêu trên đồ thị."""
        ...

    def ingest_event_delta(self, raw_event: dict) -> Sequence[EventDelta]:
        """Chuyển sự kiện mới (sửa file, lỗi chạy, lời nhắc của user...) thành cập nhật nút/cạnh/MemoryAtom."""
        ...

    def render_capsule(self, plan: PrePlayPlan, atoms: Sequence[MemoryAtom]) -> str:
        """Đóng gói các mảnh ký ức thắng cuộc và chỉ thị chuyên gia thành khối văn bản gọn (< 400 tokens)."""
        ...

    def evaluate_outcome(self, execution_result: dict) -> float:
        """Quy đổi kết quả thực thi thật từ môi trường về điểm y_t trong đoạn [0.0, 1.0]."""
        ...
```

---

## 6. Kịch Bản Đối Chứng Thực Tế: Phiên Coding Agent 60 Lượt

Xét tình huống thực tế thường gặp khi dùng Coding Agent trên một dự án Web/DB:

- **Lượt 4:** Server phát triển `:8000` đang chạy nền và giữ khóa độc quyền trên thư mục `data/qdrant_local`. Người dùng nhắc: *"Đừng bao giờ chạy test hay benchmark trỏ trực tiếp vào `data/` khi server đang sống, phải dùng thư mục tạm `scratch/`"*.
  - `PPCM` lưu 1 `MemoryAtom` (`45` tokens) gắn vào cạnh:
    `local_data_dir --[CONFLICTS {w = 0.90}]--> QdrantVectorStore`.
- **Lượt 5 → 54:** Agent làm việc liên tục qua 50 lượt trên giao diện React, CSS và đổi tên README.
- **Lượt 55:** Người dùng gõ ngắn gọn: **`"Viết script đo tốc độ nạp file PDF 10 trang"`**.

| Phương pháp | Chuyện gì xảy ra ở Lượt 55? | Kết quả |
| :--- | :--- | :--- |
| **`/compact` (Tóm tắt lịch sử)** | Đã chạy nén ở lượt 35; câu dặn nhỏ ở lượt 4 bị gọt mất hoặc gộp mờ thành *"chú ý cấu hình lưu trữ"*. | Agent khởi tạo `IngestionService` mặc định trỏ vào `data/` $\implies$ **Crash khóa DB (`RuntimeError: Storage folder is already accessed`)**. |
| **Vector RAG (`Mem0` / Naive RAG)** | Nhúng câu `"Viết script đo tốc độ nạp file PDF 10 trang"` — không trùng từ khóa với `"port 8000"` hay `"qdrant_local lock"`. | Truy xuất ra các đoạn nói về `PDF` và `fitz`, bỏ lọt hoàn toàn cảnh báo khóa DB $\implies$ **Crash tương tự**. |
| **`PPCM` (Pre-Play Causal Memory)** | Từ tác vụ `"benchmark nạp PDF"` $\to$ nút mục tiêu `IngestionService` $\xleftarrow{\text{REQUIRES}}$ `QdrantVectorStore` $\xleftarrow{\text{CONFLICTS } (w=0.90)}$ `local_data_dir_lock`. Điểm $I_j = 0.90 \implies \text{Need} \times \text{Gain}$ vọt lên **Top 1**. | Trước khi viết 1 dòng code, Router bật `CONFLICT_GUARD` và đính đúng `45` tokens cảnh báo vào cuối prompt $\implies$ Agent tự tạo thư mục cách ly trong `scratch/`, chạy xanh ngay lần đầu! |

---

## 7. Thiết Kế Thực Nghiệm Chuẩn NeurIPS / ICLR (5 Thí Nghiệm Chốt Chặn Phản Biện)

Để đạt chuẩn bình duyệt của **NeurIPS / ICLR Main Track**, hệ thống thực nghiệm được tổ chức thành **5 nhóm bảng/biểu đồ** giải quyết trực diện từng câu hỏi phản biện khắt khe nhất:

### 7.1. Ma trận 5 Thí nghiệm Cốt lõi

| Thí nghiệm | Thiết kế & Bộ dữ liệu chuẩn công khai | Câu hỏi phản biện được khóa chặt |
| :--- | :--- | :--- |
| **Exp 1: Đọ sức SOTA Quốc tế Đa miền** | Đánh giá trên **3 miền độc lập**:<br>• *Hội thoại & cập nhật trạng thái dài hạn:* **LongMemEval** (ICLR 2025), **LoCoMo**<br>• *Coding & Tool Agent có trạng thái:* **AppWorld**, **SWE-bench Multi-turn**<br>• *Mô hình hóa nhận thức con người:* **EdNet** & **Your-Learning**<br>Đối đầu trực tiếp: `HippoRAG 2` (ICML 2025), `Mem0`, `Zep/Graphiti`, `Letta`, `/compact`, `Sliding Window`. | Chứng minh cùng 1 kiến trúc thắng các SOTA mới nhất 2025–2026 trên sân khách chuẩn quốc tế ở cả tác vụ máy lẫn mô hình hóa người. |
| **Exp 2: Ablation Chiều sâu Dự phóng JEPA ($H = 0, 1, 2$)** | So sánh trên cùng mạng nền:<br>• `H = 0`: Bỏ $P_\phi$ (suy biến thành GNN Reranker tĩnh 1 bước)<br>• `H = 1`: `Graph-JEPA` dự phóng 1 bước<br>• `H = 2`: `Graph-JEPA` cuộn 2 bước + Ablation tắt Pha 1 / tắt `VICReg`. | **Bằng chứng thép cho danh xưng World Model:** Chứng minh không có $P_\phi$ dự phóng chuyển dịch trạng thái thì tỷ lệ bắt lỗi phụ thuộc dây chuyền bậc 2–3 sụt mạnh. |
| **Exp 3: Chuyển giao Xuyên Họ LLM (*Zero-Shot Cross-Backbone Transfer*)** | Đào nhãn $\Delta y$ và train cục `CounterfactualGraphJEPA` (`~4M` tham số) **1 lần duy nhất** bằng model mở nhỏ (`Qwen-2.5-7B`), sau đó đóng băng gắn thẳng trước `Claude`, `Gemini`, `GPT`, `DeepSeek`. | Đập tan nghi ngờ mô hình chỉ học mẹo vá lỗi riêng của một LLM cụ thể; chứng minh nó học được cấu trúc nhân quả khách quan của môi trường. |
| **Exp 4: Độ bền Nhiễu Đồ thị (*Graph Noise Stress Test*)** | Cố tình xóa ngẫu nhiên hoặc gán nhầm `10%`, `20%`, `30%` cạnh `governs` / `requires` lúc chạy thật và vẽ đường cong suy giảm hiệu năng. | Chứng minh hệ thống chịu lỗi tốt, không bị sập dây chuyền khi bộ nối thực thể tự động ngoài thực tế có sai số. |
| **Exp 5: Đường cong Độ dài Phiên ($T = 10 \to 200$) & Hiệu suất Hệ thống** | Đo tỷ lệ vi phạm ràng buộc ẩn, lượng token bơm thêm, tỷ lệ trúng **Prefix KV-Cache** và độ trễ CPU theo chiều dài phiên $T$. | Kiểm chứng thực nghiệm trực tiếp cho **Mệnh đề 5.1**: `/compact` suy thoái mạnh theo $T$ và làm vỡ KV-Cache, trong khi `PPCM` giữ đường hiệu năng phẳng với `< 5ms` CPU. |

### 7.2. Năm Chỉ số Định lượng Báo cáo Chính

1. **Delayed Constraint Violation Rate ($\downarrow$):** Tỷ lệ vi phạm lại các ràng buộc hoặc vết lỗi từng xuất hiện cách đó $> 30$ lượt.
2. **First-Attempt Execution / Step Success Rate ($\uparrow$):** Tỷ lệ giải đúng tác vụ (qua test / đúng mục tiêu) ngay ở lần thực thi đầu tiên.
3. **Counterfactual Recall@K trên Bẫy Đa bước nhảy ($\uparrow$):** Tỷ lệ gắp trúng mảnh ký ức nhân quả cách mục tiêu $\ge 2$ cạnh phụ thuộc (không trùng từ khóa bề mặt).
4. **Injected Memory Tokens ($\downarrow$) & Prefix KV-Cache Hit Ratio ($\uparrow$):** Chi phí token thực tế mỗi lượt và phần trăm tái sử dụng bộ nhớ đệm đầu chuỗi.
5. **End-to-End Pre-Play Latency ($\downarrow$):** Tổng thời gian CPU từ lúc nhận yêu cầu đến lúc xuất xong `PrePlayCapsule` (kể cả bước cập nhật `HeteroData`, mục tiêu `< 5ms`).
