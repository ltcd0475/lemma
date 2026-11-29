# ĐẶC TẢ KỸ THUẬT & TOÁN HỌC CHI TIẾT: `G-LWM v1` (SCALAR-EDGE CAUSAL LEARNER WORLD MODEL)

> **Phiên bản tài liệu:** `1.0` — Đặc tả Nghiên cứu & Triển khai cho phiên bản tối giản nhất (`G-LWM v1`)
> **Liên kết tài liệu tổng quan:** [01_roadmap_v1_and_v2_pro_notes.md](./01_roadmap_v1_and_v2_pro_notes.md)
> **Nguyên tắc thiết kế:** *Tối giản tuyệt đối (1 tham số vô hướng trên mỗi cạnh, 3 biến trạng thái trên mỗi nút), khả vi 100% bằng giải tích đóng, không phụ thuộc thư viện nặng, thời gian suy luận `< 2ms` trên CPU, `0` LLM token cho bước quy hoạch.*

---

## 1. Tổng Quan Hệ Thống & Phạm Vi Của `G-LWM v1`

### 1.1. Bài toán mà `G-LWM v1` giải quyết
Trước khi `ProfessorAgent` bắt đầu giảng một nhịp bài học (`TeachingBeat`) hoặc phản hồi khi học viên lúng túng tại khái niệm mục tiêu $v$, hệ thống cần trả lời **2 câu hỏi định lượng**:
1. **Dự phóng (Forward Prediction):** Với trạng thái hiểu/nhớ hiện tại của học viên trên các khái niệm liên quan quanh $v$, nếu gia sư chọn cách dạy $a$ (trong 6 cách dạy chuẩn), xác suất học viên hiểu và vượt qua câu hỏi kiểm chứng ngay lần đầu ($\hat{p}_{\text{pass}}$) là bao nhiêu, và trạng thái nhận thức của học viên sẽ tiến bộ thế nào?
2. **Học ngược từ thực tế (Backward Update & Parameter Learning):** Sau khi học viên thực sự trả lời (đúng $y_t = 1$ hoặc sai/kẹt $y_t = 0$), hệ thống phải cập nhật lại điểm nhận thức của học viên trên các nút **VÀ** tự động chỉnh lại trọng số quan trọng $w_{ij}$ trên các cạnh đồ thị để dự đoán lần sau chính xác hơn.

### 1.2. Sơ đồ Luồng Hoạt Động Tổng Thể Của `v1`

```mermaid
flowchart TD
    Start["Bắt đầu Nhịp giảng / Checkpoint cho khái niệm mục tiêu v"] --> Subgraph["1. Trích xuất Đồ thị con 2-hop quanh v từ semantic_dag.py\nNút i: (m_i, r_i, u_i) | Cạnh (i, j, type): trọng số vô hướng w_ij"]
    Subgraph --> Loop["2. Planner v1 duyệt 6 hành động ứng viên a in A(G_v)"]
    Loop --> Sim["3. World Model v1 dự phóng cho từng a:\n- Áp hiệu ứng can thiệp tạm thời x_tilde = Intervene(x_t, a)\n- Tính Điểm nền Tiên quyết F_v (Noisy-AND)\n- Tính Nhiễu giao thoa VERSUS I_v (Noisy-OR)\n- Xuất p_pass(a) và độ tăng Mastery kỳ vọng Delta_M(a)"]
    Sim --> Pick["4. Chọn a* = argmax U(a) theo chế độ Deep / Express"]
    Pick --> Teach["5. Tiêm Chỉ thị Sư phạm ngắn gọn của a* vào ProfessorAgent\n(Giảng + vẽ [[BOARD]] + đặt câu hỏi kiểm chứng)"]
    Teach --> Obs["6. Thu nhận kết quả thật từ học viên y_t in {0, 1}\n(Checkpoint / Quiz / Nháp của em / Đơ 35s)"]
    Obs --> Update["7. Cập nhật Kép:\n- Cập nhật trạng thái nút (m, r, u) & phân bổ lỗi ngược cây tiên quyết\n- Cập nhật đạo hàm đóng trọng số cạnh w_ij <- w_ij - eta * dL/dw_ij\n- Ghi bản ghi quỹ đạo InteractionTransitionRecord"]
```

---

## 2. Đặc Tả Dữ Liệu Đầu Vào & Đầu Ra (Data & Variable Specification)

Xét đồ thị con cục bộ $G_v = (V_v, E_v)$ bán kính 2 bước nhảy quanh khái niệm mục tiêu $v$ (thông thường $|V_v| \in [3, 25]$ nút).

### 2.1. Biến Trạng Thái Nút Của Từng Học Viên (`Node State` — 3 con số / nút)
Với mỗi học viên $u$ và mỗi khái niệm $i \in V_v$, trạng thái nhận thức tại thời điểm $t$ là bộ 3 số thực thuộc đoạn $[0, 1]$:

$$x_{u,i}(t) = \big(m_i,\; r_i,\; u_i\big) \in [0, 1]^3$$

