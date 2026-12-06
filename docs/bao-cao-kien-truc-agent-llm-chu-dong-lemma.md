# Báo Cáo Nghiên Cứu Kỹ Thuật: Kiến Trúc Agent LLM Chủ Động Và Giao Diện Tương Tác Hai Chiều Cho Hệ Thống Gia Sư AI Lemma (2024–2026)

> [!IMPORTANT]
> **Trạng thái triển khai (đối chiếu mã nguồn).** Báo cáo này gồm phần khảo sát nghiên cứu và bản thiết kế viết *trước* khi triển khai. Các trụ cột kiến trúc đã được hiện thực trong Lemma, nhưng nhiều chi tiết cụ thể ở phần "Kế Hoạch Kiến Trúc Thực Thi" khác với code. Khi hai bên mâu thuẫn, mã nguồn là chuẩn. Phần thân báo cáo bên dưới được giữ nguyên.

| Hạng mục trong báo cáo | Trạng thái | Hiện thực trong code |
| :--- | :--- | :--- |
| Cổng kích hoạt 0-token trước LLM | **Đã triển khai, khác chi tiết** | `evaluate_proactive_gate` (`runtime/telemetry_observer.py`) dùng luật tất định, không dùng sigmoid/tanh. `FLOW_PROTECTED`: gõ `> 15` cpm, đang vẽ, đang soạn chat hoặc đang trong bài. `COLD_START_STALL`: `12s` (không phải `60s`), xét trước chế độ bế tắc nên không bị che. `WHEEL_SPINNING`: `>= 5` lần đổi tab/60s không tăng bản nháp, `>= 2` lần nộp còn tiêu chí chưa đạt, hoặc `>= 2` lần đổi đáp án quiz |
| Bộ phân loại RoBERTa, luồng Inner Thoughts $M(T)$, BKT $P(L_k)$ | **Không triển khai** | Mô hình người học dùng FSRS-4.5 gắn đồ thị tiên quyết (`core/fsrs_scheduler.py`) |
| Hàng đợi thông điệp hoãn $\mathcal{Q}(t)$ phía server | **Không triển khai** | Client kiểm tra lại trước khi gửi `PING_IDLE`; server đánh giá đồng bộ và giữ trạng thái vòng tiếp nối `_SESSION_CONTINUATION_STATE` |
| Gateway Node.js/Go | **Không có** | Backend 100% Python FastAPI (`api/routes/ws.py`) |
| `WorkspaceTelemetrySnapshot` camelCase phẳng, `activeTab: 'Reader' \| 'Chalkboard' \| ...` | **Khác** | snake_case lồng nhau (`reader`, `board`, `graph`, `quiz`, `simulation`, `lesson`, `project_studio`); `active_tab` thuộc `scratchpad \| simulation \| graph \| quiz \| project`, Reader là `reader.is_open` |
| `UI_ACTION_REQUEST`, lệnh `NAVIGATE_TAB`, `HIGHLIGHT_KG_NODE`, `PIN_CHALKBOARD_BLOCK`, ... | **Khác** | Sự kiện `UI_ACTION` với `action_id`, `op` (67 op viết thường như `switch_omni_tab`, `select_graph_node`, `pin_project_building_block`), `params`, `autonomy_tier` (`auto_undo` / `confirm_required`), `hop_index`, `max_hops`, `await_continuation` |
| `UI_ACTION_RESULT` với `status: "SUCCESS"`, `settledStateDelta` | **Khác** | `status`: `applied \| undone \| confirmed \| cancelled \| failed`, kèm `workspace_telemetry`, `continuation_turn_id`, `hop_index`, `barge_in`; server trả `UI_ACTION_RESULT_ACK` |
| Đồng thuận Tầng 2 qua `USER_CONSENT_ACCEPTED/REJECTED` | **Khác** | Client gửi `UI_ACTION_CONFIRM {action_id, approved}`, server trả `UI_ACTION_CONFIRMED` hoặc `UI_ACTION_CANCELLED`; kho chờ TTL `300s` |
| Vòng kín có giới hạn $K_{\max} = 3$ | **Đã triển khai** | `max_hops = 3`; dừng khi lặp chữ ký thao tác, gặp thao tác mở bài hoặc có barge-in |
| `HUMAN_BARGE_IN` mỗi phím bấm, `AbortController` phía server | **Đã triển khai, khác chi tiết** | Chỉ bật khi đang có vòng tiếp nối; lý do: `chat_typing`, `project_draft_typing`, `manual_tab_switch`, `undo`, `stop_button`; server hủy `_CancelToken` và trả `BARGE_IN_ACK` |
| Undo 1 chạm, phân tầng tự chủ | **Đã triển khai** | 54 op Tầng 1 (`auto_undo`, ngăn xếp Undo 10), 13 op Tầng 2, 4 op tự nâng bậc khi sắp ghi đè |
| Validator `validate_socratic_action`, Jaccard `> 0.65` | **Thay thế** | 12 op viết hộ bị loại tại `runtime/ui_action_bus.py`, gỡ các tham số `draft_content`, `force_complete`, `status`, `is_verified`, `passed`, `evidence_guard_passed`; route Project Studio trả `403` cho tutor; rubric hai trích dẫn qua `EvidenceGuard` + SymPy |
| Chạy mô phỏng ngay trong Project Studio | **Không** | Mô phỏng chạy trên bảng (`pin_simulation`) hoặc `SimulationSandbox.tsx`; Project Studio là nơi viết sản phẩm và nhận phản biện rubric |

