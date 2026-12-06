# CHỨNG MINH TOÁN HỌC CHÍNH THỨC CHO MỆNH ĐỀ 5.1 (CHUẨN BÀI BÁO NEURIPS / ICLR)

> **Mục đích:** Tài liệu này thiết lập mô hình xác suất – lý thuyết thông tin chặt chẽ và chứng minh đầy đủ **Định lý 1 (Cận dưới bất khả thi của `/compact`)**, **Bổ đề 1 (Điểm mù đa bước của Vector RAG)** và **Định lý 2 (Tính bất biến theo độ dài phiên & độ bền nhiễu của `PPCM`)** — sẵn sàng chuyển thẳng sang LaTeX cho mục *Theoretical Analysis* & *Appendix A* của bài báo.

---

## 1. Mô Hình Hóa Chính Thức Bài Toán (*Formal Problem Setup*)

Để chứng minh định lý không dựa trên lập luận cảm tính, ta định nghĩa quá trình sinh dữ liệu **Quá trình Chân trời Nhân quả Thưa (*Sparse Causal Horizon Process*)**:

### Định nghĩa 1 (Đồ thị Môi trường & Dòng Ràng buộc Động)
1. **Đồ thị phụ thuộc nhân quả của môi trường:** Cho đồ thị có hướng $\mathcal{G} = (\mathcal{V}, \mathcal{E})$ trên tập thực thể $\mathcal{V}$, trong đó cạnh $(u \to v) \in \mathcal{E}$ biểu thị trạng thái/quy tắc tại $u$ tác động nhân quả lên kết quả hành động tại $v$. Giả sử bậc vào tối đa của mọi nút bị chặn đều bởi hằng số cấu trúc $d \ge 1$:
   $$\max_{v \in \mathcal{V}} |\mathcal{N}_{\text{in}}(v)| \le d$$
   Khi đó, kích thước **nón nhân quả ngược bán kính $H$** quanh bất kỳ nút mục tiêu $j \in \mathcal{V}$ nào bị chặn bởi hằng số độc lập với thời gian:
   $$\big|\mathcal{N}_{\text{in}}^{\le H}(j)\big| \le \sum_{h=0}^{H} d^h \triangleq D_H = O(d^H)$$

2. **Dòng sự kiện ràng buộc theo độ dài phiên $T$:** Trong một phiên làm việc gồm $T$ lượt quan sát $o_{1:T} = (o_1, \dots, o_T)$, môi trường phát sinh $K = \rho T$ ($\rho \in (0, 1]$) **biến cố ràng buộc nguyên tử độc lập** tại các thời điểm $1 \le t_1 < t_2 < \dots < t_K \le T$.
   - Mỗi biến cố thứ $r \in \{1, \dots, K\}$ gắn với một nút $v_r \in \mathcal{V}$ và mang một biến ngẫu nhiên bất biến $Z_r \stackrel{\text{i.i.d.}}{\sim} \text{Uniform}\big(\{0, 1\}^m\big)$ gồm $m \ge 2$ bits thông tin không dư thừa (ví dụ: thông số cấu hình bắt buộc, chữ ký kiểu dữ liệu mới, hoặc điều kiện cấm lúc runtime).
   - Giả sử mỗi nút nhận tối đa một ràng buộc đang có hiệu lực (nếu có cập nhật mới thì thay thế biến cũ tại nút đó, nên tại thời điểm $T$ có $K$ nút khác nhau mang ràng buộc hiệu lực).

3. **Truy vấn kiểm chứng ở lượt $T + 1$:** Tại thời điểm $T + 1$, tác vụ yêu cầu thực thi hành động lên một nút mục tiêu $J \in \mathcal{V}$ sao cho nón nhân quả $\mathcal{N}_{\text{in}}^{\le H}(J)$ chứa ít nhất một nút mang ràng buộc $v_R$ với $R \sim \text{Uniform}\{1, \dots, K\}$. Để hành động thành công không vi phạm ràng buộc ($Y_{T+1} = 1$), bộ giải mã hành động $\widehat{Z}_R$ (chỉ được phép nhìn ngữ cảnh làm việc cấp cho LLM ở lượt $T+1$) phải khôi phục chính xác giá trị của $Z_R$. Xác suất vi phạm ràng buộc được định nghĩa là:
   $$P_{\text{err}}(T) \triangleq \Pr\big(\widehat{Z}_R \neq Z_R\big)$$