| Ký hiệu | Tên trường JSON | Miền giá trị | Ý nghĩa vật lý sư phạm | Quy tắc khởi tạo ban đầu ($t = 0$) |
| :--- | :--- | :---: | :--- | :--- |
| $m_i$ | `mastery` | $[0, 1]$ | **Độ hiểu bản chất:** Xác suất học viên thực sự nắm vững khái niệm $i$ khi trí nhớ còn tươi mới. | • Chưa học: `0.10`<br>• Bấm *"Bỏ qua / Biết rồi"* (`Skip`): `0.60`<br>• Đã có cạnh `HAS_LEARNED`: `0.78`<br>• Đang dính `HAS_MISCONCEPTION`: `0.25` |
| $r_i$ | `retrievability` | $[0, 1]$ | **Độ nhớ tức thời:** Khả năng lục lại khái niệm $i$ ngay lúc này theo đường cong quên FSRS: $r_i(t) = (1 + \frac{\Delta t_{\text{days}}}{9 S_i})^{-1}$. | • Chưa học: `0.10`<br>• Bấm `Skip`: `0.75`<br>• Đã học: tính trực tiếp từ thẻ FSRS hiện có |
| $u_i$ | `uncertainty` | $[0, 1]$ | **Độ bất định nhận thức:** Mức độ "chưa dám chắc" của hệ thống về con số $m_i$. | • Chưa từng kiểm tra trực tiếp: `0.70`<br>• Bấm `Skip` (tự khai, chưa chứng minh): **`0.85`**<br>• Đã giải bài tập/checkpoint thật: giảm dần về `0.10` |

> ** Bổ sung trạng thái Cặp đã phân biệt (`contrasted_pairs` của học viên $u$):**
> Một tập hợp lưu các cặp vô hướng `{concept_A, concept_B}` nối bởi cạnh `VERSUS` mà học viên $u$ **đã từng làm đúng bài tập đối chiếu phân biệt**. Nếu `{v, k}` nằm trong `contrasted_pairs`, nguy cơ nhầm lẫn giữa $v$ và $k$ của học viên này đã được hóa giải.

---

### 2.2. Tham Số Cạnh Học Được (`Scalar Edge Parameter` — ĐÚNG 1 con số / cạnh)
Mỗi cạnh $(i, j, \tau) \in E_v$ thuộc Đồ thị Tri thức chung của tài liệu (chia sẻ qua các học viên trên cùng tài liệu để tích lũy tri thức đám đông, lưu bền vững trong `semantic_dag.py`) chỉ gắn **đúng 1 tham số trọng số thực duy nhất**:

$$w_{ij} \in [0.05,\; 0.98]$$

Ý nghĩa và giá trị khởi tạo $w_{ij}^{(0)}$ được xác định tự động dựa trên nhãn quan hệ $\tau$ đã có sẵn trong `Neo4jManager`:

| Nhóm cơ học | Các loại cạnh $\tau$ trong `semantic_dag.py` | Vai trò toán học của $w_{ij}$ | Giá trị khởi tạo $w_{ij}^{(0)}$ |
| :--- | :--- | :--- | :---: |
| **Nhóm Tiên quyết (Bottleneck)** | `PREREQUISITE_OF`, `PART_OF` | **Cường độ cổ chai nhân quả:** $w_{ij}$ càng gần `1`, học viên hổng nút $i$ càng chắc chắn sẽ gãy khi học nút $j$. | `PREREQUISITE_OF`: **`0.75`**<br>`PART_OF`: **`0.55`** |
| **Nhóm Giao thoa (Interference)** | `VERSUS` | **Cường độ dễ nhầm lẫn:** $w_{ij}$ càng gần `1`, học viên đã biết $i$ nhưng chưa phân biệt với $j$ càng dễ áp nhầm tính chất của $i$ sang $j$. | `VERSUS`: **`0.65`** |
| **Nhóm Liên đới (Contextual)** | `DESCRIBES`, `EXEMPLIFIES`, `APPLIED_IN`, `RELATES_TO` | **Hệ số hỗ trợ ngữ cảnh nhẹ:** Cung cấp điểm tựa liên tưởng phụ, không làm sập bài học nếu thiếu. | **`0.20`** |

*(Ghi chú mở rộng nhẹ: Nếu có sẵn điểm Cosine Similarity $s_{\text{cos}}(i, j) \in [0, 1]$ lúc chạy `AnchorEntityResolver`, có thể khởi tạo cạnh `VERSUS` bằng $\text{clip}(0.3 + 0.5 \cdot s_{\text{cos}}(i, j), 0.40, 0.85)$ vì hai khái niệm có ngữ nghĩa càng gần nhau thì càng dễ nhầm).*

---

### 2.3. Không Gian 6 Hành Động Sư Phạm Chuẩn Hóa ($\mathcal{A}$)