Hệ thống gia sư AI tương tác thời gian thực đòi hỏi sự cân bằng tinh tế giữa tính chủ động hỗ trợ và việc tôn trọng không gian tư duy độc lập của người học [1, 2]. Việc chuyển đổi từ mô hình phản hồi thụ động (Reactive Paradigm) sang mô hình chủ động điều khiển giao diện ngữ nghĩa (Mixed-Initiative UI Control) đặt ra những thách thức nghiêm trọng về mặt chi phí tính toán, độ trễ hệ thống và nguy cơ gây gián đoạn luồng nhận thức của sinh viên [1, 3]. Khi một hệ thống AI can thiệp không đúng lúc hoặc quá mức, hiện tượng "Clippy Syndrome" xuất hiện, khiến người học mất tập trung và giảm hiệu quả tiếp thu kiến thức [1, 4].

Để nâng cấp hệ thống gia sư AI Lemma dựa trên kết nối WebSocket thời gian thực, nghiên cứu này tổng hợp các tiến bộ kỹ thuật giai đoạn 2024–2026 trong lĩnh vực Agent LLM chủ động, xử lý ba bài toán cốt lõi: cổng kích hoạt không tốn token LLM (0-Token Timing Gate), vòng lặp kiểm soát giao diện ngữ nghĩa bị chặn (Bounded Closed-Loop UI Control), và chiến lược sư phạm Socratic chống viết hộ (Anti-Ghostwriting Protocol) [1, 5, 6].

---

## Bảng So Sánh Các Hệ Thống Nghiên Cứu Hàng Đầu (2024–2026)

Bảng tổng hợp dưới đây bao gồm 9 công trình nghiên cứu và hệ thống tiêu biểu giai đoạn 2024–2026, tập trung vào cơ chế kích hoạt toán học, khả năng điều khiển giao diện ngữ nghĩa và các chiến lược chống phát tán tin nhắn rác (anti-spam) cũng như chống lặp vô hạn [1, 4, 5, 6, 7, 8, 9, 10, 11].