---

## 2. Định Lý 1: Cận Dưới Bất Khả Thi Của Nén Lịch Sử Markovian (`/compact`)

### Định nghĩa 2 (Bộ Nén Ngữ cảnh Mù Tương lai Dung lượng $B$)
Một cơ chế quản lý ngữ cảnh được gọi là **Bộ nén mù tương lai dung lượng $B$ bits** (bao gồm `/compact` tóm tắt định kỳ, cửa sổ trượt cố định `Sliding Window`, hoặc trạng thái ẩn kích thước cố định) nếu trước khi biết truy vấn $q_{T+1}$ (tức trước khi biết $J$ và $R$), nó ánh xạ lịch sử $o_{1:T}$ thành trạng thái tóm tắt $C_T = \Phi(o_{1:T})$ thỏa mãn giới hạn entropy Shannon:
$$H(C_T) \le B_{\text{bits}} = c \cdot B_{\text{tokens}}$$
và tại bước $T+1$, quyết định chỉ dựa trên $(C_T, q_{T+1})$, trong đó bản thân câu lệnh ngắn $q_{T+1}$ chỉ chỉ định tên nút mục tiêu $J$ mà không chứa nội dung $Z_R$, nghĩa là $(J, R) \perp\!\!\!\perp Z_{1:K}$ và $I(Z_R ; q_{T+1} \mid R, C_T) = 0$.

---

### Phát biểu Định lý 1 (*Information-Theoretic Lower Bound of Context Compaction*)
Với mọi thuật toán nén $\Phi$ (dù dùng LLM mạnh tùy ý hay hàm nén phi tuyến bất kỳ) có ngân sách tóm tắt $B_{\text{bits}}$ bits cố định, xác suất vi phạm ràng buộc ẩn trên phiên độ dài $T$ bị chặn dưới bởi:

$$P_{\text{err}}^{\text{compact}}(T) \;\ge\; 1 - \frac{1}{m}\left(1 + \frac{B_{\text{bits}}}{\rho T}\right)$$

Hệ quả trực tiếp: Khi $T \to \infty$ với $B_{\text{bits}}$ cố định, $\liminf_{T \to \infty} P_{\text{err}}^{\text{compact}}(T) \ge 1 - \frac{1}{m}$ (ví dụ với $m = 8$ bits thông tin chi tiết cho mỗi ràng buộc, tỷ lệ lỗi tối thiểu vượt quá **$87.5\%$**!).

---

### Chứng minh Định lý 1 (Chi tiết từng bước)

**Bước 1 (Giới hạn tổng lượng thông tin giữ lại được trong $C_T$):**
Do $Z_1, Z_2, \dots, Z_K$ độc lập thống kê từng đôi một, ta có $H(Z_1, \dots, Z_K) = \sum_{r=1}^K H(Z_r)$. Áp dụng đẳng thức thông tin tương hỗ và tính dưới cộng tính của entropy có điều kiện $H(Z_1, \dots, Z_K \mid C_T) \le \sum_{r=1}^K H(Z_r \mid C_T)$:

$$\sum_{r=1}^K I(Z_r ; C_T) = \sum_{r=1}^K \big[H(Z_r) - H(Z_r \mid C_T)\big] \le H(Z_{1:K}) - H(Z_{1:K} \mid C_T) = I(Z_{1:K} ; C_T)$$

Mặt khác, theo định nghĩa thông tin tương hỗ và giả thiết dung lượng của $C_T$:

$$I(Z_{1:K} ; C_T) = H(C_T) - H(C_T \mid Z_{1:K}) \le H(C_T) \le B_{\text{bits}}$$

Suy ra bất đẳng thức nút cổ chai thông tin:

$$\sum_{r=1}^K I(Z_r ; C_T) \le B_{\text{bits}}$$

**Bước 2 (Lượng thông tin trung bình trên ràng buộc bị truy vấn $Z_R$):**
Vì chỉ số ràng buộc cần dùng ở lượt $T+1$ phân phối đều $R \sim \text{Uniform}\{1, \dots, K\}$ và độc lập với quá trình nén $\Phi(o_{1:T})$ diễn ra tại thời điểm $T$, đồng thời $q_{T+1}$ chỉ tiết lộ định danh vị trí mà không mang giá trị $Z_R$, ta có:

$$I(Z_R ; C_T, q_{T+1} \mid R) = \frac{1}{K} \sum_{r=1}^K I(Z_r ; C_T) \le \frac{B_{\text{bits}}}{K} = \frac{B_{\text{bits}}}{\rho T}$$

Từ đó suy ra entropy có điều kiện còn lại (độ bất định không thể khử của $Z_R$ ngay cả với bộ giải mã Bayes tối ưu nhất):

$$H(Z_R \mid C_T, q_{T+1}, R) = H(Z_R \mid R) - I(Z_R ; C_T, q_{T+1} \mid R) \ge m - \frac{B_{\text{bits}}}{\rho T}$$

**Bước 3 (Áp dụng Bất đẳng thức Fano):**
Biến $Z_R$ nhận giá trị trên tập hữu hạn $|\mathcal{Z}| = 2^m$. Theo **Bất đẳng thức Fano** cho bất kỳ hàm ước lượng $\widehat{Z}_R = g(C_T, q_{T+1})$ nào với xác suất sai $P_{\text{err}} = \Pr(\widehat{Z}_R \neq Z_R)$:

$$H_2(P_{\text{err}}) + P_{\text{err}} \cdot \log_2(|\mathcal{Z}| - 1) \ge H(Z_R \mid C_T, q_{T+1}, R)$$

Sử dụng hai đánh giá chuẩn $H_2(P_{\text{err}}) \le 1$ (entropy nhị phân tối đa bằng $1$ bit) và $\log_2(2^m - 1) < m$:

$$1 + m \cdot P_{\text{err}}^{\text{compact}}(T) \ge m - \frac{B_{\text{bits}}}{\rho T}$$

Chuyển vế và chia cả hai vế cho $m > 0$, ta thu được điều phải chứng minh:

$$P_{\text{err}}^{\text{compact}}(T) \ge 1 - \frac{1}{m}\left(1 + \frac{B_{\text{bits}}}{\rho T}\right) \qquad \blacksquare$$

---

## 3. Bổ Đề 1: Tại Sao Vector RAG Phẳng Cũng Thất Bại Ở Phụ Thuộc Đa Bước ($H \ge 2$)

Reviewer thường hỏi tiếp: *"Nếu không `/compact` mà lưu hết vào Vector DB rồi dùng câu hỏi $q_{T+1}$ truy vấn Top-$k$ thì sao?"* Bổ đề sau khóa chặt câu hỏi đó:

### Phát biểu & Chứng minh Bổ đề 1 (*Multi-Hop Orthogonal Blindness of Flat RAG*)
Giả sử truy vấn $q_{T+1}$ chỉ đề cập tới thực thể mục tiêu $J$, trong khi ràng buộc trọng yếu $Z_R$ nằm tại thực thể tổ tiên $v_R$ cách $J$ khoảng cách đồ thị $\text{dist}_{\mathcal{G}}(v_R \to J) \ge 2$ và không chia sẻ từ vựng/ngữ nghĩa bề mặt với $J$ (tức vector nhúng $e(q_{T+1})$ độc lập thống kê với $e(o_{t_R})$ trong không gian nhúng đẳng hướng cùng với $K - 1$ mảnh ký ức khác). Khi đó, với ngân sách truy xuất cố định $k$ mảnh ($k < K$):

$$P_{\text{err}}^{\text{RAG}}(T) \;\ge\; \left(1 - \frac{k}{\rho T}\right)\left(1 - \frac{1}{2^m}\right) = 1 - \frac{1}{2^m} - O\!\left(\frac{k}{T}\right)$$

*Chứng minh ngắn:* Vì $e(o_{t_R})$ phân phối đối xứng hoán vị (*exchangeable*) với $K - 1$ mảnh không liên quan đối với phép đo $\cos(e(q_{T+1}), \cdot)$, xác suất mảnh $t_R$ lọt vào Top-$k$ đúng bằng $\frac{k}{K} = \frac{k}{\rho T}$. Khi trượt khỏi Top-$k$ (xác suất $1 - \frac{k}{\rho T}$), bộ giải mã không có thông tin nào về $Z_R \sim \text{Uniform}(\{0,1\}^m)$ nên đoán sai với xác suất ít nhất $1 - 2^{-m}$. $\blacksquare$

---

## 4. Định Lý 2: Tính Bất Biến Theo Độ Dài Phiên & Độ Bền Nhiễu Của `PPCM`