| Mã hành động (`action_type`) | Tham số đích (`target`) | Điều kiện xuất hiện trong tập ứng viên $\mathcal{A}(G_v)$ | Chi phí thời gian chuẩn $\text{Cost}(a)$ | Chỉ thị thực thi xuống Runtime / `ProfessorAgent` |
| :--- | :--- | :--- | :---: | :--- |
| `DIRECT_TEACH` | `v` | Luôn khả dụng (Baseline đối chứng) | `1.00` | Giảng trực tiếp nội dung và biến đổi của nhịp hiện tại lên bảng nháp chính. |
| `PRE_BRIDGE_PREREQ` | Nút cha `p` yếu nhất | Tồn tại nút cha $p \in \mathcal{P}(v)$ có độ sẵn sàng $e_p < 0.72$ | `1.35` | Mở đầu tờ nháp bằng 1 hộp ghi chú/công thức ngắn (2 dòng) nhắc lại bản chất của `p` trước khi dẫn vào `v`. *(Nếu $e_p < 0.30$ và $w_{pv} > 0.75$: tự động đẩy nhanh `Side Frame` ôn `p`)*. |
| `CONTRAST_VERSUS` | Cặp `(v, k)` | Tồn tại cạnh `(v)-[:VERSUS]-(k)` chưa có trong `contrasted_pairs` với $w_{kv} \cdot m_k r_k > 0.30$ | `1.25` | Kẻ nhanh bảng/ghi chú đối chiếu trực diện điểm khác biệt cốt lõi giữa `v` và `k` trên bảng nháp, kèm câu checkpoint xoáy vào điểm phân biệt đó. |
| `SPAWN_SIMULATION` | `v` | `beat.needs_simulation == True` hoặc `archetype` thuộc nhóm công thức/biến đổi/thuật toán | `1.45` | Kích hoạt thẻ `pin_simulation` cho học viên quan sát/kéo tham số trực quan trước khi chốt công thức tổng quát. |
| `WORKED_EXAMPLE` | `v` | `archetype` là `derivation_proof` hoặc `definition_formula` nặng ký hiệu | `1.30` | Đưa 1 ví dụ số cụ thể kích thước tối giản (như ma trận $2 \times 2$, dãy 3 số) tính từng bước trước khi phát biểu dạng tổng quát. |
| `DIAGNOSTIC_PROBE` | Nút cha `p` mơ hồ | Tồn tại nút cha $p \in \mathcal{P}(v)$ có `uncertainty` $u_p \ge 0.65$ và $w_{pv} \ge 0.50$ | `0.60` | Đặt ngay 1 câu `fill_blank` chẩn đoán nhanh 15 giây kiểm tra thật `p` để xóa độ bất định $u_p$ trước khi giảng sâu. |

---

### 2.4. Đầu Ra Của World Model (`WorldModelPrediction`)
Với một cặp `(Đồ thị con G_v, Hành động ứng viên a)`, World Model trả về cấu trúc số:
- `p_pass` ($\hat{p}_{\text{pass}} \in [0, 1]$): Xác suất học viên vượt qua câu hỏi kiểm chứng của nhịp này ngay lần đầu.
- `p_fail` ($1 - \hat{p}_{\text{pass}} \in [0, 1]$): Xác suất học viên vấp lỗi hoặc đơ quá 35 giây.
- `prereq_readiness` ($F_v \in [0, 1]$): Điểm vững chắc của toàn bộ bệ đỡ tiên quyết.
- `versus_interference` ($I_v \in [0, 1]$): Mức độ nhiễu nhầm lẫn với khái niệm anh em.
- `expected_next_states` ($\hat{x}_{t+1}$): Trạng thái `(m, r, u)` kỳ vọng của các nút sau khi thực hiện hành động $a$.
- `expected_mastery_gain` ($\widehat{\Delta M}(a)$): Tổng mức tăng độ hiểu có trọng số nhớ trên đồ thị con.

---

## 3. Đặc Tả Toán Học Lõi Của `G-LWM v1`

Toàn bộ cơ học của `v1` gồm **3 bước giải tích đóng** cực kỳ trong sáng.

### 3.1. Bước 1 — Mô Phỏng Tác Động Can Thiệp Của Hành Động ($\tilde{x}, \tilde{\delta} = \text{Intervene}(x_t, a)$)

Mỗi nhịp bài học có một ngưỡng độ khó nội tại $\delta_{\text{base}}$ suy ra từ `BeatArchetype`:
- `intuition`: $\delta_{\text{base}} = 0.60$
- `worked_example`, `comparison`, `synthesis`: $\delta_{\text{base}} = 0.85$
- `definition_formula`, `algorithm_trace`: $\delta_{\text{base}} = 1.05$
- `derivation_proof`: $\delta_{\text{base}} = 1.30$

Khi thử nghiệm hành động $a$, trạng thái trung gian $\tilde{x}$ (ngay trước khoảnh khắc học viên tiếp thu khái niệm $v$) biến đổi như sau:
1. **`DIRECT_TEACH(v)`:** Giữ nguyên $\tilde{x} = x_t$, $\tilde{\delta} = \delta_{\text{base}}$, hệ số nhiễu cạnh `VERSUS` giữ nguyên $\tilde{w}_{kv}^{\text{vs}} = w_{kv}$.
2. **`PRE_BRIDGE_PREREQ(p)`:** Nhắc lại nút cha $p$ giúp khôi phục tức thời trí nhớ làm việc và bồi đắp độ hiểu của $p$:
   $$\tilde{r}_p = \max(r_p,\; 0.92), \qquad \tilde{m}_p = m_p + 0.35(1 - m_p), \qquad \tilde{u}_p = 0.65 u_p$$