| Title | Venue/Year & Verified URL | GitHub URL | Core Trigger/Scoring Math | Anti-Spam & Loop-Guard Mechanism |
| :--- | :--- | :--- | :--- | :--- |
| **Proactive Agent: Shifting LLM Agents from Reactive Responses to Active Assistance** | ICLR 2025 [3, 12]<br>[https://arxiv.org/abs/2410.12361](https://arxiv.org/abs/2410.12361) [4] | [https://github.com/thunlp/ProactiveAgent](https://github.com/thunlp/ProactiveAgent) [13] | Dự đoán tác vụ $P_t = f_\theta(E_t, A_t, S_t)$, tối ưu hóa kỳ vọng chấp nhận người dùng $\max_\theta \mathbb{E}[R_t]$ với $R_t \in \{0, 1\}$ [4]. | Mô hình Reward Model tự động chấm điểm khả năng chấp nhận của người dùng trước khi phát sinh hành động can thiệp [4]. |
| **Proactive Conversational Agents with Inner Thoughts** | CHI 2025 [1, 14]<br>[https://arxiv.org/abs/2501.00383](https://arxiv.org/abs/2501.00383) [9] | [https://github.com/xybruceliu/thoughtful-agents](https://github.com/xybruceliu/thoughtful-agents) [8] | Đánh giá điểm động lực nội tại (Intrinsic Motivation Score) $M(T) \in [1, 5]$ dựa trên Saliency và Dialogue Gaps [8, 15]. | Phân tách suy nghĩ ẩn (covert process) và phát ngôn công khai (overt response); chỉ phát ngôn khi $M(T) \ge \tau_{\text{speak}}$ [8]. |
| **Proactive AI: Replannable Temporal Message Queues** | arXiv 2026<br>[https://arxiv.org/abs/2610.05159](https://arxiv.org/abs/2610.05159) [11] | No official repo | Hàng chờ thông điệp thời gian thực $\mathcal{Q}(t)$ được kích hoạt bởi sự kiện nhịp sinh học Dialogue-Pacemaker Event [11]. | Cơ chế Reconsideration Before Execution: Đánh giá lại tính đúng đắn của hành động trước khi gửi; cho phép hủy bỏ lệnh pending [11]. |
| **DiscussLLM: Decoupled Classifier-Generator System** | arXiv 2025<br>[https://arxiv.org/abs/2508.18167](https://arxiv.org/abs/2508.18167) [1] | No official repo | Bộ phân loại nhị phân siêu nhẹ (RoBERTa): $\mathcal{L}_{\text{BCE}}(\phi) = -\sum [y_k \log p_k + (1-y_k)\log(1-p_k)]$ [16]. | LLM sinh văn bản chỉ được gọi khi bộ phân loại đưa ra nhãn `SPEAK` ($y_k=1$); giữ giữ im lặng tuyệt đối khi là `SILENT` ($y_k=0$) [16]. |
| **ProEvent: Event-Centric Benchmark for Proactive Agents** | EMNLP 2025/2026 [17]<br>[https://arxiv.org/html/2607.17701v1](https://arxiv.org/html/2607.17701v1) [7] | [https://github.com/GZ-Li/ProEvent](https://github.com/GZ-Li/ProEvent) [18] | Đánh giá đa chiều dựa trên chỉ số thời điểm can thiệp (Timeliness Score) và tính chính xác của hành động ngữ cảnh [7]. | Giới hạn cửa sổ theo dõi sự kiện theo thời gian thực và tự động loại bỏ các can thiệp trùng lặp trong luồng chat [7]. |
| **Proactive Agent Research Environment (Pare)** | arXiv 2026<br>[https://arxiv.org/abs/2604.00842](https://arxiv.org/abs/2604.00842) [5] | No official repo | Mô hình hóa ứng dụng kỹ thuật số dưới dạng Máy trạng thái hữu hạn (FSM) với không gian hành động phụ thuộc trạng thái [5]. | Giới hạn không gian chuyển dịch trạng thái FSM; ngăn chặn lặp bằng quy tắc chuyển vùng hợp lệ và chặn số hop tối đa [5]. |
| **Proactive AI Agent (GUI-Owl Integration)** | GitHub 2025<br>[https://github.com/proactiveaiagent/Proactive_AI_Agent](https://github.com/proactiveaiagent/Proactive_AI_Agent) [10] | [https://github.com/proactiveaiagent/Proactive_AI_Agent](https://github.com/proactiveaiagent/Proactive_AI_Agent) [10] | Bộ nhớ phân tầng 7 lớp (PersonMemory) kết hợp phân tích nhu cầu theo thời gian thực qua giao diện người dùng [10]. | Yêu cầu xác nhận chủ động từ người dùng (User Confirmation Feedback Loop) trước khi thi hành các lệnh tác động ứng dụng [10]. |
| **TowardsSocratiCode: Generative AI Socratic Tutoring** | arXiv 2026<br>[https://arxiv.org/abs/2605.17857](https://arxiv.org/abs/2605.17857) [6] | No official repo | Cấu trúc luồng đối thoại Socratic với các mốc dừng cứng (Hard Stopping Points) bắt buộc người học phải phản hồi tư duy [6]. | Ràng buộc logic không cung cấp câu trả lời hoặc viết code hộ; bắt buộc dừng luồng để chờ học viên tự đưa ra phản hồi [6]. |
| **ITS Wheel-Spinning Detection Frameworks** | EDM/AIED 2024–2025 [19, 20, 21]<br>[https://educationaldatamining.org/EDM2025](https://educationaldatamining.org/EDM2025) [21] | No official repo | Mô hình Bayesian Knowledge Tracing (BKT) và N-CCR xác định xác suất loay hoay thất bại liên tục $P(WS)$ [2, 21]. | Ngắt tương tác tự động khi số lần thử không đạt mức độ làm chủ kiến thức $K_t$ vượt quá ngưỡng giới hạn quy định [2]. |

---

## Phân Tách Sâu 3 Kiến Trúc Cốt Lõi

### 1. Kiến Trúc Phân Tách Cổng Kích Hoạt 0-Token & Tiến Trình Suy Nghĩ Ẩn (Inner Thoughts)

Việc duy trì mô hình LLM kiểm tra liên tục trạng thái người dùng (polling) tạo ra gánh nặng chi phí tính toán vô cùng lớn và gây ra độ trễ không đáp ứng được yêu cầu thời gian thực [1, 16]. Để giải quyết triệt để vấn đề này, kiến trúc DiscussLLM đề xuất giải pháp phân tách hoàn toàn giữa hai nhiệm vụ: quyết định *khi nào nên nói* (When to Speak) và quyết định *nói điều gì* (What to Say) [1, 16].

Mô hình quyết định can thiệp (Intervention Classifier) vận hành như một bộ phân loại nhị phân siêu nhẹ chạy trên CPU với mô hình Transformer cỡ nhỏ (như RoBERTa-base) [16]. Tại mỗi thời điểm có sự thay đổi Telemetry từ giao diện người dùng, vector đặc trưng ngữ cảnh $C_k$ được đưa vào bộ phân loại để dự đoán nhãn nhị phân $y_k \in \{0, 1\}$, tương ứng với trạng thái `SILENT` (0) hoặc `SPEAK` (1) [16]. Quá trình huấn luyện bộ phân loại này tối ưu hóa hàm mất mát Binary Cross-Entropy trên chuỗi dữ liệu tương tác [16]:

$$\mathcal{L}_{\text{BCE}}(\phi) = - \sum_{k=1}^{|D|} \left[ y_k \log p_k + (1 - y_k) \log(1 - p_k) \right]$$

Trong đó $p_k = P(y_k = 1 \mid C_k; \phi)$ biểu thị xác suất cần thiết phải thực hiện can thiệp [16]. Bằng cách này, mô hình LLM lớn chỉ được kích hoạt khi $y_k = 1$, giảm tới 90% số lượng token lãng phí cho các truy vấn không cần thiết [1, 16].

Khi cổng kích hoạt 0-token chuyển trạng thái cho phép can thiệp, khung làm việc Inner Thoughts tiếp quản quy trình xử lý nội tại của Agent [8, 9]. Thay vì lập tức tạo đầu ra hội thoại gửi đến người học, Agent duy trì một luồng suy nghĩ ẩn (covert train of thoughts) chạy song song với luồng giao diện [8, 9]. Luồng suy nghĩ ẩn liên tục đánh giá mức độ quan trọng của thông tin (Saliency) và khoảng trống kiến thức của người học để tính toán Điểm động lực nội tại (Intrinsic Motivation Score) $M(T) \in [1, 5]$ [8]. 

Kết hợp với các mô hình phát hiện trạng thái bế tắc (Wheel-Spinning Detection) trong Hệ gia sư thông minh (ITS), xác suất sinh viên đang nỗ lực không hiệu quả $P(WS)$ được bổ sung làm trọng số tính toán [2]. Mô hình BKT cập nhật trạng thái làm chủ kiến thức $P(L_k)$ qua từng hành động [2]:

$$P(L_k \mid \text{Obs}_k) = \frac{P(L_{k-1}) \cdot (1 - P(S))}{P(L_{k-1}) \cdot (1 - P(S)) + (1 - P(L_{k-1})) \cdot P(G)}$$

$$P(WS_k) = 1 - P(L_k) \quad \text{khi } k \ge N_{\text{threshold}}$$

Trong đó $P(S)$ là xác suất sơ suất và $P(G)$ là xác suất đoán đúng [2]. Quyết định can thiệp chính thức được đưa ra khi và chỉ khi điểm động lực nội tại vượt qua ngưỡng thiết lập $\tau_{\text{speak}}$ đồng thời chỉ số $P(WS_k)$ phản ánh trạng thái loay hoay bế tắc của sinh viên [2, 8]. Cơ chế hai tầng này loại bỏ triệt để hiện tượng tin nhắn rác và bảo vệ không gian tư duy độc lập của người học [1, 8].

---

### 2. Kiến Trúc Hàng Chờ Thông Điệp Tự Điều Chỉnh Theo Thời Gian (Replannable Temporal Message Queues)

Mô hình hội thoại thụ động truyền thống vận hành dựa trên các lượt giao tiếp luân phiên cố định, hoàn toàn không phù hợp với môi trường không gian làm việc thực hành tương tác như Lemma [3, 11]. Kiến trúc Proactive AI giới thiệu giải pháp Hàng chờ thông điệp thời gian thực có thể điều chỉnh (Replannable Temporal Message Queue), coi tương tác là một dòng thời gian sự kiện liên tục và các hành động chưa gửi là các trạng thái có thể sửa đổi [11].

Hàng chờ thời gian thực quản lý hai loại hành động phản hồi pending chính [11]:
1. **Chuỗi hành động `Send` đã chuẩn bị sẵn:** Các thông điệp hoặc lệnh UI đã được sinh hoàn chỉnh nội dung, chờ đến mốc thời gian $t_{\text{eligible}}$ để phát đến client [11].
2. **Hành động `Reconsider` (Đánh giá lại):** Các điểm giữ chỗ logic trên dòng thời gian. Khi thời gian chạm mốc $t_{\text{eligible}}$, hệ thống không phát thông điệp có sẵn mà thực hiện một chu kỳ đánh giá mới dựa trên ngữ cảnh tức thời [11].

Trạng thái của hàng chờ được mô hình hóa toán học như sau [11]:

$$\mathcal{Q}(t) = \{(a_i, t_{\text{eligible}, i}, \text{type}_i) \mid i = 1, \dots, N\}$$

Sự thay đổi của dòng thời gian được kích hoạt bởi ba nhóm sự kiện chính: Sự kiện thao tác từ người dùng (User Events), Sự kiện đến hạn của hàng chờ (Due Queue Actions), và Sự kiện nhịp sinh học đối thoại (Dialogue-Pacemaker Events) [11]. Khi bất kỳ sự kiện nào xuất hiện tại thời điểm $t$, bộ lập kế hoạch thực hiện hàm tái lập kế hoạch [11]:

$$\mathcal{Q}(t^+) = \text{Replan}(\mathcal{Q}(t), e_t, S_t)$$

Nguyên tắc cốt lõi của kiến trúc này là **Reconsideration Before Execution** (Tái đánh giá trước khi thực thi) [11]. Khi một hành động $a_i$ trong hàng chờ đến mốc thời gian gửi $t_{\text{exec}}$, hệ thống không tự động đẩy payload về phía client [11]. Thay vào đó, một bước đối soát ngữ cảnh tức thời được thực hiện [11]:

$$\text{Validate}(a_i, S_{t_{\text{exec}}}) = \begin{cases} \text{Execute} & \text{nếu } S_{t_{\text{exec}}} \sim S_{\text{planned}} \\ \text{Cancel / Modify} & \text{nếu } S_{t_{\text{exec}}} \nsim S_{\text{planned}} \end{cases}$$

Nếu trong thời gian thông điệp can thiệp đang nằm trong hàng chờ, sinh viên đã tự sửa được lỗi hoặc tự chuyển sang bước tiếp theo ($S_{t_{\text{exec}}} \nsim S_{\text{planned}}$), hành động $a_i$ lập tức bị hủy bỏ hoặc cập nhật lại mà không gây ảnh hưởng đến trải nghiệm làm bài [11].

---

### 3. Kiến Trúc Điều Kiểm Giao Diện Bị Chặn (Bounded Closed-Loop UI Control) Và Quy Tắc Socratic

Để đại lý AI có thể chủ động hỗ trợ người học thao tác trên không gian làm việc multi-tab mà không gây ra hiện tượng lặp vô hạn hoặc thực thi sai lệch, kiến trúc Pare mô hình hóa ứng dụng dưới dạng một Máy trạng thái hữu hạn (FSM) với không gian hành động bị chặn [5].

Giao diện người dùng được biểu diễn chính thức bằng cấu trúc [5]:

$$\mathcal{M}_{\text{UI}} = \langle \mathcal{S}, \mathcal{A}_{\text{UI}}, \delta, S_0 \rangle$$

Trong đó $\mathcal{S}$ là tập hợp các trạng thái giao diện ngữ nghĩa, $\mathcal{A}_{\text{UI}}$ là tập các lệnh điều khiển hai tầng, và $\delta: \mathcal{S} \times \mathcal{A}_{\text{UI}} \to \mathcal{S}$ là hàm chuyển trạng thái [5]. Chu trình điều khiển khép kín vận hành theo luồng: `Observe` (Thu thập Telemetry) $\to$ `UI_ACTION` (Phát lệnh điều khiển) $\to$ `Settled State Delta` (Xác nhận kết quả `UI_ACTION_RESULT`) $\to$ `LLM Continuation` (Tiếp tục suy luận) [5].

Để đảm bảo an toàn tuyệt đối và tránh tình trạng Agent bị kẹt trong các vòng lặp công cụ (tool loop), số lượng bước tự động chuyển dịch (hop count) trong một chu kỳ can thiệp bị giới hạn bởi hằng số cứng $K_{\text{max}} \le 3$:

$$\sum_{h=1}^{H} \mathbb{I}(a_{\text{UI}}^{(h)}) \le K_{\text{max}}$$

Nếu chu kỳ vượt quá $K_{\text{max}}$ bước mà chưa đạt tới trạng thái ổn định mục tiêu, Agent bắt buộc phải ngắt vòng tự động, trả quyền điều khiển hoặc phát lệnh Tier 2 yêu cầu người dùng xác nhận.

Về mặt sư phạm, dựa trên các nguyên lý được chứng minh trong công trình TowardsSocratiCode, không gian hành động của Agent $\mathcal{A}_{\text{UI}}$ phải tuân thủ nghiêm ngặt nguyên tắc phân tách thẩm quyền [6]:

$$\mathcal{A}_{\text{UI}} = \mathcal{A}_{\text{scaffold}} \cup \mathcal{A}_{\text{edit}}$$

Ràng buộc bảo vệ tuyệt đối (Hard Pedagogical Invariant):

$$a_{\text{Agent}} \cap \mathcal{A}_{\text{edit}} = \emptyset$$

Agent chỉ sở hữu quyền tương tác trên tập $\mathcal{A}_{\text{scaffold}}$ (điều hướng tab, ghin tài liệu giáo trình, đánh dấu nút đồ thị kiến thức, hiển thị gợi ý trên bảng phụ), và hoàn toàn bị cấm thực thi các hành động thuộc $\mathcal{A}_{\text{edit}}$ (ghi ký tự vào khung bài làm của sinh viên, điền đáp án bài tập) [6]. Mọi can thiệp sư phạm phải dừng lại ở các mốc tư duy bắt buộc sinh viên phải tự mình đưa ra câu trả lời [6].

---

## Kế Hoạch Kiến Trúc Thực Thi Cho Lemma

Kiến trúc tích hợp hệ thống gia sư AI Lemma được thiết kế hoàn chỉnh dựa trên việc kết nối trực tiếp các mô hình nghiên cứu lý thuyết vào luồng dữ liệu WebSocket thời gian thực của không gian làm việc.

### Sơ Đồ Khối Luồng Dữ Liệu Tích Hợp

1. **Đầu Vào Telemetry (`WorkspaceTelemetrySnapshot`)**: Nhận dữ liệu tương tác từ client qua kênh WebSocket thời gian thực.
2. **Cổng Kích Hoạt 0-Token Pre-LLM (Thực thi trên CPU, < 5ms)**:
   - Tính toán chỉ số can thiệp tổng hợp $\mathcal{S}_{\text{gate}}$.
   - Đánh giá xác suất bế tắc $P(WS)$ thông qua mô hình BKT / Wheel-Spinning.
3. **Phân Nhánh Quyết Định**:
   - **$\mathcal{S}_{\text{gate}} < \text{Ngưỡng}$**: Bỏ qua kích hoạt LLM (`Suppress LLM / Maintain Quiet`), bảo toàn không gian tư duy của học viên và tiết kiệm chi phí token.
   - **$\mathcal{S}_{\text{gate}} \ge \text{Ngưỡng}$**: Kích hoạt chu trình Agent ReAct.
4. **Hàng Chờ Thông Điệp Tự Điều Chỉnh & Bộ Lọc Chống Viết Hộ**:
   - Quản lý hàng chờ thông điệp thời gian thực (*Replannable Temporal Message Queue*), áp dụng cơ chế tái đánh giá trước khi thực thi (*Reconsideration Before Execution*).
   - Kiểm duyệt hành động qua bộ lọc sư phạm (*Anti-Ghostwriting Filter*).
5. **Bus Điều Khiển Giao Diện 2 Tầng (2-Tier UI Action Bus)**:
   - *Hành động Tier 1 (Tự động thực thi)*: Điều hướng ngữ cảnh giao diện kèm hỗ trợ hoàn tác 1-click (Auto Exec + Undo Snapshot).
   - *Hành động Tier 2 (Yêu cầu xác nhận)*: Tạm dừng và hiển thị hộp thoại xin ý kiến học viên (Request User Confirmation).
6. **Khung Kết Quả Thao Tác Giao Diện (`UI_ACTION_RESULT`)**: Client gửi xác nhận trạng thái giao diện đã ổn định về phía server.
7. **Tiếp Tục Vòng Lặp Suy Luận Khép Kín (Closed-Loop Continuation)**: Giới hạn số bước tự động tối đa $K_{\text{max}} \le 2\text{--}3$ hops để ngăn chặn lặp vô hạn.

---

### 1. Triển Khai Cổng Kích Hoạt 0-Token Pre-LLM (< 5ms CPU)

Cổng kích hoạt 0-token chạy trực tiếp trên tầng Node.js/Go Gateway của Lemma, xử lý các khung `WorkspaceTelemetrySnapshot` gửi về qua WebSocket với độ trễ tính toán dưới 5ms mà không cần gọi đến bất kỳ mô hình LLM nào.

#### Mô Hình Chấm Điểm Kích Hoạt

$$\mathcal{S}_{\text{gate}} = w_1 \cdot \mathcal{S}_{\text{stall}} + w_2 \cdot \mathcal{S}_{\text{thrash}} + w_3 \cdot P(WS) - w_4 \cdot \mathcal{S}_{\text{draft\_velocity}}$$

Các chỉ số thành phần được trích xuất trực tiếp từ Telemetry:
* **Chỉ số dừng bất thường ($\mathcal{S}_{\text{stall}}$):** Hàm Sigmoid điều biến thời gian dừng tại một vị trí: 
  $$\mathcal{S}_{\text{stall}} = \sigma \left( \frac{t_{\text{dwell\_ms}} - 45000}{10000} \right)$$
* **Chỉ số chuyển Tab liên tục ($\mathcal{S}_{\text{thrash}}$):** Mức độ phân tán chú ý trong 60 giây: 
  $$\mathcal{S}_{\text{thrash}} = \min \left( 1.0, \frac{N_{\text{tab\_switches\_60s}}}{6} \right)$$
* **Xác suất Wheel-Spinning ($P(WS)$):** Cập nhật qua thuật toán BKT dựa trên chuỗi làm bài quiz/exercise thất bại liên tiếp trên nút kiến thức hiện tại [2].
* **Tốc độ soạn thảo văn bản ($\mathcal{S}_{\text{draft\_velocity}}$):** Trọng số làm giảm điểm can thiệp khi sinh viên đang tập trung gõ bài làm: 
  $$\mathcal{S}_{\text{draft\_velocity}} = \tanh \left( \frac{\text{chars\_per\_min}}{120} \right)$$

#### Thuật Toán Phân Định Trạng Thái Bằng TypeScript

```typescript
export interface WorkspaceTelemetrySnapshot {
  sessionId: string;
  timestamp: number;
  activeTab: 'Reader' | 'Chalkboard' | 'KnowledgeGraph' | 'Quiz' | 'Simulation' | 'ProjectStudio';
  dwellTimeMs: number;
  tabSwitchCount60s: number;
  quizHesitationIndex: number;
  draftCharVelocityPerMin: number;
  conceptMasteryMap: Record<string, number>;
  consecutiveFailures: number;
}

export type GateDecision = 'SILENT' | 'TRIGGER_COLD_START' | 'TRIGGER_WHEEL_SPINNING';

export function evaluateTimingGate(telemetry: WorkspaceTelemetrySnapshot): GateDecision {
  const S_stall = 1 / (1 + Math.exp(-(telemetry.dwellTimeMs - 45000) / 10000));
  const S_thrash = Math.min(1.0, telemetry.tabSwitchCount60s / 6);
  const P_ws = telemetry.consecutiveFailures >= 3 ? 0.85 : (telemetry.consecutiveFailures * 0.25);
  const S_draft = Math.tanh(telemetry.draftCharVelocityPerMin / 120);

  // Tính điểm tổng hợp gateScore trên CPU (< 1ms)
  const gateScore = (0.35 * S_stall) + (0.25 * S_thrash) + (0.30 * P_ws) - (0.40 * S_draft);

  // Trạng thái 1: Sinh viên đang tư duy/gõ bài tích cực -> Giữ im lặng tuyệt đối
  if (S_draft > 0.5 || gateScore < 0.45) {
    return 'SILENT';
  }

  // Trạng thái 2: Trì hoãn mở đầu khóa học (Cold-Start Stall)
  if (telemetry.dwellTimeMs > 60000 && telemetry.tabSwitchCount60s === 0 && telemetry.draftCharVelocityPerMin === 0) {
    return 'TRIGGER_COLD_START';
  }

  // Trạng thái 3: Bế tắc / Swirling / Wheel-Spinning
  if (gateScore >= 0.65 || P_ws >= 0.75) {
    return 'TRIGGER_WHEEL_SPINNING';
  }

  return 'SILENT';
}
```

---

### 2. Giao Thức Điều Kiểm Giao Diện Bị Chặn Bằng WebSocket

Khi cổng kích hoạt xác định trạng thái cần can thiệp, luồng ReAct trên server phát các lệnh điều khiển hai tầng qua kết nối WebSocket hai chiều.

#### Cấu Trúc Thông Điệp Yêu Cầu (`UI_ACTION_REQUEST`)

```json
{
  "type": "UI_ACTION_REQUEST",
  "requestId": "req_9982_hop1",
  "sessionId": "sess_lem_882",
  "hopCount": 1,
  "maxHops": 3,
  "actionTier": 1,
  "action": {
    "command": "NAVIGATE_TAB",
    "targetTab": "Chalkboard",
    "params": {
      "highlightSection": "sec_linear_algebra_matrix",
      "pinBlockId": "block_matrix_rot_3d"
    }
  },
  "idempotencyKey": "ik_sess_lem_882_step1_v1"
}
```

#### Cấu Trúc Thông Điệp Phản Hồi Trạng Thái (`UI_ACTION_RESULT`)

```json
{
  "type": "UI_ACTION_RESULT",
  "requestId": "req_9982_hop1",
  "status": "SUCCESS",
  "settledStateDelta": {
    "activeTab": "Chalkboard",
    "visibleBlocks": ["block_matrix_rot_3d"],
    "userSelection": null
  },
  "timestamp": 1771891200500
}
```

#### Quy Trình Quản Lý Tương Tác Phân Tầng (2-Tier Bus Management)

* **Thi hành lệnh Tier 1 (Tự động kèm SnapShot Undo 1-Click):**
  Khi phát lệnh Tier 1 (như `NAVIGATE_TAB`, `HIGHLIGHT_KG_NODE`, `PIN_CHALKBOARD_BLOCK`), client lưu vị trí trạng thái hiện tại vào bộ nhớ đệm `UndoStack`. Giao diện hiển thị một thanh thông báo nhỏ: *"AI Tutor vừa mở tài liệu hỗ trợ trên Bảng phụ"* kèm nút bấm **[Hoàn tác]**. Nếu người dùng nhấn **Hoàn tác**, client gửi thông điệp khôi phục trạng thái và hủy luồng ReAct hiện tại.

* **Thi hành lệnh Tier 2 (Yêu cầu sự đồng ý của học viên):**
  Đối với các tác động lớn đến tiến trình học (như `LAUNCH_STEP_BY_STEP_LESSON` hoặc `RESET_SIMULATION_PARAMS`), Agent phát yêu cầu Tier 2. Giao diện hiển thị Modal xác nhận. Vòng lặp ReAct tạm dừng ở trạng thái `WAITING_FOR_USER_CONSENT` cho đến khi nhận được khung WebSocket `USER_CONSENT_ACCEPTED` hoặc `USER_CONSENT_REJECTED`.

* **Cơ chế hủy can thiệp khẩn cấp (Instant Human Barge-in):**
  Ngay khi sinh viên nhấn bất kỳ phím gõ nào hoặc click chuyển tab thủ công trong lúc Agent đang thực thi chuỗi hành động, client lập tức gửi khung `HUMAN_BARGE_IN` qua WebSocket:

```json
{
  "type": "HUMAN_BARGE_IN",
  "sessionId": "sess_lem_882",
  "timestamp": 1771891201000
}
```

Nhận được khung `HUMAN_BARGE_IN`, Server kích hoạt `AbortController.abort()` ngắt kết nối API LLM, xóa toàn bộ các hành động pending trong Hàng chờ thời gian thực và nhượng quyền ưu tiên hoàn toàn cho người dùng [11].

---

### 3. Đại Lý Sư Phạm Socratic & Cơ Chế Chống Viết Hộ (Anti-Ghostwriting Enforcer)

Để bảo đảm Agent đóng vai trò giàn giáo hỗ trợ (Scaffolding) mà không làm mất đi tính chủ động tư duy của sinh viên, hệ thống áp dụng bộ lọc kiểm duyệt hành động trước khi phát đi qua kết nối WebSocket [6].

#### Quy Tắc Phân Vùng Quyền Hạn Tương Tác

* **Vùng bài làm (`Project Studio` Draft Buffer):** Quyền **Strict Read-Only**. Agent được phép đọc mã nguồn hoặc văn bản bài làm để phân tích lỗi nhưng bị cấm tuyệt đối phát sinh các hành động chèn, sửa hoặc hoàn thiện văn bản bài làm [6].
* **Vùng không gian hỗ trợ (`Chalkboard` / `Knowledge Graph` / `Reader`):** Quyền **Read-Write Scaffolding**. Agent được phép chuyển tab, ghin công thức mẫu, hiển thị gợi ý từng bước và đánh giá tiêu chí Rubric [6].

#### Thuật Toán Kiểm Duyệt Socratic Trực Tiếp Bằng Python

```python
import re
from typing import Dict, Any

class AntiGhostwritingViolation(Exception):
    pass

def compute_string_similarity(str1: str, str2: str) -> float:
    # Hàm tính độ tương đồng chuỗi để phát hiện việc tiết lộ đáp án trực tiếp
    set1, set2 = set(str1.lower().split()), set(str2.lower().split())
    intersection = set1.intersection(set2)
    return len(intersection) / float(max(len(set1), len(set2), 1))

def validate_socratic_action(ui_action_payload: Dict[str, Any], target_solution_text: str) -> bool:
    action = ui_action_payload.get("action", {})
    command = action.get("command")
    params = action.get("params", {})
    
    # Ràng buộc 1: Cấm tuyệt đối các lệnh can thiệp sửa đổi trực tiếp vào ô bài làm của sinh viên
    FORBIDDEN_COMMANDS = [
        "WRITE_STUDENT_DRAFT", 
        "INSERT_CODE_SOLUTION", 
        "AUTO_COMPLETE_EXERCISE",
        "REPLACE_WORKSPACE_TEXT"
    ]
    if command in FORBIDDEN_COMMANDS:
        raise AntiGhostwritingViolation(
            f"Hard Pedagogical Invariant Violated: Agent attempted direct edit via command '{command}'."
        )
        
    # Ràng buộc 2: Cấm tiết lộ đáp án trực tiếp trên Bảng phụ (Chalkboard)
    if command == "PIN_CHALKBOARD_BLOCK":
        pinned_text = params.get("content", "")
        similarity = compute_string_similarity(pinned_text, target_solution_text)
        if similarity > 0.65:
            # Từ chối thi hành lệnh; yêu cầu LLM chuyển đổi nội dung thành câu hỏi gợi mở Socratic
            return False

    # Ràng buộc 3: Bắt buộc dừng tại mốc phản hồi người học (Hard Stopping Point)
    if command == "LAUNCH_STEP_BY_STEP_LESSON":
        if not params.get("requireStudentResponsePoint", False):
            raise AntiGhostwritingViolation(
                "Socratic Protocol Error: Step-by-step lesson must contain a hard stopping point for student interaction."
            )

    return True
```

#### Quy Trình Điều Trợ Socratic Thực Tế

1. **Phát hiện:** Cổng kích hoạt 0-token ghi nhận $P(WS) = 0.85$ khi sinh viên liên tục chạy sai kết quả mô phỏng trong `Project Studio` [2].
2. **Hop 1 (Tier 1 Action):** Agent phát lệnh `NAVIGATE_TAB` mở `Knowledge Graph`, đánh dấu khái niệm *"Định luật Bảo toàn Động lượng"*, sau đó mở `Chalkboard` và ghin lại sơ đồ phân tích lực tổng quát.
3. **Hop 2 (Socratic Interjection):** Agent đưa ra câu hỏi gợi mở qua luồng thoại: *"Thầy thấy hệ thống mô phỏng của em đang gặp hiện tượng mất năng lượng sau va chạm. Quan sát sơ đồ lực trên Bảng phụ, em nhận thấy điều kiện nào của Vận tốc ban đầu chưa được thỏa mãn?"* [6]
4. **Tạm dừng bắt buộc:** Vòng lặp ReAct dừng lại ở mốc dừng cứng (Hard Stopping Point) [6]. Sinh viên bắt buộc phải tự suy nghĩ, chọn hướng giải quyết và tự tay chỉnh sửa lại mã nguồn hoặc thông số trong `Project Studio`.

---

## Kết Luận

Nghiên cứu ứng dụng các mô hình Agent LLM chủ động giai đoạn 2024–2026 cho hệ thống gia sư AI Lemma khẳng định rằng tính chủ động hiệu quả không đến từ việc truy vấn LLM liên tục, mà xuất phát từ việc xây dựng kiến trúc phân tầng hợp lý [1, 11, 16]. Việc tích hợp bộ lọc 0-token tốc độ cao trên CPU (< 5ms), hàng chờ thông điệp thời gian thực có khả năng tự điều chỉnh và giao thức kiểm soát giao diện hai tầng khép kín giúp Lemma giải quyết triệt để bài toán trễ, giảm tối đa chi phí token và loại bỏ nguy cơ gây gián đoạn tư duy người học [1, 5, 11]. Đồng thời, việc áp dụng nghiêm ngặt các quy tắc Socratic chống viết hộ đảm bảo đại lý AI luôn giữ đúng vai trò giàn giáo hỗ trợ sư phạm, thúc đẩy sinh viên tự chủ phát triển năng lực tư duy độc lập [6].

---

## Tài Liệu Tham Khảo

1. DiscussLLM: Teaching Large Language Models When to Speak - arXiv, [https://arxiv.org/pdf/2508.18167](https://arxiv.org/pdf/2508.18167)
2. (PDF) Identifying Students' Learning Patterns in Online Learning Environments: A Literature Review - ResearchGate, [https://www.researchgate.net/publication/367730142_Identifying_Students'_Learning_Patterns_in_Online_Learning_Environments_A_Literature_Review](https://www.researchgate.net/publication/367730142_Identifying_Students'_Learning_Patterns_in_Online_Learning_Environments_A_Literature_Review)
3. PROACTIVE AGENT: SHIFTING LLM AGENTS FROM REACTIVE RESPONSES TO ACTIVE ASSISTANCE - OpenReview, [https://openreview.net/pdf?id=sRIU6k2TcU](https://openreview.net/pdf?id=sRIU6k2TcU)
4. Proactive Agent: Shifting LLM Agents from Reactive Responses to Active Assistance - arXiv, [https://arxiv.org/abs/2410.12361](https://arxiv.org/abs/2410.12361)
5. [2604.00842] Proactive Agent Research Environment: Simulating Active Users to Evaluate Proactive Assistants - arXiv, [https://arxiv.org/abs/2604.00842](https://arxiv.org/abs/2604.00842)
6. learning-wiki/claims/prompt-refinement-shifts-genai-toward-socratic-support.md at main - GitHub, [https://github.com/Learning-Design-Alliance/learning-wiki/blob/main/claims/prompt-refinement-shifts-genai-toward-socratic-support.md](https://github.com/Learning-Design-Alliance/learning-wiki/blob/main/claims/prompt-refinement-shifts-genai-toward-socratic-support.md)
7. ProEvent: An Event-centric Benchmark for Proactive Agents - arXiv, [https://arxiv.org/html/2607.17701v1](https://arxiv.org/html/2607.17701v1)
8. GitHub - xybruceliu/thoughtful-agents: A Python framework for building proactive LLM agents that simulate human-like cognitive processes. Enables agents to continuously generate and evaluate thoughts in parallel with conversations, and autonomously determining when and how to engage., [https://github.com/xybruceliu/thoughtful-agents](https://github.com/xybruceliu/thoughtful-agents)
9. [2501.00383] Proactive Conversational Agents with Inner Thoughts - arXiv, [https://arxiv.org/abs/2501.00383](https://arxiv.org/abs/2501.00383)
10. proactiveaiagent/Proactive_AI_Agent: Know You better than Yourself: LLM-based Proactive Personal Assistant Empowered by Lifelong Learning and Self-Evolving AI Agent - GitHub, [https://github.com/proactiveaiagent/Proactive_AI_Agent](https://github.com/proactiveaiagent/Proactive_AI_Agent)
11. Untitled, [https://arxiv.org/abs/2610.05159](https://arxiv.org/abs/2610.05159)
12. Proactive Service Agents: A Unified Decision Framework, Methods, and Evaluation - arXiv, [https://arxiv.org/html/2609.03727v1](https://arxiv.org/html/2609.03727v1)
13. thunlp/ProactiveAgent: A LLM-based Agent that predict its tasks proactively. - GitHub, [https://github.com/thunlp/ProactiveAgent](https://github.com/thunlp/ProactiveAgent)
14. Proactive Conversational Agents with Inner Thoughts | Request PDF - ResearchGate, [https://www.researchgate.net/publication/391239681_Proactive_Conversational_Agents_with_Inner_Thoughts](https://www.researchgate.net/publication/391239681_Proactive_Conversational_Agents_with_Inner_Thoughts)
15. awesome-proactive-ai/papers/arxiv/2025-01/proactive-conversational-inner-thoughts.md at main - GitHub, [https://github.com/LowEntropyAI/awesome-proactive-agent/blob/main/papers/arxiv/2025-01/proactive-conversational-inner-thoughts.md](https://github.com/LowEntropyAI/awesome-proactive-agent/blob/main/papers/arxiv/2025-01/proactive-conversational-inner-thoughts.md)
16. Untitled, [https://arxiv.org/abs/2508.18167](https://arxiv.org/abs/2508.18167)
17. AwesomeEverything_GUI-Agents-Paper-List/README.md at main - GitHub, [https://github.com/WeijianQ/AwesomeEverything_GUI-Agents-Paper-List/blob/main/README.md](https://github.com/WeijianQ/AwesomeEverything_GUI-Agents-Paper-List/blob/main/README.md)
18. PROEVENT: An Event-centric Benchmark for Proactive Agents - ACL Anthology, [https://aclanthology.org/2026.findings-emnlp.1472.pdf](https://aclanthology.org/2026.findings-emnlp.1472.pdf)
19. Publications - Stamper, [https://dev.stamper.org/local/staticpage/view.php?page=pubs](https://dev.stamper.org/local/staticpage/view.php?page=pubs)
20. From Heuristics to Analytics: Forecasting Effort and Progress in Online Learning - arXiv, [https://arxiv.org/html/2605.12788v1](https://arxiv.org/html/2605.12788v1)
21. Starting Seatwork Earlier as a Valid Measure of Student Engagement, [https://educationaldatamining.org/EDM2025/proceedings/2025.EDM.long-papers.22/index.html](https://educationaldatamining.org/EDM2025/proceedings/2025.EDM.long-papers.22/index.html)