### Phát biểu Định lý 2 (*Horizon-Invariant Achievability under Imperfect Graph Construction*)
Xét hệ thống `PPCM` gồm Kho lạnh Tầng 1 lưu nguyên vẹn $o_{1:T}$ trên đĩa và Đồ thị Nhân quả Tầng 2 bán kính cuộn $H$, trong đó:
- Mỗi cạnh phụ thuộc thật trong $\mathcal{E}$ có thể bị bỏ sót độc lập lúc trích xuất với xác suất nhiễu tối đa $\varepsilon_{\text{edge}} \in [0, 1)$.
- Bộ chấm điểm phản thực tế `Graph-JEPA` xếp hạng sai thứ tự ưu tiên bên trong nón cục bộ với xác suất tối đa $\varepsilon_{\text{rank}} \in [0, 1)$.

Khi đó, chỉ với ngân sách ngữ cảnh bơm vào đuôi prompt cố định **$B_{\text{ppcm}} = D_H \cdot m = O(d^H m)$ bits (hoàn toàn không phụ thuộc $T$)**, xác suất lỗi của `PPCM` với **mọi $T \ge 1$** thỏa mãn:

$$P_{\text{err}}^{\text{PPCM}}(T) \;\le\; H \cdot \varepsilon_{\text{edge}} + \varepsilon_{\text{rank}}$$

Đặc biệt, khi khung xương phụ thuộc lấy từ trình phân tích tất định như AST ($\varepsilon_{\text{edge}} = 0$), sai số bị chặn hoàn toàn bởi hằng số $\varepsilon_{\text{rank}}$ bất kể phiên kéo dài $T \to \infty$.

### Chứng minh Định lý 2
Đường đi nhân quả ngắn nhất từ nút mang ràng buộc $v_R$ tới nút mục tiêu $J$ trên $\mathcal{G}$ gồm $h \le H$ cạnh liên tiếp $e_1, \dots, e_h$. Theo bất đẳng thức hợp (*Union Bound*), xác suất có ít nhất một cạnh trên đường đi này bị rớt khi trích xuất đồ thị tối đa là $h \cdot \varepsilon_{\text{edge}} \le H \cdot \varepsilon_{\text{edge}}$.
Khi toàn bộ $h$ cạnh đều hiện diện (xác suất $\ge 1 - H\varepsilon_{\text{edge}}$), nút $v_R$ nằm trong tập ứng viên nón nhân quả $\widehat{\mathcal{N}}_{\text{in}}^{\le H}(J)$ có kích thước tối đa $D_H$. Vì ngân sách bơm ngữ cảnh $B_{\text{ppcm}} = D_H \cdot m$ đủ chứa toàn bộ các mảnh ký ức gắn với nón cục bộ (trừ biến cố xếp hạng lỗi có xác suất $\le \varepsilon_{\text{rank}}$), mảnh nguyên văn $Z_R$ được lấy chính xác qua con trỏ `source_turn_id` từ Kho lạnh Tầng 1 mà không chịu suy hao nén. Áp dụng Union Bound lần hai cho ta $P_{\text{err}}^{\text{PPCM}}(T) \le H \varepsilon_{\text{edge}} + \varepsilon_{\text{rank}}$, không chứa biến $T$. $\blacksquare$

---

## 5. Tổng Hợp Ý Nghĩa Của Bộ Định Lý Trong Bài Báo

| Phương pháp | Ngân sách Prompt mỗi lượt | Cận sai số theo chiều dài phiên $T$ | Hành vi tiệm cận khi $T \to \infty$ |
| :--- | :---: | :---: | :--- |
| **`/compact` (Markovian Summary)** | $O(B)$ (nhưng phá KV-Cache) | $\ge 1 - \frac{1}{m} - O(B/T)$ | **Sụp đổ thông tin** (hội tụ về đoán mò). |
| **Flat Vector RAG (`Top-k`)** | $O(k \cdot m)$ | $\ge 1 - 2^{-m} - O(k/T)$ *(với $H \ge 2$)* | **Mù dây chuyền đa bước** (trôi về `100%` lỗi khi $T$ lớn). |
| **`PPCM` (Cold Log + Pre-Play)** | **$O(d^H m)$ cố định** (giữ `100%` KV-Cache) | **$\le H \varepsilon_{\text{edge}} + \varepsilon_{\text{rank}}$** | **Đường phẳng bất biến theo $T$!** |