3. **`CONTRAST_VERSUS(v, k)`:** Đặt bảng phân biệt trực diện làm triệt tiêu $75\%$ nhiễu giao thoa trên cạnh `(v, k)`:
   $$\tilde{w}_{kv}^{\text{vs}} = 0.25 \, w_{kv}$$
4. **`SPAWN_SIMULATION(v)`:** Trực quan hóa động lực học làm giảm rào cản trừu tượng của nhịp học:
   $$\tilde{\delta} = \delta_{\text{base}} - 0.45$$
5. **`WORKED_EXAMPLE(v)`:** Ví dụ số nhỏ cụ thể hóa phép biến đổi:
   $$\tilde{\delta} = \delta_{\text{base}} - 0.35$$
6. **`DIAGNOSTIC_PROBE(p)`:** Xóa sương mù bất định trên nút $p$ ($\tilde{u}_p = 0.15$) và phát hiện sớm nếu $p$ rỗng thực sự.

---

### 3.2. Bước 2 — Dự Báo Xác Suất Thành Công (`Noisy-AND Prerequisite` + `Noisy-OR Interference`)

#### (a) Độ sẵn sàng thực chất của từng nút tiên quyết $p$ (có chiết khấu tự tin ảo):
$$e_p = \tilde{m}_p \cdot \tilde{r}_p \cdot (1 - 0.35 \, \tilde{u}_p) \in [0, 1]$$
> *Giải thích:* Nếu học viên bấm `Skip` ở đầu bài ($m_p = 0.60, r_p = 0.75, u_p = 0.85$), tích thô là $0.45$ nhưng bị chiết khấu độ bất định còn $e_p = 0.45 \times (1 - 0.2975) \approx 0.316$. Hệ thống không bị lừa bởi lời tự khai chưa kiểm chứng!

#### (b) Điểm nền tảng Tiên quyết $F_v$ (*Differentiable Noisy-AND* trên tập cha $\mathcal{P}(v)$):
Gọi $\mathcal{P}(v)$ là tập các nút $p$ có cạnh `PREREQUISITE_OF` hoặc `PART_OF` đi vào $v$ (kể cả tiên quyết bắc cầu 2-hop với trọng số tích suy giảm $w_{q \to v}^{(2)} = 0.6 \, w_{qp} w_{pv}$ nếu $q \notin \mathcal{P}_1(v)$):

$$F_v(\tilde{x}, w) = \prod_{p \in \mathcal{P}(v)} \Big(1 - w_{pv}(1 - e_p)\Big) \in (0, 1]$$
*(Quy ước tích rỗng bằng $1.0$ nếu $v$ là khái niệm nhập môn không có nút cha).*

> **Kiểm chứng tính chất toán học của $F_v$:**
> - Nếu cạnh không quan trọng ($w_{pv} \to 0$): nhân tử bằng $1$, không gây phạt.
> - Nếu học viên vững hoàn toàn nút cha ($e_p = 1$): nhân tử bằng $1$.
> - Chỉ cần **1 nút cha bắt buộc** ($w_{pv} = 0.90$) bị hổng nặng ($e_p = 0.10$): nhân tử sụt xuống $1 - 0.90 \times 0.90 = 0.19$, kéo toàn bộ $F_v$ sập xuống như một nút cổ chai thực sự!

#### (c) Điểm nhiễu Giao thoa Anh em $I_v$ (*Differentiable Noisy-OR* trên các cạnh `VERSUS`):
Gọi $\mathcal{V}(v)$ là tập các nút anh em $k$ nối với $v$ qua cạnh `VERSUS` mà cặp `{v, k}` **chưa nằm trong `contrasted_pairs`** của học viên:

$$I_v(\tilde{x}, w) = 1 - \prod_{k \in \mathcal{V}(v)} \Big(1 - \tilde{w}_{kv}^{\text{vs}} \cdot \underbrace{\tilde{m}_k \tilde{r}_k (1 - \tilde{m}_v)}_{\alpha_{kv}}\Big) \in [0, 1)$$

> **Kiểm chứng tính chất vật lý của $I_v$:**
> Đại lượng $\alpha_{kv} = \tilde{m}_k \tilde{r}_k (1 - \tilde{m}_v)$ phản ánh đúng hiện tượng tâm lý *Chuyển di âm (Negative Transfer)*: Học viên càng nhớ in sâu khái niệm anh em cũ $k$ ($\tilde{m}_k \tilde{r}_k$ lớn) trong lúc chưa nắm khái niệm mới $v$ ($1 - \tilde{m}_v$ lớn), não càng dễ tự động lôi quy tắc của $k$ lắp nhầm sang $v$! Khi đã nắm vững $v$ ($\tilde{m}_v \to 1$) hoặc đã đối chiếu phân biệt xong, nhiễu này tự khắc triệt tiêu về $0$.

#### (d) Xác suất Vượt qua ($\hat{p}_{\text{pass}}$) & Trạng thái Kế tiếp Kỳ vọng ($\hat{x}_{t+1}$):
Với các hệ số chuẩn hóa cố định ($\gamma_0 = -0.30$, $\gamma_F = 3.20$, $\gamma_I = 2.40$, $\gamma_M = 1.10$):

$$z_{\text{logit}} = \gamma_0 + \gamma_F \, F_v(\tilde{x}, w) + \gamma_M \, \tilde{m}_v \tilde{r}_v - \gamma_I \, I_v(\tilde{x}, w) - \tilde{\delta}$$

$$\hat{p}_{\text{pass}}(a) = \sigma(z_{\text{logit}}) = \frac{1}{1 + e^{-z_{\text{logit}}}}$$

Kỳ vọng độ hiểu mới của nút mục tiêu $v$ sau nhịp học:
$$\hat{m}_v^{(t+1)}(a) = \tilde{m}_v + \hat{p}_{\text{pass}}(a) \cdot \eta_{\text{learn}} \cdot (1 - \tilde{m}_v), \qquad (\text{với } \eta_{\text{learn}} = 0.65)$$

Tổng mức tăng trưởng nhận thức hiệu dụng trên đồ thị con $G_v$:
$$\widehat{\Delta M}(a) = \sum_{i \in V_v} \big(\hat{m}_i^{(t+1)}(a)\hat{r}_i^{(t+1)}(a) - m_i r_i\big)$$

---

### 3.3. Bước 3 — Hàm Chọn Hành Động Của `Planner v1`

Với mỗi hành động $a \in \mathcal{A}(G_v)$, `Planner` chấm điểm hữu dụng sư phạm $U(a)$:

$$U(a) = 1.20 \cdot \widehat{\Delta M}(a) + 0.85 \cdot \hat{p}_{\text{pass}}(a) + 0.30 \cdot \Delta \text{Certainty}(a) - c_{\text{time}} \cdot \text{Cost}(a)$$

- Ở chế độ **`Chuyên sâu (deep)`:** $c_{\text{time}} = 0.18$ (sẵn sàng bỏ thêm 30–45 giây lót nền `PRE_BRIDGE` hoặc đối chiếu `CONTRAST_VERSUS` miễn là tăng mạnh $\hat{p}_{\text{pass}}$ và $\widehat{\Delta M}$).
- Ở chế độ **`Cấp tốc (express)`:** $c_{\text{time}} = 0.45$ (chỉ rẽ nhánh phụ trợ khi `DIRECT_TEACH` có nguy cơ gãy thực sự nặng, còn lại ưu tiên đường ngắn nhất).

Hành động được chọn:
$$a^* = \arg\max_{a \in \mathcal{A}(G_v)} U(a)$$

---

### 3.4. Bước 4 — Cập Nhật Ngược Sau Khi Có Kết Quả Thật $y_t \in \{0, 1\}$ (Học Cả Nút Lẫn Cạnh!)

Sau khi thực thi $a^*$ và học viên phản hồi tại câu hỏi kiểm chứng:
- Quy đổi quan sát thật thành $y_t \in [0, 1]$:
  - Trả lời đúng ngay lần đầu không cần gợi ý (và dưới 35 giây): $y_t = 1.0$.
  - Đúng ở lần thử thứ 2 sau gợi ý nhỏ (hoặc đúng nhưng ngập ngừng lâu): $y_t = 0.5$.
  - Sai liên tiếp $\ge 2$ lần, dính ngộ nhận hoặc phải mở nhánh giải cứu: $y_t = 0.0$.

#### A. Cập nhật Trạng thái Nút của Học viên ($x_t \to x_{t+1}$)
1. **Tại nút mục tiêu $v$:**
   - Giảm độ bất định: $u_v \leftarrow \max(0.08,\; 0.55 \, u_v)$.
   - Cập nhật độ hiểu:
     - Nếu $y_t \ge 0.5$: $m_v \leftarrow m_v + (0.45 \, y_t)(1 - m_v)$, đồng bộ thẻ FSRS (`rating = 3` hoặc `4`) nâng $r_v \leftarrow 1.0$. Nếu $a^* = \text{CONTRAST\_VERSUS}(v, k)$ và $y_t = 1.0$, thêm `{v, k}` vào `contrasted_pairs`.
     - Nếu $y_t = 0.0$: $m_v \leftarrow \max(0.08,\; 0.70 \, m_v)$, đồng bộ FSRS (`rating = 1`).
2. **Truyền ngược Phân bổ Trách nhiệm về các Nút Cha $p \in \mathcal{P}(v)$:**
   - **Khi thất bại ($y_t = 0.0$):** Tính tỷ trọng nghi ngờ lên từng nút cha $p$:
     $$\beta_p = \frac{w_{pv}(1 - e_p)(0.5 + u_p)}{\sum_{q \in \mathcal{P}(v)} w_{qv}(1 - e_q)(0.5 + u_q) + \epsilon}$$
     Nút cha nào có $w_{pv}$ cao, độ sẵn sàng thấp hoặc trước đó bấm `Skip` ($u_p$ cao) sẽ bị điều chỉnh hạ $m_p \leftarrow \max(0.10,\; m_p - 0.20 \, \beta_p)$ để phơi bày đúng lỗ hổng gốc ở nhịp kế tiếp!
   - **Khi thành công ($y_t = 1.0$):** Củng cố ngầm về nút cha đã học theo đúng trọng số cạnh $w_{pv}$:
     $$m_p \leftarrow \min(0.98,\; m_p + 0.08 \, w_{pv}(1 - m_p)), \qquad \Delta S_p = 0.40 \cdot w_{pv} \cdot \Delta S_v$$
     *(Thay thế hoàn toàn hằng số mù `0.35` cũ bằng trọng số nhân quả $w_{pv}$ thực tế của từng cạnh!).*

#### B. Học Trực Tuyến Tham Số Cạnh $w_{ij}$ Bằng Đạo Hàm Giải Tích Đóng (`Online Edge Weight Learning`)
Hàm mất mát dự báo nhị phân (Binary Cross-Entropy Loss) giữa xác suất World Model dự đoán trước đó $\hat{p} = \hat{p}_{\text{pass}}(a^*)$ và kết quả thật $y_t$:

$$\mathcal{L}(y_t, \hat{p}) = -\Big[ y_t \ln \hat{p} + (1 - y_t)\ln(1 - \hat{p}) \Big]$$

Áp dụng quy tắc đạo hàm hàm hợp (Chain Rule), đạo hàm chính xác theo từng tham số cạnh chỉ tốn vài phép nhân cơ bản:

1. **Đạo hàm đối với trọng số cạnh Tiên quyết $w_{pv}$ ($p \in \mathcal{P}(v)$):**
   $$\frac{\partial \mathcal{L}}{\partial w_{pv}} = (\hat{p} - y_t) \cdot \gamma_F \cdot F_v \cdot \frac{-(1 - e_p)}{1 - w_{pv}(1 - e_p)}$$

2. **Đạo hàm đối với trọng số cạnh Giao thoa `VERSUS` $w_{kv}$ ($k \in \mathcal{V}(v)$):**
   *(Đặt $\alpha_{kv} = \tilde{m}_k \tilde{r}_k (1 - \tilde{m}_v)$ và $\rho_{\text{act}} = 0.25$ nếu $a^* = \text{CONTRAST\_VERSUS}(v,k)$, ngược lại $\rho_{\text{act}} = 1.0$):*
   $$\frac{\partial \mathcal{L}}{\partial w_{kv}} = (\hat{p} - y_t) \cdot (-\gamma_I) \cdot (1 - I_v) \cdot \frac{\rho_{\text{act}} \, \alpha_{kv}}{1 - \rho_{\text{act}} w_{kv} \alpha_{kv}}$$

3. **Công thức cập nhật Gradient có chiếu miền hợp lệ (Projected SGD với tốc độ học $\eta_w = 0.05$):**
   $$w_{ij} \leftarrow \text{clip}\!\left(w_{ij} - \eta_w \frac{\partial \mathcal{L}}{\partial w_{ij}},\; 0.05,\; 0.98\right)$$

> [!TIP]
> **Ba tính chất tự động tuyệt đẹp của phương trình đạo hàm trên:**
> 1. **Tự phát hiện nút cổ chai bị đánh giá thấp:** Nếu học viên hổng $p$ ($e_p = 0.2$), mô hình chủ quan đoán đậu ($\hat{p} = 0.80$) nhưng thực tế trượt ($y_t = 0$) $\implies (\hat{p} - y_t) > 0 \implies \frac{\partial \mathcal{L}}{\partial w_{pv}} < 0 \implies$ phép trừ đạo hàm **tự động TĂNG $w_{pv}$ lên**!
> 2. **Tự miễn trừ nút cha vô tội:** Nếu học viên đã nắm chắc $100\%$ nút cha $p$ ($e_p = 1.0$) mà vẫn trượt nút con $v$, tử số $(1 - e_p) = 0 \implies \frac{\partial \mathcal{L}}{\partial w_{pv}} = 0$! Mô hình **tự động giữ nguyên $w_{pv}$**, tuyệt đối không đổ oan cho nút cha mà học viên đã giỏi!
> 3. **Tự hạ nhiệt cạnh báo động giả:** Nếu mô hình lo xa đoán trượt ($\hat{p} = 0.30$) nhưng học viên vẫn làm đúng dễ dàng ($y_t = 1$) $\implies (\hat{p} - y_t) < 0 \implies$ đạo hàm dương kéo $w_{ij}$ giảm nhẹ về đúng thực tế.

---

## 4. Ví Dụ Chạy Tay Bằng Số Trọn Vẹn (`Worked Numerical Walkthrough`)

**Bối cảnh:** Học viên `guest_01` bấm học nhịp đầu tiên (`definition_formula`, $\delta_{\text{base}} = 1.05$) của mục **`SVD`**.
Đồ thị con quanh `SVD` có 2 cạnh:
- `(Orthogonal Matrix) -[:PREREQUISITE_OF {w = 0.85}]-> (SVD)`
- `(Eigendecomposition) -[:VERSUS {w = 0.75}]-> (SVD)` (chưa có trong `contrasted_pairs`)

**Trạng thái hiện tại của học viên ($x_t$):**
- `SVD`: mới bắt đầu học $\implies (m = 0.10,\; r = 0.10,\; u = 0.70)$.
- `Orthogonal Matrix` ($p$): học từ lâu chưa ôn $\implies (m = 0.75,\; r = 0.40,\; u = 0.20) \implies e_p = 0.75 \times 0.40 \times (1 - 0.07) = \mathbf{0.279}$.
- `Eigendecomposition` ($k$): vừa học xong ở mục 1 nên rất nhớ $\implies (m = 0.88,\; r = 0.95,\; u = 0.15)$.

### Thử Phương án 1: `a_1 = DIRECT_TEACH("SVD")` (Giảng thẳng như cũ)
- Điểm nền tiên quyết: $F_v = 1 - 0.85 \times (1 - 0.279) = \mathbf{0.387}$ *(thấp do quên `Orthogonal Matrix`)*.
- Nhiễu giao thoa `VERSUS`: $\alpha_{kv} = 0.88 \times 0.95 \times (1 - 0.10) = 0.752 \implies I_v = 0.75 \times 0.752 = \mathbf{0.564}$ *(rất dễ lộn sang ma trận vuông!)*.
- $z_{\text{logit}} = -0.30 + 3.20(0.387) + 1.10(0.01) - 2.40(0.564) - 1.05 = \mathbf{-1.454}$.
- **Dự báo của World Model:** $\hat{p}_{\text{pass}}(a_1) = \sigma(-1.454) = \mathbf{18.9\%}$! *(Nếu cứ giảng thẳng, hơn 80% khả năng học sinh sẽ sập hầm!)*
- Điểm hữu dụng (chế độ `Chuyên sâu`, $c_{\text{time}} = 0.18$): $\widehat{\Delta M}(a_1) \approx 0.11 \implies U(a_1) \approx 1.20(0.11) + 0.85(0.189) - 0.18(1.00) = \mathbf{0.113}$.

### Thử Phương án 2: `a_2 = PRE_BRIDGE_PREREQ("Orthogonal Matrix")`
- Khôi phục tạm thời `Orthogonal Matrix`: $\tilde{r}_p = 0.92$, $\tilde{m}_p = 0.75 + 0.35(0.25) = 0.838$, $\tilde{u}_p = 0.13 \implies \tilde{e}_p = \mathbf{0.736}$!
- Điểm nền tiên quyết bật vọt lên: $F_v = 1 - 0.85(1 - 0.736) = \mathbf{0.776}$!
- $z_{\text{logit}} = -0.30 + 3.20(0.776) + 0.011 - 2.40(0.564) - 1.05 = \mathbf{-0.210} \implies \hat{p}_{\text{pass}}(a_2) = \mathbf{44.8\%}$.
- Tổng mức tăng độ hiểu & nhớ $\widehat{\Delta M}(a_2)$ cộng cả phần khôi phục `Orthogonal Matrix` ($+0.47$) và `SVD` ($+0.26$) $= 0.73$!
- Điểm hữu dụng: $U(a_2) = 1.20(0.73) + 0.85(0.448) + 0.30(0.07) - 0.18(1.35) = \mathbf{1.035}$ *(vượt xa `0.113` của giảng thẳng!)*.

### Thử tiếp Nhịp kế tiếp (sau khi đã lót xong `Orthogonal Matrix`): `a_3 = CONTRAST_VERSUS("SVD", "Eigendecomposition")`
- Lúc này $F_v = 0.776$, đồng thời nhiễu `VERSUS` giảm $75\%$ xuống $I_v = 0.25 \times 0.564 = \mathbf{0.141}$!
- $z_{\text{logit}} = -0.30 + 3.20(0.776) + 0.011 - 2.40(0.141) - 1.05 = \mathbf{+0.806} \implies \hat{p}_{\text{pass}}(a_3) = \mathbf{69.1\%}$ (nếu kết hợp thêm ví dụ nhỏ thì lên **78%**!).

👉 **Kết luận trực quan từ con số:** Không cần một dòng luật cứng `if/else` nào, chỉ từ 3 con số nút và 1 tham số cạnh, `Planner v1` tự động nhìn thấy phải **lót lại `Orthogonal Matrix` trước ở Nhịp 1, rồi chặn bẫy `VERSUS` với `Eigendecomposition` ở Nhịp 2**!

---

## 5. Thiết Kế Kiến Trúc Module & Đấu Nối Vào Mã Nguồn `your-learning`

### 5.1. Tổ chức thư mục `core/world_model/` (Gọn sạch, độc lập framework)

```text
core/
└── world_model/
    ├── __init__.py          # Export ILearnerWorldModel, ScalarWorldModelV1, PedagogicalPlannerV1
    ├── schemas.py           # Pydantic models: ConceptBelief, WeightedEdge, PedagogicalAction,
    │                        # WorldModelPrediction, WorldModelDecision, InteractionTransitionRecord
    ├── scalar_dynamics.py   # ScalarWorldModelV1: Intervene(), predict(), update_from_observation()
    │                        # (chứa trọn vẹn phương trình Noisy-AND, Noisy-OR & Closed-form SGD)
    ├── planner.py           # PedagogicalPlannerV1: generate_candidates(), select_action(),
    │                        # format_professor_directive() (song ngữ VI | EN)
    └── benchmark.py         # SyntheticLearnerGym & hàm đo Log-Loss, Brier Score, ROC-AUC, Steps-to-Mastery
```

### 5.2. Mở rộng Lưu trữ Kép trong [database/semantic_dag.py](../../database/semantic_dag.py)
- **Trên cạnh đồ thị (`_memory_edges` & cạnh Neo4j):** Thêm thuộc tính số `weight: float` (mặc định khởi tạo theo bảng 2.2 khi lưu cạnh mới trong `save_knowledge_graph`, giữ nguyên `weight` đã học được nếu cạnh đã tồn tại!).
- **Kho trạng thái nhận thức học viên (`_memory_beliefs`):** Dict ánh xạ `(user_id, concept_id) -> {"mastery": float, "uncertainty": float}` (còn `retrievability` tính động thời gian thực từ `_memory_fsrs` để không bao giờ bị lệch đồng hồ!), kèm tập `contrasted_pairs` theo `user_id`.
- **Kho lịch sử quỹ đạo (`_memory_trajectories`):** Lưu danh sách các `InteractionTransitionRecord` gần nhất vào `data/graph_local.json` và Neo4j để phục vụ huấn luyện ngoại tuyến, kiểm tra sai số dự báo, và nâng cấp lên `v2 Pro` sau này.

### 5.3. Bốn điểm móc (Hooks) vào Runtime hiện tại
1. **Trước khi giảng bài ([runtime/agent_runtime.py](../../runtime/agent_runtime.py) — `execute_learning` & `resume_learning`):**
   - Gọi `planner.plan_for_beat(...)` (`< 2ms`).
   - Ghi quyết định `WorldModelDecision` (gồm cả bảng xếp hạng `p_pass` của cả 6 phương án) vào `RuntimeTracer` để quan sát trực quan.
   - Đính kèm khối chỉ thị `[WORLD MODEL STRATEGY]` (~60 tokens, theo đúng ngôn ngữ `vi` hoặc `en`) vào `task.metadata["world_model_directive"]` truyền sang [agents/professor_agent.py](../../agents/professor_agent.py).
2. **Sau khi học viên trả lời Checkpoint / Quiz / FSRS ([runtime/agent_runtime.py](../../runtime/agent_runtime.py) & [application/facade.py](../../application/facade.py)):**
   - Gọi `world_model.update_from_observation(...)` để cập nhật `(m, u)` của nút đích + các nút cha, đồng thời chạy 1 bước cập nhật đạo hàm `w_ij` trên các cạnh liên quan và lưu `InteractionTransitionRecord`.
3. **Trong bộ công cụ ReAct ([runtime/react_tools.py](../../runtime/react_tools.py)):**
   - Nâng cấp `diagnose_gap` dùng trực tiếp điểm $e_p$ và trọng số cạnh $w_{pv}$ của World Model thay cho sắp xếp tĩnh, đồng thời mở thêm công cụ `simulate_pedagogy` khi hỏi đáp tự do.
4. **Trên giao diện Bản Đồ Tri Thức ([frontend/src/components/canvas/MainCanvas.tsx](../../frontend/src/components/canvas/MainCanvas.tsx)):**
   - Hiển thị thêm trọng số ảnh hưởng `w` trên cạnh và bộ chỉ số `Mastery% · R% · Độ chắc chắn` gọn tinh tế trong Node Inspector để người học và người nghiên cứu quan sát trực tiếp mô hình đang vận hành sống động theo từng lượt học.

---

## 6. Tiêu Chí Đánh Giá Khoa Học Của `G-LWM v1` (Verification & R&D Metrics)

Khi cài đặt xong `v1`, mô hình phải vượt qua **4 bài kiểm định định lượng tự động**:
1. **Kiểm định Toán học & Đạo hàm (Gradient Check):** Sai số giữa đạo hàm giải tích đóng ở Mục 3.4.B và đạo hàm sai phân hữu hạn $\frac{\mathcal{L}(w + \epsilon) - \mathcal{L}(w - \epsilon)}{2\epsilon}$ phải nhỏ hơn $10^{-6}$ trên mọi loại cạnh.
2. **Kiểm định Hội tụ Trọng số Cạnh (`Edge Identification Test`):** Khởi tạo đồ thị có 1 cạnh tiên quyết thật (`w_true = 0.90`) và 1 cạnh nhiễu không liên quan (`w_true = 0.10`), nhưng cho mô hình bắt đầu mù ở `w_init = 0.50` cho cả hai. Sau `40` lượt học giả lập, trọng số mô hình học được phải tự động tách cực đúng hướng (`w_real > 0.75` và `w_noise < 0.30`).
3. **Kiểm định Độ chính xác Dự báo (`Brier Score` & `ROC-AUC`):** Đánh giá khả năng dự đoán `y_t` bước kế tiếp so với baseline chỉ dùng `FSRS` đơn lẻ (đặc biệt trên nhóm học sinh bấm `Skip` ảo và nhóm nhầm lẫn cạnh `VERSUS`).
4. **Kiểm định Hiệu quả Sư phạm (`Steps-to-Mastery` & `Stall Rate`):** Đo số nhịp trung bình để đưa toàn bộ khái niệm trong chương vượt ngưỡng `mastery >= 0.85` và tỷ lệ sập hầm (`y_t = 0`), chứng minh `Planner v1` giảm mạnh số lần học sinh bị kẹt so với chiến lược giảng thẳng thụ động.
