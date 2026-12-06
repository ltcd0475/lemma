"""Course-level Project suggestion, chapter-aligned Milestone mapping, and Stage 3 Project Studio service."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
import uuid
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from application.discipline_profiler import (
    DISCIPLINE_CATEGORIES,
    HUMANITIES_SOCIAL_ECON_GROUP,
    STEM_GROUP,
    DisciplineProfiler,
    build_pedagogy_adapter_for_category,
    infer_no_project_reason_code,
    localize_no_project_reason,
)
from application.exceptions import ResourceNotFoundError, ValidationError
from application.syllabus_merger import CourseSyllabusBuilder
from core.evidence_guard import (
    evaluate_misconception_evidence,
    is_uncertainty_reply,
    normalize_evidence_text,
    persist_verified_misconception,
    verify_literal_evidence,
)
from core.extension_contracts import (
    BuildingBlockSourceSurface,
    ChapterProjectLink,
    ConceptReadinessStatus,
    CourseProjectState,
    CriterionReviewResult,
    CriterionVerdictStatus,
    DeliverableCitation,
    DisciplineCategory,
    MilestoneConceptBadge,
    MilestoneTemplateKind,
    ProjectBuildingBlock,
    ProjectBuildingBlockKind,
    ProjectDeliverable,
    ProjectDifficulty,
    ProjectMilestone,
    ProjectMilestoneStatus,
    ProjectSelectionMode,
    ProjectStudioWorkspace,
    ProjectSubmissionRevision,
    ProjectSuggestion,
)
from core.i18n import has_vietnamese_diacritics, normalize_lang, tr


_DIFFICULTY_LEVELS: Tuple[ProjectDifficulty, ProjectDifficulty, ProjectDifficulty] = (
    "starter",
    "intermediate",
    "advanced",
)

_ALLOWED_BUILDING_BLOCK_KINDS = frozenset({"formula", "diagram", "excerpt", "note", "figure"})
_ALLOWED_BUILDING_BLOCK_SURFACES = frozenset({"tutor", "scratchpad", "reader", "project"})

_DISCIPLINE_SUGGESTION_TEMPLATES: Dict[str, List[Dict[str, Any]]] = {
    "computer_science": [
        {
            "title_vi": "Xây dựng Module Thực thi & Kiểm thử: {topic}",
            "title_en": "Build & Test Core Execution Module: {topic}",
            "summary_vi": "Triển khai lõi thuật toán từ {course_title}, kèm bộ unit test và bảng đo độ phức tạp.",
            "summary_en": "Implement core algorithms from {course_title}, complete with unit tests and complexity benchmarks.",
            "project_type": "Software Prototype",
            "project_type_vi": "Nguyên mẫu phần mềm",
            "project_type_en": "Software Prototype",
            "deliverables_vi": ["Mã nguồn module cốt lõi", "Bộ test kiểm chứng edge-case", "Sơ đồ kiến trúc dữ liệu"],
            "deliverables_en": ["Core module implementation", "Edge-case verification test suite", "Data architecture diagram"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Benchmark & Trực quan hóa Luồng Xử lý: {topic}",
            "title_en": "Benchmark & Visualize Processing Pipelines: {topic}",
            "summary_vi": "So sánh hiệu năng nhiều cấu trúc/thuật toán trên dữ liệu thực nghiệm của {course_title}.",
            "summary_en": "Compare performance across data structures and algorithms using empirical datasets from {course_title}.",
            "project_type": "Algorithmic Benchmark",
            "project_type_vi": "Đo kiểm thuật toán",
            "project_type_en": "Algorithmic Benchmark",
            "deliverables_vi": ["Notebook thực nghiệm & benchmark", "Biểu đồ so sánh thời gian/bộ nhớ", "Báo cáo phân tích đánh đổi"],
            "deliverables_en": ["Experiment & benchmark notebook", "Time/memory comparison charts", "Tradeoff analysis report"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Hệ thống Mini End-to-End Ứng dụng {topic}",
            "title_en": "Mini End-to-End System Applying {topic}",
            "summary_vi": "Tích hợp toàn bộ pipeline từ chương đầu đến chương cuối thành sản phẩm chạy thực tế.",
            "summary_en": "Integrate the complete pipeline from the opening to final chapters into a working end-to-end prototype.",
            "project_type": "Interactive ML/Systems Lab",
            "project_type_vi": "Phòng lab Hệ thống/ML tương tác",
            "project_type_en": "Interactive ML/Systems Lab",
            "deliverables_vi": ["Ứng dụng/Pipeline hoàn chỉnh", "Sơ đồ luồng hệ thống", "Tài liệu thiết kế & kiểm thử"],
            "deliverables_en": ["Complete application/pipeline", "System flow diagram", "Design & testing specification"],
            "estimated_minutes": 240,
        },
    ],
    "stem_theoretical": [
        {
            "title_vi": "Bộ Chứng minh & Kiểm nghiệm Biểu tượng: {topic}",
            "title_en": "Symbolic Proofs & Counterexample Compendium: {topic}",
            "summary_vi": "Hệ thống hóa các định lý trọng tâm của {course_title} kèm kiểm chứng số và phản ví dụ.",
            "summary_en": "Systematize core theorems from {course_title} with symbolic checks and counterexamples.",
            "project_type": "Mathematical Modeling & Proof",
            "project_type_vi": "Mô hình hóa & Chứng minh Toán học",
            "project_type_en": "Mathematical Modeling & Proof",
            "deliverables_vi": ["Sổ tay chứng minh từng bước", "Bảng kiểm tra phản ví dụ & điều kiện biên", "Notebook kiểm nghiệm SymPy"],
            "deliverables_en": ["Step-by-step proof notebook", "Boundary condition & counterexample table", "SymPy verification script"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Mô hình Hóa & Khảo sát Nhạy Tham số: {topic}",
            "title_en": "Mathematical Modeling & Sensitivity Explorer: {topic}",
            "summary_vi": "Xây dựng mô hình toán học trực quan hóa nghiệm và sự hội tụ qua các chương.",
            "summary_en": "Build a mathematical model visualizing solutions and convergence across course chapters.",
            "project_type": "Interactive Visual Explorer",
            "project_type_vi": "Khảo sát trực quan tương tác",
            "project_type_en": "Interactive Visual Explorer",
            "deliverables_vi": ["Mô phỏng tham số tương tác", "Đồ thị khảo sát nghiệm & ổn định", "Báo cáo phân tích toán học"],
            "deliverables_en": ["Interactive parameter simulation", "Solution & stability plots", "Mathematical analysis report"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Nghiên cứu Chuyên đề Liên chương: {topic}",
            "title_en": "Cross-Chapter Theoretical Monograph: {topic}",
            "summary_vi": "Kết nối khung lý thuyết nền tảng tới một bài toán mở rộng tổng hợp của {course_title}.",
            "summary_en": "Connect foundational theory to an extended integrative problem across {course_title}.",
            "project_type": "Numerical Experiment",
            "project_type_vi": "Thực nghiệm số & Lý thuyết",
            "project_type_en": "Numerical Experiment",
            "deliverables_vi": ["Bài luận mô hình hóa", "Mô phỏng số đối chiếu lý thuyết", "Phụ lục dẫn xuất chi tiết"],
            "deliverables_en": ["Modeling monograph", "Numerical validation vs. theory", "Detailed derivation appendix"],
            "estimated_minutes": 220,
        },
    ],
    "engineering_applied": [
        {
            "title_vi": "Thiết kế Sơ đồ Khối & Tính chọn Thông số: {topic}",
            "title_en": "Block Diagram & Parameter Sizing Design: {topic}",
            "summary_vi": "Áp dụng công thức thiết kế từ {course_title} để tính chọn thông số kỹ thuật chuẩn xác.",
            "summary_en": "Apply engineering formulas from {course_title} to size and validate technical parameters.",
            "project_type": "System Design & Simulation",
            "project_type_vi": "Thiết kế & Mô phỏng Hệ thống",
            "project_type_en": "System Design & Simulation",
            "deliverables_vi": ["Sơ đồ khối hệ thống", "Bảng tính chọn thông số & sai số", "Báo cáo kiểm tra điều kiện biên"],
            "deliverables_en": ["System block diagram", "Parameter sizing & tolerance sheet", "Boundary condition check report"],
            "estimated_minutes": 100,
        },
        {
            "title_vi": "Mô phỏng Đáp ứng Động & Điều chỉnh Tham số: {topic}",
            "title_en": "Dynamic Response Simulation & Tuning: {topic}",
            "summary_vi": "Khảo sát đáp ứng hệ thống dưới các chế độ tải/nhiễu khác nhau theo từng chương.",
            "summary_en": "Analyze system response under varying load and disturbance regimes across chapters.",
            "project_type": "Control/Signal Prototype",
            "project_type_vi": "Nguyên mẫu Điều khiển / Tín hiệu",
            "project_type_en": "Control/Signal Prototype",
            "deliverables_vi": ["Kịch bản mô phỏng đáp ứng", "Đồ thị phân tích ổn định", "Nhật ký tinh chỉnh thông số"],
            "deliverables_en": ["Response simulation scenarios", "Stability analysis plots", "Parameter tuning log"],
            "estimated_minutes": 160,
        },
        {
            "title_vi": "Nguyên mẫu Kỹ thuật & Phân tích Đánh đổi: {topic}",
            "title_en": "Engineering Prototype & Tradeoff Matrix: {topic}",
            "summary_vi": "Thiết kế giải pháp kỹ thuật hoàn chỉnh cân bằng hiệu năng, chi phí và độ tin cậy.",
            "summary_en": "Architect a complete engineering solution balancing performance, cost, and reliability.",
            "project_type": "Engineering Tradeoff Analysis",
            "project_type_vi": "Phân tích đánh đổi kỹ thuật",
            "project_type_en": "Engineering Tradeoff Analysis",
            "deliverables_vi": ["Hồ sơ thiết kế kỹ thuật", "Mô phỏng tổng hợp", "Ma trận đánh đổi phương án"],
            "deliverables_en": ["Technical design dossier", "Integrated simulation", "Design tradeoff matrix"],
            "estimated_minutes": 240,
        },
    ],
    "humanities_law": [
        {
            "title_vi": "Hồ sơ Phân tích Án lệ & Đối chiếu Điều luật: {topic}",
            "title_en": "Case Precedent & Statutory Cross-Reference Dossier: {topic}",
            "summary_vi": "Xây dựng bản đồ lập luận pháp lý/học thuyết và đối chiếu nguồn trích dẫn gốc của {course_title}.",
            "summary_en": "Construct a legal/doctrinal argument map grounded in primary sources and statutes from {course_title}.",
            "project_type": "Comparative Case & Precedent Memo",
            "project_type_vi": "Hồ sơ đối chiếu Án lệ & Học thuyết",
            "project_type_en": "Comparative Case & Precedent Memo",
            "deliverables_vi": ["Sơ đồ lập luận & nguồn trích dẫn", "Bảng đối chiếu quan điểm/án lệ", "Tình huống phản biện giả định"],
            "deliverables_en": ["Argument map & primary citations", "Comparative precedent/doctrine table", "Hypothetical counter-argument brief"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Bản Ghi nhớ Tranh tụng / Phản biện Đa chiều: {topic}",
            "title_en": "Multi-Perspective Legal & Dialectical Brief: {topic}",
            "summary_vi": "Phân tích một tình huống phức tạp dưới góc độ nguyên đơn, bị đơn và hội đồng xét xử/học giả.",
            "summary_en": "Analyze a complex case from plaintiff, defendant, and adjudicator/scholar perspectives.",
            "project_type": "Structured Argument Synthesis",
            "project_type_vi": "Tổng hợp lập luận có cấu trúc",
            "project_type_en": "Structured Argument Synthesis",
            "deliverables_vi": ["Cây lập luận đa chiều", "Trích lục điều khoản/tài liệu gốc", "Báo cáo tổng hợp phản biện"],
            "deliverables_en": ["Multi-perspective argument tree", "Primary statute/source excerpts", "Synthesis & rebuttal memorandum"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Chuyên luận Phê bình & Khuyến nghị Chính sách: {topic}",
            "title_en": "Critical Commentary & Reform Proposal: {topic}",
            "summary_vi": "Tổng hợp khung lý thuyết liên chương để đánh giá thực tiễn áp dụng và đề xuất cải cách.",
            "summary_en": "Synthesize cross-chapter doctrine to evaluate practical enforcement and propose reforms.",
            "project_type": "Policy/Textual Critique",
            "project_type_vi": "Phê bình văn bản & Chính sách",
            "project_type_en": "Policy/Textual Critique",
            "deliverables_vi": ["Chuyên luận phân tích chuyên sâu", "Ma trận tiêu chí so sánh", "Phụ lục trích dẫn đối chiếu"],
            "deliverables_en": ["In-depth analytical essay", "Comparative criteria matrix", "Cross-referenced citation appendix"],
            "estimated_minutes": 210,
        },
    ],
    "social_sciences": [
        {
            "title_vi": "Bản đồ Khung Lý thuyết & Giả thuyết Nghiên cứu: {topic}",
            "title_en": "Theoretical Framework & Research Hypothesis Map: {topic}",
            "summary_vi": "Hệ thống hóa các biến số xã hội, cơ chế nhân quả và tình huống phản biện từ {course_title}.",
            "summary_en": "Map social variables, causal mechanisms, and counter-arguments drawn from {course_title}.",
            "project_type": "Structured Argument Synthesis",
            "project_type_vi": "Tổng hợp lập luận nghiên cứu",
            "project_type_en": "Structured Argument Synthesis",
            "deliverables_vi": ["Sơ đồ cơ chế nhân quả", "Bảng đối chiếu trường phái nghiên cứu", "Đề cương giả thuyết"],
            "deliverables_en": ["Causal mechanism diagram", "Research school comparison table", "Hypothesis specification brief"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Nghiên cứu Tình huống So sánh (Comparative Case Study): {topic}",
            "title_en": "Comparative Institutional Case Study: {topic}",
            "summary_vi": "So sánh hai bối cảnh xã hội/thể chế bằng bộ tiêu chí rút ra từ từng chương học.",
            "summary_en": "Contrast two social or institutional contexts using criteria derived across course chapters.",
            "project_type": "Comparative Case & Precedent Memo",
            "project_type_vi": "Nghiên cứu tình huống so sánh",
            "project_type_en": "Comparative Case & Precedent Memo",
            "deliverables_vi": ["Ma trận so sánh hai bối cảnh", "Trích dẫn nghiên cứu đối chiếu", "Phân tích phản biện giới hạn"],
            "deliverables_en": ["Dual-context comparison matrix", "Supporting literature citations", "Scope & limitations critique"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Báo cáo Phân tích Chính sách Công & Tác động Xã hội: {topic}",
            "title_en": "Public Policy & Social Impact Analysis: {topic}",
            "summary_vi": "Thiết kế đề xuất can thiệp dựa trên bằng chứng thực nghiệm và phản biện các rủi ro ngoại ý.",
            "summary_en": "Design an evidence-grounded policy intervention while evaluating unintended social risks.",
            "project_type": "Policy/Textual Critique",
            "project_type_vi": "Đánh giá chính sách & Tác động",
            "project_type_en": "Policy/Textual Critique",
            "deliverables_vi": ["Báo cáo chính sách hoàn chỉnh", "Sơ đồ các bên liên quan", "Phân tích phản biện rủi ro"],
            "deliverables_en": ["Full policy analysis report", "Stakeholder ecosystem map", "Risk & counter-argument review"],
            "estimated_minutes": 210,
        },
    ],
    "economics_finance": [
        {
            "title_vi": "Bản tin Phân tích Chính sách & Cân bằng Thị trường: {topic}",
            "title_en": "Policy Transmission & Market Equilibrium Brief: {topic}",
            "summary_vi": "Kết hợp sơ đồ truyền dẫn chính sách, trích dẫn số liệu và mô hình cung-cầu của {course_title}.",
            "summary_en": "Combine policy transmission diagrams, empirical citations, and supply-demand models from {course_title}.",
            "project_type": "Policy Impact Brief",
            "project_type_vi": "Bản tin tác động chính sách",
            "project_type_en": "Policy Impact Brief",
            "deliverables_vi": ["Sơ đồ kênh truyền dẫn chính sách", "Bảng kịch bản tác động vĩ mô/vi mô", "Phân tích phản biện giả định"],
            "deliverables_en": ["Policy transmission channel diagram", "Macro/micro scenario table", "Assumption sensitivity critique"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Case Study Định giá / Kinh tế lượng Thực chứng: {topic}",
            "title_en": "Empirical Econometrics / Valuation Case Study: {topic}",
            "summary_vi": "Phân tích bộ chỉ số thực tế và đối chiếu mô hình lý thuyết qua từng chương.",
            "summary_en": "Evaluate real-world indicators against theoretical models across course chapters.",
            "project_type": "Empirical Market Case Study",
            "project_type_vi": "Tình huống thị trường thực chứng",
            "project_type_en": "Empirical Market Case Study",
            "deliverables_vi": ["Bộ dữ liệu & bảng tính định lượng", "Biểu đồ độ nhạy biến số", "Báo cáo kết luận đầu tư/chính sách"],
            "deliverables_en": ["Quantitative dataset & worksheet", "Variable sensitivity charts", "Investment/policy conclusion memo"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Mô hình So sánh Chiến lược Tài chính / Kinh tế Vĩ mô: {topic}",
            "title_en": "Comparative Financial / Macroeconomic Strategy Model: {topic}",
            "summary_vi": "Đánh giá đa kịch bản rủi ro và phản biện đánh đổi chính sách trên toàn môn học.",
            "summary_en": "Assess multi-scenario risk and policy tradeoffs spanning the entire course.",
            "project_type": "Comparative Valuation Model",
            "project_type_vi": "Mô hình định giá & Kịch bản",
            "project_type_en": "Comparative Valuation Model",
            "deliverables_vi": ["Mô hình định giá/dự báo tổng hợp", "Ma trận so sánh kịch bản", "Báo cáo khuyến nghị điều hành"],
            "deliverables_en": ["Integrated valuation/forecast model", "Scenario comparison matrix", "Executive recommendation report"],
            "estimated_minutes": 220,
        },
    ],
    "natural_sciences": [
        {
            "title_vi": "Sơ đồ Cơ chế & Kiểm chứng Thực nghiệm: {topic}",
            "title_en": "Mechanism Atlas & Experimental Verification: {topic}",
            "summary_vi": "Tổng hợp cơ chế phản ứng/quá trình tự nhiên trong {course_title} kèm bảng dữ liệu đối chứng.",
            "summary_en": "Synthesize reaction/natural mechanisms from {course_title} alongside control data tables.",
            "project_type": "Mechanism & Pathway Atlas",
            "project_type_vi": "Bản đồ cơ chế & Thực nghiệm",
            "project_type_en": "Mechanism & Pathway Atlas",
            "deliverables_vi": ["Sơ đồ cơ chế đa bước", "Bảng tính định lượng thực nghiệm", "Ghi chú sai số & điều kiện chuẩn"],
            "deliverables_en": ["Multi-step mechanism diagram", "Quantitative experiment sheet", "Error & standard-condition notes"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Phân tích Dữ liệu Hiện tượng Tự nhiên: {topic}",
            "title_en": "Natural Phenomena Data Analysis: {topic}",
            "summary_vi": "Xử lý chuỗi số liệu quan sát và đối chiếu với quy luật lý thuyết qua các chương.",
            "summary_en": "Process observational data series and reconcile findings with theoretical laws across chapters.",
            "project_type": "Data Analysis Report",
            "project_type_vi": "Báo cáo phân tích dữ liệu",
            "project_type_en": "Data Analysis Report",
            "deliverables_vi": ["Bảng dữ liệu xử lý", "Đồ thị khớp đường cong", "Báo cáo giải thích hiện tượng"],
            "deliverables_en": ["Processed data table", "Curve-fitting plots", "Phenomenon explanation report"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Thiết kế Đề án Thí nghiệm Tổng hợp: {topic}",
            "title_en": "Comprehensive Experimental Protocol Design: {topic}",
            "summary_vi": "Thiết kế quy trình kiểm chứng giả thuyết khoa học với nhóm đối chứng và phân tích kết quả.",
            "summary_en": "Design a controlled scientific hypothesis-testing protocol with structured outcome analysis.",
            "project_type": "Experimental/Clinical Case Study",
            "project_type_vi": "Đề án thí nghiệm đối chứng",
            "project_type_en": "Experimental/Clinical Case Study",
            "deliverables_vi": ["Quy trình thí nghiệm chuẩn", "Sơ đồ biến số & đối chứng", "Báo cáo tổng kết khoa học"],
            "deliverables_en": ["Standardized experiment protocol", "Variables & controls diagram", "Scientific summary report"],
            "estimated_minutes": 210,
        },
    ],
    "medicine_biology": [
        {
            "title_vi": "Bản đồ Con đường Sinh học / Cơ chế Bệnh sinh: {topic}",
            "title_en": "Biological Pathway & Pathogenesis Atlas: {topic}",
            "summary_vi": "Hệ thống hóa cơ chế phân tử/sinh lý trong {course_title} qua sơ đồ tầng tương tác.",
            "summary_en": "Systematize molecular and physiological pathways in {course_title} via layered interaction maps.",
            "project_type": "Mechanism & Pathway Atlas",
            "project_type_vi": "Bản đồ con đường sinh học",
            "project_type_en": "Mechanism & Pathway Atlas",
            "deliverables_vi": ["Sơ đồ cơ chế sinh học/bệnh sinh", "Bảng đối chiếu dấu hiệu & chỉ số", "Tóm tắt điểm can thiệp"],
            "deliverables_en": ["Pathway/pathogenesis diagram", "Biomarker & clinical sign table", "Intervention targets summary"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Phân tích Ca Lâm sàng & Chẩn đoán Phân biệt: {topic}",
            "title_en": "Clinical Case & Differential Diagnosis Workup: {topic}",
            "summary_vi": "Vận dụng kiến thức từng chương để lập luận chẩn đoán và loại trừ nguyên nhân.",
            "summary_en": "Apply chapter concepts to reason through differential diagnosis and rule-out criteria.",
            "project_type": "Experimental/Clinical Case Study",
            "project_type_vi": "Nghiên cứu ca lâm sàng",
            "project_type_en": "Experimental/Clinical Case Study",
            "deliverables_vi": ["Cây quyết định chẩn đoán phân biệt", "Bảng dữ liệu xét nghiệm/sinh hiệu", "Biện luận hướng xử trí"],
            "deliverables_en": ["Differential diagnosis decision tree", "Lab & vitals panel table", "Management rationale"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Tổng quan Bằng chứng & Phác đồ Điều trị: {topic}",
            "title_en": "Evidence Review & Therapeutic Protocol Matrix: {topic}",
            "summary_vi": "Đối chiếu cơ chế tác dụng, chống chỉ định và nghiên cứu bằng chứng trên toàn môn học.",
            "summary_en": "Cross-examine mechanisms of action, contraindications, and clinical evidence across the course.",
            "project_type": "Data Analysis Report",
            "project_type_vi": "Tổng quan bằng chứng lâm sàng",
            "project_type_en": "Data Analysis Report",
            "deliverables_vi": ["Báo cáo tổng quan bằng chứng", "Ma trận so sánh phác đồ", "Sơ đồ theo dõi đáp ứng"],
            "deliverables_en": ["Evidence synthesis report", "Regimen comparison matrix", "Response monitoring flowchart"],
            "estimated_minutes": 210,
        },
    ],
    "general": [
        {
            "title_vi": "Sơ đồ Tổng hợp Tri thức Liên chương: {topic}",
            "title_en": "Cross-Chapter Knowledge Synthesis Map: {topic}",
            "summary_vi": "Kết nối các khái niệm cốt lõi của {course_title} thành một bản đồ tư duy có cấu trúc.",
            "summary_en": "Connect core concepts of {course_title} into a structured cross-chapter synthesis map.",
            "project_type": "Applied Concept Synthesis",
            "project_type_vi": "Tổng hợp khái niệm ứng dụng",
            "project_type_en": "Applied Concept Synthesis",
            "deliverables_vi": ["Sơ đồ hệ thống khái niệm", "Bảng ví dụ ứng dụng từng chương", "Tóm tắt bài học rút ra"],
            "deliverables_en": ["Concept systems diagram", "Per-chapter applied examples table", "Key takeaways summary"],
            "estimated_minutes": 75,
        },
        {
            "title_vi": "Hồ sơ Nghiên cứu Tình huống Thực tiễn: {topic}",
            "title_en": "Applied Practical Case Study Dossier: {topic}",
            "summary_vi": "Áp dụng kiến thức của {course_title} để phân tích một tình huống thực tế đa chiều.",
            "summary_en": "Apply {course_title} frameworks to analyze a multi-faceted real-world case study.",
            "project_type": "Structured Case Brief",
            "project_type_vi": "Hồ sơ tình huống có cấu trúc",
            "project_type_en": "Structured Case Brief",
            "deliverables_vi": ["Báo cáo phân tích tình huống", "Bảng tiêu chí đánh giá", "Sơ đồ đề xuất giải pháp"],
            "deliverables_en": ["Case analysis report", "Evaluation rubric matrix", "Proposed solution diagram"],
            "estimated_minutes": 120,
        },
        {
            "title_vi": "Đồ án Tổng kết Ứng dụng Toàn môn: {topic}",
            "title_en": "Full-Course Guided Mini-Capstone: {topic}",
            "summary_vi": "Tổng hợp thành phẩm hoàn chỉnh xâu chuỗi toàn bộ các chương trong {course_title}.",
            "summary_en": "Deliver an integrated capstone artifact threading together every chapter in {course_title}.",
            "project_type": "Guided Mini-Capstone",
            "project_type_vi": "Đồ án tổng kết có hướng dẫn",
            "project_type_en": "Guided Mini-Capstone",
            "deliverables_vi": ["Sản phẩm tổng kết hoàn chỉnh", "Tài liệu thuyết minh", "Checklist tự đánh giá"],
            "deliverables_en": ["Complete capstone deliverable", "Explanatory documentation", "Self-assessment checklist"],
            "estimated_minutes": 180,
        },
    ],
}

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "into", "that", "this", "using", "across",
    "your", "clearly", "connect", "core", "concepts", "provide", "evidence",
    "reasoning", "aligned", "discipline", "apply", "knowledge", "study", "chapter",
    "của", "và", "cho", "với", "từ", "trong", "theo", "các", "một", "những",
    "liên", "kết", "rõ", "khái", "niệm", "trọng", "tâm", "minh", "chứng", "lập",
    "luận", "phù", "hợp", "đặc", "thù", "ngành", "học", "chương", "mục",
})

_SPOILER_PHRASE_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:đáp án(?: đúng)? là|kết quả(?: đúng)? là|công thức đúng là|do đó ta có)\s*[:：]?[^.!?\n]*", re.IGNORECASE),
    re.compile(r"(?:the(?: correct)? answer is|the solution is|the correct formula is|therefore it equals)\s*[:：]?[^.!?\n]*", re.IGNORECASE),
)

_PROSE_WORDS_2 = frozenset({
    "am", "an", "as", "at", "be", "by", "do", "go", "he", "if", "in", "is",
    "it", "me", "my", "no", "of", "on", "or", "so", "to", "up", "us", "we",
    "bị", "cả", "có", "đi", "đã", "để", "đó", "họ", "là", "mà", "nó", "ở",
    "ra", "sẽ", "ta", "từ", "và", "về", "vì",
})

_MATH_NAMES = frozenset({
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "log", "ln", "exp", "sqrt", "abs", "det", "grad",
    "lim", "max", "min", "sum", "prod", "mod", "gcd", "lcm", "inf", "sup",
    "arg", "sgn", "dim", "ker", "rank", "tr", "diag", "vec", "span",
    "alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta",
    "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi", "rho",
    "sigma", "tau", "upsilon", "phi", "chi", "psi", "omega",
    "infty", "partial", "nabla", "forall", "exists",
})



class ProjectStudioService:
    """Implements Stage 2 course-level Project suggestions, chapter Milestones, auto-tick, & freeze."""

    def __init__(
        self,
        graph_store: Any,
        vector_store: Any = None,
        profiler: Optional[DisciplineProfiler] = None,
        llm_service: Any = None,
    ):
        self.graph_store = graph_store
        self.vector_store = vector_store
        self.profiler = profiler or DisciplineProfiler(llm_service=llm_service)
        self.llm_service = llm_service
        self._suggestion_archive: Dict[Tuple[str, str], Dict[str, ProjectSuggestion]] = {}

    def _archive_suggestions(
        self,
        course_id: str,
        user_id: str,
        suggestions: List[ProjectSuggestion],
    ) -> None:
        if not suggestions:
            return
        bucket = self._suggestion_archive.setdefault((course_id, user_id), {})
        serialized: List[Dict[str, Any]] = []
        for item in suggestions:
            if item.suggestion_id:
                bucket[item.suggestion_id] = item
                serialized.append(item.model_dump())
        if serialized and hasattr(self.graph_store, "record_course_project_suggestions"):
            try:
                self.graph_store.record_course_project_suggestions(course_id, serialized, user_id=user_id)
            except Exception:
                pass

    def _lookup_archived_suggestion(
        self,
        course_id: str,
        user_id: str,
        suggestion_id: str,
    ) -> Optional[ProjectSuggestion]:
        clean_sid = str(suggestion_id or "").strip()
        if not clean_sid:
            return None
        mem_hit = self._suggestion_archive.get((course_id, user_id), {}).get(clean_sid)
        if mem_hit is not None:
            return mem_hit
        if hasattr(self.graph_store, "get_course_project_suggestions_archive"):
            try:
                raw_arch = self.graph_store.get_course_project_suggestions_archive(course_id, user_id=user_id) or {}
                raw_item = raw_arch.get(clean_sid)
                if isinstance(raw_item, dict):
                    parsed = ProjectSuggestion.model_validate(raw_item)
                    self._suggestion_archive.setdefault((course_id, user_id), {})[clean_sid] = parsed
                    return parsed
            except Exception:
                pass
        return None

    def _require_course(self, course_id: str) -> Dict[str, Any]:
        clean_cid = str(course_id or "").strip()
        if not clean_cid:
            raise ValidationError("Course ID is required.")
        if not hasattr(self.graph_store, "get_course"):
            raise ResourceNotFoundError(f"Course not found: {clean_cid}")
        course = self.graph_store.get_course(clean_cid)
        if not isinstance(course, dict):
            raise ResourceNotFoundError(f"Course not found: {clean_cid}")
        return course

    def _resolve_lang(self, user_id: str, language: Any = "") -> Literal["vi", "en"]:
        raw = str(language or "").strip()
        if raw:
            return normalize_lang(raw)
        if hasattr(self.graph_store, "get_user_language"):
            try:
                return normalize_lang(self.graph_store.get_user_language(user_id))
            except Exception:
                pass
        return "vi"

    @staticmethod
    def _resolve_template_kind(category: DisciplineCategory) -> MilestoneTemplateKind:
        if category in STEM_GROUP:
            return "stem_symbolic"
        if category in HUMANITIES_SOCIAL_ECON_GROUP:
            return "argument_case"
        return "balanced"

    def _resolve_mode_metadata(
        self,
        course_id: str,
        course: Dict[str, Any],
        *,
        language: str = "vi",
    ) -> Dict[str, Any]:
        mode_raw = None
        if hasattr(self.graph_store, "get_course_mode_state"):
            try:
                mode_raw = self.graph_store.get_course_mode_state(course_id)
            except Exception:
                mode_raw = None
        if not isinstance(mode_raw, dict) and isinstance(course.get("mode_state"), dict):
            mode_raw = course.get("mode_state")
        mode_raw = mode_raw if isinstance(mode_raw, dict) else {}

        override_cat = mode_raw.get("discipline_override")
        prof_dict = mode_raw.get("discipline_profile") if isinstance(mode_raw.get("discipline_profile"), dict) else {}
        raw_cat = override_cat or prof_dict.get("category") or "general"
        category: DisciplineCategory = (
            raw_cat if raw_cat in DISCIPLINE_CATEGORIES else "general"  # type: ignore[assignment]
        )
        raw_reason = str(mode_raw.get("recommend_no_project_reason") or "")
        reason_code = str(mode_raw.get("recommend_no_project_reason_code") or "").strip()
        if not reason_code and raw_reason:
            reason_code = infer_no_project_reason_code(raw_reason)
        localized_reason = (
            localize_no_project_reason(reason_code, language, fallback_reason=raw_reason)
            if (reason_code or raw_reason)
            else ""
        )
        return {
            "category": category,
            "recommend_no_project": bool(mode_raw.get("recommend_no_project", False)),
            "recommend_no_project_reason": localized_reason,
            "recommend_no_project_reason_code": reason_code,
        }

    def _get_course_syllabus(
        self,
        course_id: str,
        course: Dict[str, Any],
        user_id: str,
        *,
        language: str = "vi",
    ) -> Dict[str, Any]:
        syl = None
        if hasattr(self.graph_store, "get_course_syllabus"):
            try:
                syl = self.graph_store.get_course_syllabus(course_id)
            except Exception:
                syl = None
        if isinstance(syl, dict) and (syl.get("table_of_contents") or syl.get("units")):
            units = [u for u in (syl.get("units") or []) if isinstance(u, dict)]
            all_slices = [
                sl
                for u in units
                for sl in (u.get("source_slices") or [])
                if isinstance(sl, dict)
            ]
            is_stale = bool(all_slices) and (
                any(str(sl.get("ingestion_status") or "").lower() == "pending" for sl in all_slices)
                or all(not (sl.get("main_entities") or []) for sl in all_slices)
            )
            if (
                is_stale
                and self.vector_store is not None
                and course.get("documents")
                and hasattr(self.vector_store, "get_section_exact")
            ):
                has_any_vec = False
                for doc in (course.get("documents") or []):
                    did = str((doc or {}).get("doc_id") or "").strip() if isinstance(doc, dict) else ""
                    if not did:
                        continue
                    try:
                        if self.vector_store.get_section_exact(did, ""):
                            has_any_vec = True
                            break
                    except Exception:
                        pass
                if has_any_vec:
                    try:
                        builder = CourseSyllabusBuilder(
                            vector_store=self.vector_store,
                            graph_store=self.graph_store,
                        )
                        rebuilt = builder.build_or_update_syllabus(course, user_id=user_id, polish_with_llm=False)
                        if isinstance(rebuilt, dict) and (rebuilt.get("table_of_contents") or rebuilt.get("units")):
                            return rebuilt
                    except Exception:
                        pass
            return syl
        # Fallback: build syllabus from CourseSyllabusBuilder if docs exist
        if course.get("documents"):
            try:
                builder = CourseSyllabusBuilder(
                    vector_store=self.vector_store,
                    graph_store=self.graph_store,
                )
                return builder.build_or_update_syllabus(course, user_id=user_id, polish_with_llm=False)
            except Exception:
                pass
        # Last-resort fallback from per-doc TOCs
        toc: Dict[str, List[str]] = {}
        fallback_chap = tr(language, "Chương tổng quan", "Overview Chapter")
        if hasattr(self.graph_store, "get_table_of_contents"):
            for doc in (course.get("documents") or []):
                if not isinstance(doc, dict) or not doc.get("doc_id"):
                    continue
                try:
                    dtoc = self.graph_store.get_table_of_contents(str(doc["doc_id"])) or {}
                except Exception:
                    dtoc = {}
                if isinstance(dtoc, dict):
                    for chap, secs in dtoc.items():
                        c_name = str(chap or "").strip() or fallback_chap
                        bucket = toc.setdefault(c_name, [])
                        for s in (secs or []):
                            ss = str(s or "").strip()
                            if ss and ss not in bucket:
                                bucket.append(ss)
        return {"course_id": course_id, "table_of_contents": toc, "units": []}

    def _save_state(self, course_id: str, user_id: str, state: CourseProjectState) -> CourseProjectState:
        payload = state.model_dump()
        if hasattr(self.graph_store, "save_course_project_state"):
            saved = self.graph_store.save_course_project_state(course_id, payload, user_id=user_id)
            if isinstance(saved, dict):
                return CourseProjectState.model_validate(saved)
        return state

    @staticmethod
    def _find_template_for_suggestion(
        suggestion_id: str,
        discipline: DisciplineCategory = "general",
        difficulty: Optional[ProjectDifficulty] = None,
    ) -> Optional[Dict[str, Any]]:
        clean_sid = str(suggestion_id or "").strip()
        if not clean_sid:
            return None
        resolved_diff: Optional[ProjectDifficulty] = difficulty
        if resolved_diff is None:
            for d in _DIFFICULTY_LEVELS:
                if f"_{d}_" in clean_sid:
                    resolved_diff = d
                    break
        if resolved_diff is None:
            return None
        diff_idx = _DIFFICULTY_LEVELS.index(resolved_diff)
        # Try matching category prefix embedded in sid first
        for cat_key, tpl_list in _DISCIPLINE_SUGGESTION_TEMPLATES.items():
            if f"_{cat_key[:6]}_{resolved_diff}_" in clean_sid and tpl_list:
                return tpl_list[diff_idx % len(tpl_list)]
        templates = _DISCIPLINE_SUGGESTION_TEMPLATES.get(discipline) or _DISCIPLINE_SUGGESTION_TEMPLATES["general"]
        return templates[diff_idx % len(templates)]

    @staticmethod
    def _localized_template_fields(
        tpl: Dict[str, Any],
        *,
        topic_focus: str,
        course_title: str,
        lang: Literal["vi", "en"],
    ) -> Dict[str, Any]:
        suffix = "en" if lang == "en" else "vi"
        title = str(tpl.get(f"title_{suffix}") or tpl.get("title_vi") or "").format(
            topic=topic_focus,
            course_title=course_title,
        )
        summary = str(tpl.get(f"summary_{suffix}") or tpl.get("summary_vi") or "").format(
            topic=topic_focus,
            course_title=course_title,
        )
        project_type = str(tpl.get(f"project_type_{suffix}") or tpl.get("project_type") or "")
        deliverables = list(tpl.get(f"deliverables_{suffix}") or tpl.get("deliverables_vi") or [])
        return {
            "title": title,
            "summary": summary,
            "project_type": project_type,
            "deliverables": deliverables,
        }

    @staticmethod
    def _is_system_milestone_title(title: str, order_index: int) -> bool:
        clean = str(title or "").strip()
        return bool(re.match(rf"^(?:Milestone|Cột mốc)\s+{order_index + 1}\s*:", clean))

    @staticmethod
    def _is_system_milestone_desc(desc: str) -> bool:
        clean = str(desc or "").strip()
        return not clean or clean.startswith("Khớp chương '") or clean.startswith("Aligned with chapter '")

    @staticmethod
    def _is_system_deliverable_title(title: str) -> bool:
        clean = str(title or "").strip()
        return clean.startswith("Sản phẩm chặng:") or clean.startswith("Milestone Deliverable:")

    @staticmethod
    def _is_system_deliverable_desc(desc: str) -> bool:
        clean = str(desc or "").strip()
        return clean.startswith("Áp dụng kiến thức từ [") or clean.startswith("Apply concepts from [")

    @staticmethod
    def _is_system_acceptance_criteria(criteria: Sequence[str], chap_name: str) -> bool:
        items = [str(c or "").strip() for c in criteria if str(c or "").strip()]
        if not items:
            return True
        vi_default = {
            f"Liên kết rõ khái niệm trọng tâm của {chap_name}",
            "Có minh chứng/lập luận phù hợp đặc thù ngành học",
        }
        en_default = {
            f"Clearly connect core concepts from {chap_name}",
            "Provide evidence and reasoning aligned with the discipline",
        }
        return set(items) == vi_default or set(items) == en_default

    @staticmethod
    def _system_acceptance_criteria(chap_name: str, lang: Literal["vi", "en"]) -> List[str]:
        if lang == "en":
            return [
                f"Clearly connect core concepts from {chap_name}",
                "Provide evidence and reasoning aligned with the discipline",
            ]
        return [
            f"Liên kết rõ khái niệm trọng tâm của {chap_name}",
            "Có minh chứng/lập luận phù hợp đặc thù ngành học",
        ]

    def _hydrate_milestone_badges(
        self,
        user_id: str,
        workspace: ProjectStudioWorkspace,
    ) -> ProjectStudioWorkspace:
        lang = normalize_lang(getattr(workspace, "language", "vi"))
        all_cids = list(
            dict.fromkeys(
                str(cid or "").strip()
                for ms in workspace.milestones
                for cid in (ms.required_concept_ids or [])
                if str(cid or "").strip()
            )
        )
        if not all_cids:
            for ms in workspace.milestones:
                ms.concept_badges = []
            return workspace

        concepts_store = (
            self.graph_store._concepts_store()
            if hasattr(self.graph_store, "_concepts_store")
            else {}
        )
        readiness_by_id: Dict[str, Dict[str, Any]] = {}
        if hasattr(self.graph_store, "get_concept_readiness"):
            try:
                try:
                    rows = self.graph_store.get_concept_readiness(user_id, all_cids, language=lang) or []
                except TypeError:
                    rows = self.graph_store.get_concept_readiness(user_id, all_cids) or []
                for row in rows:
                    if isinstance(row, dict) and row.get("concept_id"):
                        readiness_by_id[str(row["concept_id"])] = row
            except Exception:
                readiness_by_id = {}

        if not readiness_by_id:
            learned_set: set[str] = set()
            if hasattr(self.graph_store, "get_user_learned_concepts"):
                try:
                    learned_set |= set(self.graph_store.get_user_learned_concepts(user_id) or [])
                except Exception:
                    pass
            if hasattr(self.graph_store, "_learned_store"):
                try:
                    learned_set |= set(self.graph_store._learned_store().get(user_id, set()))
                except Exception:
                    pass
            misc_store = (
                self.graph_store._misconceptions_store()
                if hasattr(self.graph_store, "_misconceptions_store")
                else {}
            )
            for cid in all_cids:
                c_meta = concepts_store.get(cid) if isinstance(concepts_store.get(cid), dict) else {}
                canon = str(c_meta.get("canonical_name") or cid).strip() or cid
                explicit_lbl = str(c_meta.get("display_label") or "").strip()
                lbl = canon if lang == "en" else (explicit_lbl or canon)
                misc_detail = str(misc_store.get((user_id, cid)) or "")
                if misc_detail:
                    st: ConceptReadinessStatus = "has_misconception"
                elif cid in learned_set:
                    st = "learned"
                else:
                    st = "unlearned"
                readiness_by_id[cid] = {
                    "concept_id": cid,
                    "label": lbl,
                    "canonical_name": canon,
                    "display_label": explicit_lbl,
                    "status": st,
                    "misconception_detail": misc_detail,
                }

        for ms in workspace.milestones:
            badges: List[MilestoneConceptBadge] = []
            for cid in ms.required_concept_ids:
                clean_cid = str(cid or "").strip()
                if not clean_cid:
                    continue
                row = readiness_by_id.get(clean_cid)
                if isinstance(row, dict):
                    raw_status = str(row.get("status") or "unlearned")
                    status: ConceptReadinessStatus = (
                        raw_status
                        if raw_status in {"learned", "unlearned", "due", "has_misconception"}
                        else "unlearned"  # type: ignore[assignment]
                    )
                    raw_lbl = str(row.get("label") or clean_cid).strip() or clean_cid
                    if lang == "en":
                        canon = str(
                            row.get("canonical_name")
                            or (
                                concepts_store.get(clean_cid, {}).get("canonical_name")
                                if isinstance(concepts_store.get(clean_cid), dict)
                                else ""
                            )
                            or ""
                        ).strip()
                        if canon and not has_vietnamese_diacritics(canon):
                            final_lbl = canon
                        elif has_vietnamese_diacritics(raw_lbl) and not has_vietnamese_diacritics(clean_cid):
                            final_lbl = clean_cid
                        else:
                            final_lbl = canon or raw_lbl
                    else:
                        final_lbl = raw_lbl
                    badges.append(
                        MilestoneConceptBadge(
                            concept_id=clean_cid,
                            label=final_lbl,
                            status=status,
                            misconception_detail=str(row.get("misconception_detail") or ""),
                        )
                    )
                else:
                    badges.append(MilestoneConceptBadge(concept_id=clean_cid, label=clean_cid, status="unlearned"))
            ms.concept_badges = badges
        return workspace

    @staticmethod
    def _extract_topic_from_template_title(title: str, tpl: Dict[str, Any]) -> Optional[str]:
        clean = str(title or "").strip()
        if not clean:
            return None
        for key in ("title_vi", "title_en"):
            pattern_tpl = str(tpl.get(key) or "").strip()
            if "{topic}" not in pattern_tpl:
                continue
            regex_str = "^" + re.escape(pattern_tpl).replace(r"\{topic\}", r"(?P<topic>.+)") + "$"
            m = re.match(regex_str, clean)
            if m:
                extracted = str(m.group("topic") or "").strip()
                if extracted:
                    return extracted
        return None

    def _relocalize_project_state(
        self,
        *,
        state: CourseProjectState,
        course: Dict[str, Any],
        meta: Dict[str, Any],
        lang: Literal["vi", "en"],
    ) -> CourseProjectState:
        state.recommend_no_project = meta["recommend_no_project"]
        state.recommend_no_project_reason = meta["recommend_no_project_reason"]
        state.recommend_no_project_reason_code = meta["recommend_no_project_reason_code"]

        course_title = str(course.get("title") or tr(lang, "Môn học", "Course")).strip()
        topic_focus = ""
        if state.workspace and state.workspace.milestones:
            chap_names = [m.linked_chapter.strip() for m in state.workspace.milestones if m.linked_chapter.strip()]
            topic_focus = ", ".join(chap_names[:2])
        if not topic_focus and state.chapter_links:
            chap_names = [lk.chapter_name.strip() for lk in state.chapter_links if lk.chapter_name.strip()]
            topic_focus = ", ".join(chap_names[:2])
        if not topic_focus:
            syl = self.graph_store.get_course_syllabus(state.course_id) if hasattr(self.graph_store, "get_course_syllabus") else None
            if isinstance(syl, dict):
                chaps = CourseSyllabusBuilder.extract_ordered_chapters(syl)
                cnames = [str(c.get("chapter") or "").strip() for c in chaps if str(c.get("chapter") or "").strip()]
                topic_focus = ", ".join(cnames[:2])
        if not topic_focus:
            topic_focus = course_title

        for sug in state.suggestions:
            tpl = self._find_template_for_suggestion(sug.suggestion_id, sug.discipline, sug.difficulty)
            if tpl is None:
                continue
            sug_topic = self._extract_topic_from_template_title(sug.title, tpl) or topic_focus
            loc = self._localized_template_fields(tpl, topic_focus=sug_topic, course_title=course_title, lang=lang)
            sug.title = loc["title"]
            sug.summary = loc["summary"]
            sug.project_type = loc["project_type"]
            sug.deliverables = loc["deliverables"]

        if state.workspace is not None:
            ws = state.workspace
            ws.language = lang
            chosen_tpl = (
                self._find_template_for_suggestion(ws.source_suggestion_id, ws.discipline)
                if ws.source_suggestion_id
                else None
            )
            ws_topic = (
                self._extract_topic_from_template_title(ws.title, chosen_tpl)
                if chosen_tpl is not None
                else None
            ) or topic_focus
            if not ws.custom_title_authored:
                if chosen_tpl is not None:
                    loc_ws = self._localized_template_fields(
                        chosen_tpl,
                        topic_focus=ws_topic,
                        course_title=course_title,
                        lang=lang,
                    )
                    ws.title = loc_ws["title"]
                elif ws.title.startswith("Project: ") or ws.title.startswith("Dự án: "):
                    base_title = str(course.get("title") or ws.course_id).strip()
                    ws.title = tr(lang, f"Dự án: {base_title}", f"Project: {base_title}")

            if not ws.custom_summary_authored:
                if chosen_tpl is not None:
                    loc_ws = self._localized_template_fields(
                        chosen_tpl,
                        topic_focus=ws_topic,
                        course_title=course_title,
                        lang=lang,
                    )
                    ws.summary = loc_ws["summary"]
                elif (
                    ws.summary.startswith("Đề tài tự chọn cho môn ")
                    or ws.summary.startswith("Custom project for ")
                ):
                    base_title = str(course.get("title") or ws.course_id).strip()
                    ws.summary = tr(
                        lang,
                        f"Đề tài tự chọn cho môn {base_title}.",
                        f"Custom project for {base_title}.",
                    )

            t_kind = self._resolve_template_kind(ws.discipline)
            for ms in ws.milestones:
                ms.template_kind = t_kind
                chap_name = ms.linked_chapter or tr(lang, f"Chương {ms.order_index + 1}", f"Chapter {ms.order_index + 1}")
                sec_preview = ", ".join(ms.linked_sections[:3]) if ms.linked_sections else chap_name
                if self._is_system_milestone_title(ms.title, ms.order_index):
                    ms.title = tr(
                        lang,
                        f"Cột mốc {ms.order_index + 1}: {chap_name}",
                        f"Milestone {ms.order_index + 1}: {chap_name}",
                    )
                if self._is_system_milestone_desc(ms.description):
                    ms.description = tr(
                        lang,
                        f"Khớp chương '{chap_name}' ({len(ms.linked_sections)} mục học tập).",
                        f"Aligned with chapter '{chap_name}' ({len(ms.linked_sections)} study sections).",
                    )
                if self._is_system_acceptance_criteria(ms.acceptance_criteria, chap_name):
                    ms.acceptance_criteria = self._system_acceptance_criteria(chap_name, lang)
                for d in ms.deliverables:
                    if self._is_system_deliverable_title(d.title):
                        d.title = tr(
                            lang,
                            f"Sản phẩm chặng: {chap_name}",
                            f"Milestone Deliverable: {chap_name}",
                        )
                    if self._is_system_deliverable_desc(d.description):
                        d.description = tr(
                            lang,
                            f"Áp dụng kiến thức từ [{sec_preview}] vào '{ws.title}'.",
                            f"Apply concepts from [{sec_preview}] to '{ws.title}'.",
                        )
                    if self._is_system_acceptance_criteria(d.acceptance_criteria, chap_name):
                        d.acceptance_criteria = self._system_acceptance_criteria(chap_name, lang)

        return state

    def get_project_state(
        self,
        user_id: str,
        course_id: str,
        *,
        language: str = "",
    ) -> CourseProjectState:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        meta = self._resolve_mode_metadata(course_id, course, language=lang)
        raw_ps = None
        if hasattr(self.graph_store, "get_course_project_state"):
            try:
                raw_ps = self.graph_store.get_course_project_state(course_id, user_id=clean_uid)
            except Exception:
                raw_ps = None
        if isinstance(raw_ps, dict):
            state = CourseProjectState.model_validate({**raw_ps, "course_id": course_id})
            state = self._relocalize_project_state(state=state, course=course, meta=meta, lang=lang)
            if state.workspace is not None:
                self._hydrate_milestone_badges(clean_uid, state.workspace)
            if state.suggestions:
                self._archive_suggestions(course_id, clean_uid, state.suggestions)
            return state
        return CourseProjectState(
            course_id=course_id,
            enabled=False,
            frozen=False,
            selection_mode="none",
            recommend_no_project=meta["recommend_no_project"],
            recommend_no_project_reason=meta["recommend_no_project_reason"],
            recommend_no_project_reason_code=meta["recommend_no_project_reason_code"],
            suggestions=[],
            workspace=None,
            chapter_links=[],
            updated_at_ms=int(time.time() * 1000),
        )

    def _build_deterministic_suggestions(
        self,
        *,
        course_id: str,
        course_title: str,
        category: DisciplineCategory,
        chapters: List[Dict[str, Any]],
        language: str = "vi",
    ) -> List[ProjectSuggestion]:
        lang = normalize_lang(language)
        templates = _DISCIPLINE_SUGGESTION_TEMPLATES.get(category) or _DISCIPLINE_SUGGESTION_TEMPLATES["general"]
        chap_names = [str(c.get("chapter") or "").strip() for c in chapters if str(c.get("chapter") or "").strip()]
        topic_focus = ", ".join(chap_names[:2]) if chap_names else course_title
        suggestions: List[ProjectSuggestion] = []
        for idx, diff in enumerate(_DIFFICULTY_LEVELS):
            tpl = templates[idx % len(templates)]
            sid = f"sug_{course_id[:8]}_{category[:6]}_{diff}_{hashlib.md5(f'{course_id}:{category}:{diff}:{topic_focus}'.encode('utf-8')).hexdigest()[:6]}"
            loc = self._localized_template_fields(tpl, topic_focus=topic_focus, course_title=course_title, lang=lang)
            suggestions.append(
                ProjectSuggestion(
                    suggestion_id=sid,
                    title=loc["title"],
                    summary=loc["summary"],
                    project_type=loc["project_type"],
                    discipline=category,
                    difficulty=diff,
                    deliverables=loc["deliverables"],
                    estimated_minutes=int(tpl["estimated_minutes"]),
                )
            )
        return suggestions

    def generate_suggestions(
        self,
        user_id: str,
        course_id: str,
        *,
        refresh: bool = False,
        language: str = "",
    ) -> CourseProjectState:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        state = self.get_project_state(clean_uid, course_id, language=lang)
        meta = self._resolve_mode_metadata(course_id, course, language=lang)
        category: DisciplineCategory = meta["category"]

        if (
            not refresh
            and len(state.suggestions) == 3
            and all(s.discipline == category for s in state.suggestions)
        ):
            state = self._relocalize_project_state(state=state, course=course, meta=meta, lang=lang)
            return self._save_state(course_id, clean_uid, state)

        if state.suggestions:
            self._archive_suggestions(course_id, clean_uid, state.suggestions)

        syllabus = self._get_course_syllabus(course_id, course, clean_uid, language=lang)
        chapters = CourseSyllabusBuilder.extract_ordered_chapters(syllabus)
        course_title = str(course.get("title") or tr(lang, "Môn học", "Course")).strip()
        suggestions = self._build_deterministic_suggestions(
            course_id=course_id,
            course_title=course_title,
            category=category,
            chapters=chapters,
            language=lang,
        )

        self._archive_suggestions(course_id, clean_uid, suggestions)
        state.suggestions = suggestions
        state.recommend_no_project = meta["recommend_no_project"]
        state.recommend_no_project_reason = meta["recommend_no_project_reason"]
        state.recommend_no_project_reason_code = meta["recommend_no_project_reason_code"]
        state.updated_at_ms = int(time.time() * 1000)
        return self._save_state(course_id, clean_uid, state)

    def _is_unit_completed(
        self,
        *,
        course_id: str,
        user_id: str,
        unit: Dict[str, Any],
        learned_set: set[str],
        handovers_by_doc: Dict[str, set[str]],
        completed_sessions_by_doc: Dict[str, set[str]],
    ) -> bool:
        unit_title = str(unit.get("title") or "").strip()
        virtual_doc = f"course::{course_id}"
        if unit_title and (
            unit_title in handovers_by_doc.get(virtual_doc, set())
            or unit_title in completed_sessions_by_doc.get(virtual_doc, set())
        ):
            return True

        slices = [s for s in (unit.get("source_slices") or []) if isinstance(s, dict)]
        slice_entities: set[str] = set()
        for sl in slices:
            did = str(sl.get("doc_id") or "").strip()
            sec = str(sl.get("section") or "").strip()
            if did and sec:
                if sec in handovers_by_doc.get(did, set()) or sec in completed_sessions_by_doc.get(did, set()):
                    return True
            for ent in (sl.get("main_entities") or []):
                e_str = str(ent or "").strip()
                if e_str:
                    slice_entities.add(e_str)

        if slice_entities:
            return slice_entities.issubset(learned_set)

        # Defense-in-depth: when slice main_entities are empty, resolve section concepts from graph_store by locator
        if hasattr(self.graph_store, "get_visual_graph"):
            unit_chap = str(unit.get("chapter") or "").strip()
            locator_concepts: set[str] = set()
            for sl in slices:
                did = str(sl.get("doc_id") or "").strip()
                sec = str(sl.get("section") or "").strip()
                if not did or not sec:
                    continue
                candidate_chaps: list[str] = []
                for c_cand in (str(sl.get("chapter") or "").strip(), unit_chap):
                    if c_cand and c_cand not in candidate_chaps:
                        candidate_chaps.append(c_cand)
                if hasattr(self.graph_store, "get_table_of_contents"):
                    try:
                        toc_map = self.graph_store.get_table_of_contents(did) or {}
                        if isinstance(toc_map, dict):
                            for tc, tsecs in toc_map.items():
                                if isinstance(tsecs, list) and sec in [str(s).strip() for s in tsecs]:
                                    tc_s = str(tc or "").strip()
                                    if tc_s and tc_s not in candidate_chaps:
                                        candidate_chaps.append(tc_s)
                    except Exception:
                        pass
                for ch_name in candidate_chaps:
                    try:
                        vg = self.graph_store.get_visual_graph(user_id, f"{did}::{ch_name}::{sec}") or {}
                        nodes = [n for n in (vg.get("nodes") or []) if isinstance(n, dict)]
                    except Exception:
                        nodes = []
                    if nodes:
                        main_nodes = [n for n in nodes if n.get("is_main")]
                        target_nodes = main_nodes or nodes
                        for n in target_nodes:
                            nid = str(n.get("id") or "").strip()
                            if nid:
                                locator_concepts.add(nid)
                        break
            if locator_concepts and locator_concepts.issubset(learned_set):
                return True
        return False

    def _collect_completion_evidence(
        self,
        *,
        user_id: str,
        course_id: str,
        doc_ids: List[str],
    ) -> Tuple[set[str], Dict[str, set[str]], Dict[str, set[str]]]:
        learned_set: set[str] = set()
        if hasattr(self.graph_store, "_learned_store"):
            try:
                learned_set = set(self.graph_store._learned_store().get(user_id, set()))
            except Exception:
                learned_set = set()
        if hasattr(self.graph_store, "get_user_learned_concepts"):
            try:
                learned_set |= set(self.graph_store.get_user_learned_concepts(user_id) or [])
            except Exception:
                pass

        check_docs = [f"course::{course_id}", *[d for d in doc_ids if d]]
        handovers_by_doc: Dict[str, set[str]] = {}
        completed_sessions_by_doc: Dict[str, set[str]] = {}
        for doc_k in check_docs:
            if hasattr(self.graph_store, "list_section_handovers"):
                try:
                    hos = self.graph_store.list_section_handovers(user_id, doc_k) or []
                    handovers_by_doc[doc_k] = {
                        str(h.get("from_section") or "").strip()
                        for h in hos
                        if isinstance(h, dict) and str(h.get("from_section") or "").strip()
                    }
                except Exception:
                    handovers_by_doc[doc_k] = set()
            if hasattr(self.graph_store, "list_lesson_sessions"):
                try:
                    sess_list = self.graph_store.list_lesson_sessions(user_id, doc_k) or []
                    completed_sessions_by_doc[doc_k] = {
                        str(s.get("section") or "").strip()
                        for s in sess_list
                        if isinstance(s, dict)
                        and str(s.get("status") or "").upper() == "COMPLETED"
                        and str(s.get("section") or "").strip()
                    }
                except Exception:
                    completed_sessions_by_doc[doc_k] = set()
        return learned_set, handovers_by_doc, completed_sessions_by_doc

    def _auto_tick_completed_chapters(
        self,
        *,
        user_id: str,
        course_id: str,
        workspace: ProjectStudioWorkspace,
        chapters: List[Dict[str, Any]],
    ) -> ProjectStudioWorkspace:
        doc_ids: List[str] = []
        if hasattr(self.graph_store, "get_course_doc_ids"):
            try:
                doc_ids = list(self.graph_store.get_course_doc_ids(course_id) or [])
            except Exception:
                doc_ids = []
        for ch in chapters:
            for d in (ch.get("doc_ids") or []):
                if d and d not in doc_ids:
                    doc_ids.append(d)

        learned_set, handovers_by_doc, completed_sessions_by_doc = self._collect_completion_evidence(
            user_id=user_id,
            course_id=course_id,
            doc_ids=doc_ids,
        )

        chap_by_key = {str(ch.get("chapter") or "").strip().lower(): ch for ch in chapters}
        prev_active_id = workspace.active_milestone_id
        found_first_open = False
        completed_count = 0

        for ms in workspace.milestones:
            ch = chap_by_key.get(ms.linked_chapter.strip().lower())
            chapter_completed = False
            chapter_partial = False

            if ch is not None:
                units = [u for u in (ch.get("units") or []) if isinstance(u, dict)]
                if units:
                    done_units = sum(
                        1
                        for u in units
                        if self._is_unit_completed(
                            course_id=course_id,
                            user_id=user_id,
                            unit=u,
                            learned_set=learned_set,
                            handovers_by_doc=handovers_by_doc,
                            completed_sessions_by_doc=completed_sessions_by_doc,
                        )
                    )
                    chapter_completed = done_units == len(units)
                    chapter_partial = 0 < done_units < len(units)
                elif ch.get("sections"):
                    secs = [str(s).strip() for s in ch["sections"] if str(s).strip()]
                    all_done_secs = set().union(*handovers_by_doc.values(), *completed_sessions_by_doc.values()) if (handovers_by_doc or completed_sessions_by_doc) else set()
                    done_secs = sum(1 for s in secs if s in all_done_secs)
                    chapter_completed = len(secs) > 0 and done_secs == len(secs)
                    chapter_partial = 0 < done_secs < len(secs)

            has_local_work = bool(ms.revisions) or any(
                bool(str(d.draft_content or "").strip()) or bool(d.citations)
                for d in ms.deliverables
            )
            all_deliverables_verified = bool(ms.deliverables) and all(
                d.is_verified for d in ms.deliverables
            )
            is_untouched = (not has_local_work) and (ms.status not in {"in_progress", "submitted"})

            if (ms.status == "completed" and (not has_local_work or all_deliverables_verified)) or (
                chapter_completed and is_untouched
            ):
                ms.status = "completed"
                completed_count += 1
            elif ms.status == "submitted":
                if not found_first_open:
                    found_first_open = True
                    workspace.active_milestone_id = ms.milestone_id
            elif chapter_partial or ms.status == "in_progress" or has_local_work:
                ms.status = "in_progress"
                if not found_first_open:
                    found_first_open = True
                    workspace.active_milestone_id = ms.milestone_id
            else:
                if not found_first_open:
                    ms.status = "available"
                    found_first_open = True
                    workspace.active_milestone_id = ms.milestone_id
                elif ms.status != "available":
                    ms.status = "locked"

        total_ms = len(workspace.milestones)
        workspace.completion_percent = round((completed_count / total_ms) * 100.0, 1) if total_ms > 0 else 0.0
        if not found_first_open and workspace.milestones:
            workspace.active_milestone_id = workspace.milestones[-1].milestone_id
        if prev_active_id and any(
            m.milestone_id == prev_active_id and m.status in {"available", "in_progress", "submitted"}
            for m in workspace.milestones
        ):
            workspace.active_milestone_id = prev_active_id
        workspace.updated_at_ms = int(time.time() * 1000)
        return workspace

    def _collect_required_concepts_from_units(
        self,
        units: List[Dict[str, Any]],
        *,
        existing: Optional[List[str]] = None,
        max_items: Optional[int] = None,
    ) -> List[str]:
        req_concepts: List[str] = []
        seen: set[str] = set()

        def _append_raw(val: Any) -> None:
            if val is None:
                return
            if isinstance(val, (list, tuple, set)):
                items = list(val)
            elif isinstance(val, str):
                items = val.split(",")
            else:
                items = [val]
            for item in items:
                e_s = str(item or "").strip()
                if not e_s or e_s in seen:
                    continue
                if max_items is not None and len(req_concepts) >= max_items:
                    return
                seen.add(e_s)
                req_concepts.append(e_s)

        _append_raw(existing or [])

        for u in units:
            for sl in (u.get("source_slices") or []):
                if not isinstance(sl, dict):
                    continue
                _append_raw(sl.get("main_entities"))
                _append_raw(sl.get("anchor_nodes"))
                did = str(sl.get("doc_id") or "").strip()
                sec = str(sl.get("section") or sl.get("section_title") or "").strip()
                if (
                    did
                    and sec
                    and self.vector_store is not None
                    and hasattr(self.vector_store, "get_section_exact")
                ):
                    try:
                        recs = self.vector_store.get_section_exact(did, sec) or []
                        for rec in recs:
                            if not isinstance(rec, dict):
                                continue
                            meta = rec.get("metadata") or {}
                            if isinstance(meta, dict):
                                _append_raw(meta.get("anchor_nodes"))
                    except Exception:
                        pass
        return req_concepts

    def _build_milestone_for_chapter(
        self,
        *,
        project_id: str,
        course_id: str,
        order_index: int,
        chapter_desc: Dict[str, Any],
        category: DisciplineCategory,
        project_title: str,
        language: str = "vi",
    ) -> Tuple[ProjectMilestone, ChapterProjectLink]:
        lang = normalize_lang(language)
        chap_name = str(
            chapter_desc.get("chapter") or tr(lang, f"Chương {order_index + 1}", f"Chapter {order_index + 1}")
        ).strip()
        sections = [str(s).strip() for s in (chapter_desc.get("sections") or []) if str(s).strip()]
        units = [u for u in (chapter_desc.get("units") or []) if isinstance(u, dict)]
        doc_ids = [str(d).strip() for d in (chapter_desc.get("doc_ids") or []) if str(d).strip()]

        req_concepts = self._collect_required_concepts_from_units(units, max_items=12)

        adapter = build_pedagogy_adapter_for_category(category)
        deliv_types = adapter.get("deliverable_types") or ["report"]
        artifact_type = deliv_types[order_index % len(deliv_types)]
        if artifact_type not in {"code", "notebook", "report", "diagram", "simulation", "dataset", "other"}:
            artifact_type = "report"

        ms_id = f"ms_{hashlib.md5(f'{project_id}:{chap_name}'.encode('utf-8')).hexdigest()[:8]}"
        deliv_id = f"deliv_{ms_id}"
        sec_preview = ", ".join(sections[:3]) if sections else chap_name
        criteria = self._system_acceptance_criteria(chap_name, lang)
        deliverable = ProjectDeliverable(
            deliverable_id=deliv_id,
            title=tr(lang, f"Sản phẩm chặng: {chap_name}", f"Milestone Deliverable: {chap_name}"),
            description=tr(
                lang,
                f"Áp dụng kiến thức từ [{sec_preview}] vào '{project_title}'.",
                f"Apply concepts from [{sec_preview}] to '{project_title}'.",
            ),
            artifact_type=artifact_type,  # type: ignore[arg-type]
            acceptance_criteria=criteria,
        )

        milestone = ProjectMilestone(
            milestone_id=ms_id,
            title=tr(lang, f"Cột mốc {order_index + 1}: {chap_name}", f"Milestone {order_index + 1}: {chap_name}"),
            description=tr(
                lang,
                f"Khớp chương '{chap_name}' ({len(sections)} mục học tập).",
                f"Aligned with chapter '{chap_name}' ({len(sections)} study sections).",
            ),
            status="available" if order_index == 0 else "locked",
            order_index=order_index,
            linked_chapter=chap_name,
            linked_sections=sections,
            required_concept_ids=req_concepts[:12],
            deliverables=[deliverable],
            acceptance_criteria=list(criteria),
            estimated_minutes=30 + 15 * max(1, min(len(sections), 4)),
            template_kind=self._resolve_template_kind(category),
        )

        link = ChapterProjectLink(
            link_id=f"link_{ms_id}",
            course_id=course_id,
            document_name=doc_ids[0] if doc_ids else f"course::{course_id}",
            chapter_name=chap_name,
            section_names=sections,
            project_id=project_id,
            milestone_ids=[ms_id],
            unlocked_by_concepts=req_concepts[:8],
            sync_status="synced",
            last_synced_ms=int(time.time() * 1000),
        )
        return milestone, link

    def _create_workspace_from_chapters(
        self,
        *,
        user_id: str,
        course_id: str,
        title: str,
        summary: str,
        category: DisciplineCategory,
        chapters: List[Dict[str, Any]],
        source_suggestion_id: Optional[str] = None,
        custom_title_authored: bool = False,
        custom_summary_authored: bool = False,
        language: str = "vi",
    ) -> ProjectStudioWorkspace:
        lang = normalize_lang(language)
        now_ms = int(time.time() * 1000)
        project_id = f"proj_{course_id[:8]}_{uuid.uuid4().hex[:6]}"
        effective_chapters = list(chapters or [])
        milestones: List[ProjectMilestone] = []
        links: List[ChapterProjectLink] = []
        for idx, ch in enumerate(effective_chapters):
            ms, link = self._build_milestone_for_chapter(
                project_id=project_id,
                course_id=course_id,
                order_index=idx,
                chapter_desc=ch,
                category=category,
                project_title=title,
                language=lang,
            )
            milestones.append(ms)
            links.append(link)

        ws = ProjectStudioWorkspace(
            project_id=project_id,
            course_id=course_id,
            user_id=user_id,
            title=title,
            summary=summary,
            discipline=category,
            milestones=milestones,
            chapter_links=links,
            active_milestone_id=milestones[0].milestone_id if milestones else None,
            completion_percent=0.0,
            created_at_ms=now_ms,
            updated_at_ms=now_ms,
            source_suggestion_id=source_suggestion_id,
            custom_title_authored=custom_title_authored,
            custom_summary_authored=custom_summary_authored,
            language=lang,
        )
        ws = self._auto_tick_completed_chapters(
            user_id=user_id,
            course_id=course_id,
            workspace=ws,
            chapters=effective_chapters,
        )
        return self._hydrate_milestone_badges(user_id, ws)

    def select_project(
        self,
        user_id: str,
        course_id: str,
        *,
        selection_mode: ProjectSelectionMode,
        suggestion_id: str = "",
        custom_title: str = "",
        custom_summary: str = "",
        language: str = "",
    ) -> CourseProjectState:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        state = self.get_project_state(clean_uid, course_id, language=lang)
        meta = self._resolve_mode_metadata(course_id, course, language=lang)
        category: DisciplineCategory = meta["category"]

        if selection_mode == "none":
            state.enabled = False
            state.frozen = False
            state.selection_mode = "none"
            state.workspace = None
            state.chapter_links = []
            state.recommend_no_project = meta["recommend_no_project"]
            state.recommend_no_project_reason = meta["recommend_no_project_reason"]
            state.recommend_no_project_reason_code = meta["recommend_no_project_reason_code"]
            state.updated_at_ms = int(time.time() * 1000)
            return self._save_state(course_id, clean_uid, state)

        syllabus = self._get_course_syllabus(course_id, course, clean_uid, language=lang)
        chapters = CourseSyllabusBuilder.extract_ordered_chapters(syllabus)

        source_suggestion_id: Optional[str] = None
        custom_title_authored = False
        custom_summary_authored = False

        if selection_mode == "suggested":
            if not state.suggestions:
                state = self.generate_suggestions(clean_uid, course_id, refresh=False, language=lang)
            clean_sid = str(suggestion_id or "").strip()
            chosen: Optional[ProjectSuggestion] = None
            if clean_sid:
                chosen = next((s for s in state.suggestions if s.suggestion_id == clean_sid), None)
                if chosen is None:
                    chosen = self._lookup_archived_suggestion(course_id, clean_uid, clean_sid)
                if chosen is None:
                    raise ValidationError(f"Unknown project suggestion_id: {clean_sid}")
            elif state.suggestions:
                chosen = state.suggestions[0]
            else:
                raise ValidationError("No project suggestions available.")
            self._archive_suggestions(course_id, clean_uid, [chosen])
            source_suggestion_id = chosen.suggestion_id
            # Ensure chosen title/summary match requested lang while preserving chosen's original topic
            tpl = self._find_template_for_suggestion(chosen.suggestion_id, chosen.discipline, chosen.difficulty)
            if tpl is not None:
                course_title = str(course.get("title") or tr(lang, "Môn học", "Course")).strip()
                chap_names = [str(c.get("chapter") or "").strip() for c in chapters if str(c.get("chapter") or "").strip()]
                fallback_topic = ", ".join(chap_names[:2]) if chap_names else course_title
                chosen_topic = self._extract_topic_from_template_title(chosen.title, tpl) or fallback_topic
                loc = self._localized_template_fields(tpl, topic_focus=chosen_topic, course_title=course_title, lang=lang)
                title = loc["title"]
                summary = loc["summary"]
            else:
                title = chosen.title
                summary = chosen.summary
        elif selection_mode == "custom":
            clean_title = str(custom_title or "").strip()
            if not clean_title:
                raise ValidationError("Custom project title cannot be empty.")
            title = clean_title
            custom_title_authored = True
            clean_summary = str(custom_summary or "").strip()
            if clean_summary:
                summary = clean_summary
                custom_summary_authored = True
            else:
                course_label = str(course.get("title") or course_id).strip()
                summary = tr(
                    lang,
                    f"Đề tài tự chọn cho môn {course_label}.",
                    f"Custom project for {course_label}.",
                )
        else:
            raise ValidationError(f"Unsupported project selection_mode: {selection_mode}")

        ws = self._create_workspace_from_chapters(
            user_id=clean_uid,
            course_id=course_id,
            title=title,
            summary=summary,
            category=category,
            chapters=chapters,
            source_suggestion_id=source_suggestion_id,
            custom_title_authored=custom_title_authored,
            custom_summary_authored=custom_summary_authored,
            language=lang,
        )
        state.enabled = True
        state.frozen = False
        state.selection_mode = selection_mode
        state.workspace = ws
        state.chapter_links = list(ws.chapter_links)
        state.recommend_no_project = meta["recommend_no_project"]
        state.recommend_no_project_reason = meta["recommend_no_project_reason"]
        state.recommend_no_project_reason_code = meta["recommend_no_project_reason_code"]
        state.updated_at_ms = int(time.time() * 1000)
        return self._save_state(course_id, clean_uid, state)

    def toggle_project(
        self,
        user_id: str,
        course_id: str,
        *,
        enabled: bool,
        language: str = "",
    ) -> CourseProjectState:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        state = self.get_project_state(clean_uid, course_id, language=lang)
        meta = self._resolve_mode_metadata(course_id, course, language=lang)
        state.recommend_no_project = meta["recommend_no_project"]
        state.recommend_no_project_reason = meta["recommend_no_project_reason"]
        state.recommend_no_project_reason_code = meta["recommend_no_project_reason_code"]

        if not enabled:
            state.enabled = False
            state.frozen = bool(state.workspace is not None)
            state.updated_at_ms = int(time.time() * 1000)
            return self._save_state(course_id, clean_uid, state)

        # Re-enable / mid-stream enable
        if state.workspace is not None:
            state.enabled = True
            state.frozen = False
            syllabus = self._get_course_syllabus(course_id, course, clean_uid, language=lang)
            return self.sync_milestones_with_syllabus(
                clean_uid,
                course_id,
                syllabus=syllabus,
                force_state=state,
                language=lang,
            )

        if not state.suggestions:
            state = self.generate_suggestions(clean_uid, course_id, refresh=False, language=lang)
        state.enabled = True
        state.frozen = False
        state.updated_at_ms = int(time.time() * 1000)
        return self._save_state(course_id, clean_uid, state)

    def sync_milestones_with_syllabus(
        self,
        user_id: str,
        course_id: str,
        syllabus: Optional[Dict[str, Any]] = None,
        *,
        force_state: Optional[CourseProjectState] = None,
        language: str = "",
    ) -> CourseProjectState:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        state = force_state if force_state is not None else self.get_project_state(clean_uid, course_id, language=lang)
        meta = self._resolve_mode_metadata(course_id, course, language=lang)
        state.recommend_no_project = meta["recommend_no_project"]
        state.recommend_no_project_reason = meta["recommend_no_project_reason"]
        state.recommend_no_project_reason_code = meta["recommend_no_project_reason_code"]

        if state.workspace is None:
            state.updated_at_ms = int(time.time() * 1000)
            return self._save_state(course_id, clean_uid, state)

        resolved_syl = (
            syllabus
            if isinstance(syllabus, dict)
            else self._get_course_syllabus(course_id, course, clean_uid, language=lang)
        )
        chapters = CourseSyllabusBuilder.extract_ordered_chapters(resolved_syl)
        if not chapters:
            if not (course.get("documents") or []):
                ws = state.workspace
                ws.discipline = meta["category"]
                ws.language = lang
                kept_ms: List[ProjectMilestone] = []
                kept_links: List[ChapterProjectLink] = []
                existing_links_by_chap = {
                    lk.chapter_name.strip().lower(): lk
                    for lk in ws.chapter_links
                    if lk.chapter_name.strip()
                }
                for prev_ms in ws.milestones:
                    if prev_ms.status in {"completed", "in_progress", "submitted"}:
                        prev_ms.order_index = len(kept_ms)
                        prev_ms.template_kind = self._resolve_template_kind(meta["category"])
                        kept_ms.append(prev_ms)
                        lk = existing_links_by_chap.get(prev_ms.linked_chapter.strip().lower())
                        if lk is not None:
                            kept_links.append(lk)
                ws.milestones = kept_ms
                ws.chapter_links = kept_links
                ws = self._auto_tick_completed_chapters(
                    user_id=clean_uid,
                    course_id=course_id,
                    workspace=ws,
                    chapters=[],
                )
                self._hydrate_milestone_badges(clean_uid, ws)
                state.workspace = ws
                state.chapter_links = list(ws.chapter_links)
                state.updated_at_ms = int(time.time() * 1000)
            return self._save_state(course_id, clean_uid, state)

        ws = state.workspace
        ws.discipline = meta["category"]
        ws.language = lang
        t_kind = self._resolve_template_kind(meta["category"])
        existing_ms_by_chap = {
            ms.linked_chapter.strip().lower(): ms
            for ms in ws.milestones
            if ms.linked_chapter.strip()
        }
        existing_links_by_chap = {
            lk.chapter_name.strip().lower(): lk
            for lk in ws.chapter_links
            if lk.chapter_name.strip()
        }

        new_milestones: List[ProjectMilestone] = []
        new_links: List[ChapterProjectLink] = []
        seen_chap_keys: set[str] = set()
        now_ms = int(time.time() * 1000)

        for idx, ch in enumerate(chapters):
            chap_name = str(
                ch.get("chapter") or tr(lang, f"Chương {idx + 1}", f"Chapter {idx + 1}")
            ).strip()
            chap_key = chap_name.lower()
            seen_chap_keys.add(chap_key)
            sections = [str(s).strip() for s in (ch.get("sections") or []) if str(s).strip()]
            doc_ids = [str(d).strip() for d in (ch.get("doc_ids") or []) if str(d).strip()]
            units = [u for u in (ch.get("units") or []) if isinstance(u, dict)]

            prev_ms = existing_ms_by_chap.get(chap_key)
            if prev_ms is not None:
                prev_ms.order_index = idx
                prev_ms.linked_chapter = chap_name
                prev_ms.template_kind = t_kind
                if sections:
                    prev_ms.linked_sections = sections
                prev_ms.required_concept_ids = self._collect_required_concepts_from_units(
                    units,
                    existing=prev_ms.required_concept_ids,
                    max_items=12,
                )
                new_milestones.append(prev_ms)

                prev_lk = existing_links_by_chap.get(chap_key)
                if prev_lk is not None:
                    prev_lk.section_names = sections or prev_lk.section_names
                    if doc_ids:
                        prev_lk.document_name = doc_ids[0]
                    prev_lk.sync_status = "synced"
                    prev_lk.last_synced_ms = now_ms
                    new_links.append(prev_lk)
                else:
                    new_links.append(
                        ChapterProjectLink(
                            link_id=f"link_{prev_ms.milestone_id}",
                            course_id=course_id,
                            document_name=doc_ids[0] if doc_ids else f"course::{course_id}",
                            chapter_name=chap_name,
                            section_names=sections,
                            project_id=ws.project_id,
                            milestone_ids=[prev_ms.milestone_id],
                            unlocked_by_concepts=list(prev_ms.required_concept_ids[:8]),
                            sync_status="synced",
                            last_synced_ms=now_ms,
                        )
                    )
            else:
                ms, link = self._build_milestone_for_chapter(
                    project_id=ws.project_id,
                    course_id=course_id,
                    order_index=idx,
                    chapter_desc=ch,
                    category=meta["category"],
                    project_title=ws.title,
                    language=lang,
                )
                new_milestones.append(ms)
                new_links.append(link)

        # Preserve any already-completed/in-progress/submitted milestones from chapters not in current snapshot
        for prev_ms in ws.milestones:
            ckey = prev_ms.linked_chapter.strip().lower()
            if ckey not in seen_chap_keys and prev_ms.status in {"completed", "in_progress", "submitted"}:
                prev_ms.order_index = len(new_milestones)
                prev_ms.template_kind = t_kind
                new_milestones.append(prev_ms)
                prev_lk = existing_links_by_chap.get(ckey)
                if prev_lk is not None:
                    new_links.append(prev_lk)

        ws.milestones = new_milestones
        ws.chapter_links = new_links
        ws = self._auto_tick_completed_chapters(
            user_id=clean_uid,
            course_id=course_id,
            workspace=ws,
            chapters=chapters,
        )
        state.workspace = ws
        state.chapter_links = list(ws.chapter_links)
        state = self._relocalize_project_state(state=state, course=course, meta=meta, lang=lang)
        if state.workspace is not None:
            self._hydrate_milestone_badges(clean_uid, state.workspace)
        state.updated_at_ms = int(time.time() * 1000)
        return self._save_state(course_id, clean_uid, state)

    # ------------------------------------------------------------------
    # IProjectStudioService protocol compliance + Stage 3 Project Studio
    # ------------------------------------------------------------------

    def create_or_sync_workspace(
        self,
        user_id: str,
        course_id: str,
        chapters: List[str],
        *,
        language: str = "",
    ) -> ProjectStudioWorkspace:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        state = self.get_project_state(clean_uid, course_id, language=lang)
        meta = self._resolve_mode_metadata(course_id, course, language=lang)
        chap_descs = [
            {"chapter": str(ch).strip(), "sections": [], "doc_ids": [], "units": []}
            for ch in (chapters or [])
            if str(ch).strip()
        ]
        if state.workspace is None:
            course_label = str(course.get("title") or course_id).strip()
            ws = self._create_workspace_from_chapters(
                user_id=clean_uid,
                course_id=course_id,
                title=tr(lang, f"Dự án: {course_label}", f"Project: {course_label}"),
                summary="",
                category=meta["category"],
                chapters=chap_descs,
                custom_title_authored=False,
                custom_summary_authored=False,
                language=lang,
            )
            state.workspace = ws
            state.chapter_links = list(ws.chapter_links)
            state.enabled = True
            state.frozen = False
            state.selection_mode = "custom"
            self._save_state(course_id, clean_uid, state)
            return ws

        fake_syl = {
            "table_of_contents": {ch["chapter"]: [] for ch in chap_descs},
            "units": [],
        }
        updated = self.sync_milestones_with_syllabus(
            clean_uid,
            course_id,
            syllabus=fake_syl,
            force_state=state,
            language=lang,
        )
        assert updated.workspace is not None
        return updated.workspace

    def get_workspace(
        self,
        user_id: str,
        course_id: str,
        *,
        language: str = "",
    ) -> Optional[ProjectStudioWorkspace]:
        state = self.get_project_state(user_id, course_id, language=language)
        if not state.enabled and state.frozen:
            return None
        return state.workspace

    def sync_chapter_progress(
        self,
        user_id: str,
        course_id: str,
        chapter_name: str,
        learned_concepts: List[str],
        *,
        language: str = "",
    ) -> ProjectStudioWorkspace:
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        state = self.get_project_state(clean_uid, course_id, language=lang)
        if state.workspace is None:
            return self.create_or_sync_workspace(clean_uid, course_id, [chapter_name], language=lang)
        learned_low = {str(c).strip().lower() for c in (learned_concepts or []) if str(c).strip()}
        for ms in state.workspace.milestones:
            if ms.linked_chapter.strip().lower() == str(chapter_name or "").strip().lower():
                has_local_work = bool(ms.revisions) or any(
                    bool(str(d.draft_content or "").strip()) or bool(d.citations)
                    for d in ms.deliverables
                )
                is_untouched = (not has_local_work) and (ms.status not in {"in_progress", "submitted"})
                req = {c.strip().lower() for c in ms.required_concept_ids if c.strip()}
                if (not req or req.issubset(learned_low)) and is_untouched:
                    ms.status = "completed"
                elif (req & learned_low) and ms.status in {"locked", "available"}:
                    ms.status = "in_progress"
        completed_cnt = sum(1 for m in state.workspace.milestones if m.status == "completed")
        total_cnt = len(state.workspace.milestones)
        state.workspace.completion_percent = round((completed_cnt / total_cnt) * 100.0, 1) if total_cnt else 0.0
        self._hydrate_milestone_badges(clean_uid, state.workspace)
        self._save_state(course_id, clean_uid, state)
        return state.workspace

    @staticmethod
    def _recalculate_completion(workspace: ProjectStudioWorkspace) -> None:
        total_cnt = len(workspace.milestones)
        completed_cnt = sum(1 for m in workspace.milestones if m.status == "completed")
        workspace.completion_percent = round((completed_cnt / total_cnt) * 100.0, 1) if total_cnt else 0.0

    @staticmethod
    def _normalize_citations(raw_citations: Optional[Sequence[Any]]) -> List[DeliverableCitation]:
        out: List[DeliverableCitation] = []
        for idx, item in enumerate(raw_citations or []):
            if isinstance(item, DeliverableCitation):
                cid = str(item.citation_id or "").strip() or f"cit_{uuid.uuid4().hex[:8]}"
                out.append(item.model_copy(update={"citation_id": cid}))
            elif isinstance(item, dict):
                payload = dict(item)
                payload["citation_id"] = str(payload.get("citation_id") or "").strip() or f"cit_{idx}_{uuid.uuid4().hex[:6]}"
                out.append(DeliverableCitation.model_validate(payload))
        return out

    def save_draft(
        self,
        user_id: str,
        course_id: str,
        milestone_id: str,
        deliverable_id: str,
        *,
        draft_content: str,
        citations: Optional[List[Any]] = None,
        project_id: str = "",
        language: str = "",
    ) -> ProjectStudioWorkspace:
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        state = self.get_project_state(clean_uid, course_id, language=lang)
        ws = state.workspace
        if ws is None:
            raise ResourceNotFoundError(f"Project workspace not found for course: {course_id}")
        if project_id and ws.project_id != project_id:
            raise ResourceNotFoundError(f"Project workspace mismatch: {project_id}")

        clean_mid = str(milestone_id or "").strip()
        ms = next((m for m in ws.milestones if m.milestone_id == clean_mid), None)
        if ms is None:
            raise ResourceNotFoundError(f"Milestone not found: {clean_mid}")

        clean_did = str(deliverable_id or "").strip()
        target_deliv: Optional[ProjectDeliverable] = None
        if clean_did:
            target_deliv = next((d for d in ms.deliverables if d.deliverable_id == clean_did), None)
        elif len(ms.deliverables) == 1:
            target_deliv = ms.deliverables[0]
        if target_deliv is None:
            raise ResourceNotFoundError(f"Deliverable not found: {clean_did}")

        now_ms = int(time.time() * 1000)
        new_draft = str(draft_content if draft_content is not None else "")
        draft_changed = new_draft != target_deliv.draft_content
        citations_changed = False

        if citations is not None:
            norm_new_cits = self._normalize_citations(citations)
            old_sigs = [
                (c.source_file.strip(), c.section_name.strip(), c.page_number, c.quote.strip())
                for c in target_deliv.citations
            ]
            new_sigs = [
                (c.source_file.strip(), c.section_name.strip(), c.page_number, c.quote.strip())
                for c in norm_new_cits
            ]
            citations_changed = new_sigs != old_sigs
            target_deliv.citations = norm_new_cits

        if (target_deliv.is_verified or ms.status in {"completed", "submitted"}) and (draft_changed or citations_changed):
            target_deliv.is_verified = False
            ms.status = "in_progress"
        elif ms.status in {"locked", "available"} and (new_draft.strip() or target_deliv.citations):
            ms.status = "in_progress"

        target_deliv.draft_content = new_draft
        target_deliv.updated_at_ms = now_ms
        ws.active_milestone_id = ms.milestone_id
        self._recalculate_completion(ws)
        ws.updated_at_ms = now_ms
        self._hydrate_milestone_badges(clean_uid, ws)
        saved = self._save_state(course_id, clean_uid, state)
        assert saved.workspace is not None
        return saved.workspace

    def pin_building_block(
        self,
        user_id: str,
        course_id: str,
        block: ProjectBuildingBlock | Dict[str, Any],
        *,
        project_id: str = "",
        language: str = "",
    ) -> ProjectStudioWorkspace:
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        state = self.get_project_state(clean_uid, course_id, language=lang)
        ws = state.workspace
        if ws is None:
            raise ResourceNotFoundError(f"Project workspace not found for course: {course_id}")
        if project_id and ws.project_id != project_id:
            raise ResourceNotFoundError(f"Project workspace mismatch: {project_id}")

        now_ms = int(time.time() * 1000)
        if isinstance(block, ProjectBuildingBlock):
            parsed = block.model_copy(
                update={
                    "block_id": str(block.block_id or "").strip() or f"blk_{uuid.uuid4().hex[:8]}",
                    "created_at_ms": int(block.created_at_ms or now_ms),
                }
            )
        elif isinstance(block, dict):
            payload = dict(block)
            payload["block_id"] = str(payload.get("block_id") or "").strip() or f"blk_{uuid.uuid4().hex[:8]}"
            payload["created_at_ms"] = int(payload.get("created_at_ms") or now_ms)
            raw_kind = str(payload.get("kind") or "excerpt").strip()
            if raw_kind not in _ALLOWED_BUILDING_BLOCK_KINDS:
                raise ValidationError(f"Unsupported building block kind: {raw_kind}")
            raw_surf = str(payload.get("source_surface") or "project").strip()
            if raw_surf not in _ALLOWED_BUILDING_BLOCK_SURFACES:
                raise ValidationError(f"Unsupported building block source_surface: {raw_surf}")
            parsed = ProjectBuildingBlock.model_validate(payload)
        else:
            raise ValidationError("Invalid building block payload.")

        if not str(parsed.title or "").strip():
            raise ValidationError("Building block title cannot be empty.")

        existing_idx = next((i for i, b in enumerate(ws.building_blocks) if b.block_id == parsed.block_id), -1)
        if existing_idx >= 0:
            ws.building_blocks[existing_idx] = parsed
        else:
            dup = next(
                (
                    b
                    for b in ws.building_blocks
                    if b.kind == parsed.kind
                    and b.title.strip().lower() == parsed.title.strip().lower()
                    and b.content.strip() == parsed.content.strip()
                    and b.latex.strip() == parsed.latex.strip()
                ),
                None,
            )
            if dup is None:
                ws.building_blocks.append(parsed)

        ws.updated_at_ms = now_ms
        saved = self._save_state(course_id, clean_uid, state)
        assert saved.workspace is not None
        return saved.workspace

    def unpin_building_block(
        self,
        user_id: str,
        course_id: str,
        block_id: str,
        *,
        project_id: str = "",
        language: str = "",
    ) -> ProjectStudioWorkspace:
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        clean_bid = str(block_id or "").strip()
        if not clean_bid:
            raise ValidationError("Building block ID is required.")
        state = self.get_project_state(clean_uid, course_id, language=lang)
        ws = state.workspace
        if ws is None:
            raise ResourceNotFoundError(f"Project workspace not found for course: {course_id}")
        if project_id and ws.project_id != project_id:
            raise ResourceNotFoundError(f"Project workspace mismatch: {project_id}")

        ws.building_blocks = [b for b in ws.building_blocks if b.block_id != clean_bid]
        ws.updated_at_ms = int(time.time() * 1000)
        saved = self._save_state(course_id, clean_uid, state)
        assert saved.workspace is not None
        return saved.workspace

    # ------------------------------------------------------------------
    # Stage 3: 2-Stage Grounded Critique, SymPy, Anti-Spoiler & Feedback
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_chunk_text(raw_text: str) -> str:
        text = str(raw_text or "").strip()
        if text.startswith("[Pedagogical Context:") and "]\n\n" in text:
            text = text.split("]\n\n", 1)[1].strip() or text
        return text

    @staticmethod
    def _tokenize_meaningful(text: str) -> set[str]:
        tokens = re.findall(r"[0-9a-zA-ZÀ-ỹ_]{2,}", normalize_evidence_text(text))
        return {t for t in tokens if t not in _STOPWORDS and len(t) >= 2}

    def _retrieve_milestone_source_chunks(
        self,
        *,
        user_id: str,
        course_id: str,
        course: Dict[str, Any],
        workspace: Optional[ProjectStudioWorkspace],
        milestone: ProjectMilestone,
    ) -> List[Dict[str, Any]]:
        doc_ids: List[str] = []
        if workspace is not None:
            for lk in workspace.chapter_links:
                if lk.chapter_name.strip().lower() == milestone.linked_chapter.strip().lower():
                    d = str(lk.document_name or "").strip()
                    if d and not d.startswith("course::") and d not in doc_ids:
                        doc_ids.append(d)
        if hasattr(self.graph_store, "get_course_doc_ids"):
            try:
                for d in (self.graph_store.get_course_doc_ids(course_id) or []):
                    ds = str(d or "").strip()
                    if ds and ds not in doc_ids:
                        doc_ids.append(ds)
            except Exception:
                pass
        for d in (course.get("documents") or []):
            if isinstance(d, dict):
                ds = str(d.get("doc_id") or "").strip()
                if ds and ds not in doc_ids:
                    doc_ids.append(ds)

        chunks: List[Dict[str, Any]] = []
        seen_texts: set[str] = set()
        chap_low = milestone.linked_chapter.strip().lower()
        sec_lows = {s.strip().lower() for s in milestone.linked_sections if s.strip()}

        def _extract_subsection_texts(meta_obj: Dict[str, Any]) -> List[str]:
            raw_subs = meta_obj.get("subsections_json")
            if isinstance(raw_subs, str) and raw_subs.strip():
                try:
                    raw_subs = json.loads(raw_subs)
                except Exception:
                    raw_subs = []
            if not isinstance(raw_subs, list):
                return []
            extras: List[str] = []
            for sub in raw_subs:
                if not isinstance(sub, dict):
                    continue
                for k in ("raw_text", "markdown", "title"):
                    val = self._clean_chunk_text(str(sub.get(k) or ""))
                    if val and val not in extras:
                        extras.append(val)
            return extras

        def _append_chunk(raw_rec: Dict[str, Any], default_doc: str = "", *, is_fallback: bool = False) -> None:
            if not isinstance(raw_rec, dict):
                return
            meta = raw_rec.get("metadata") if isinstance(raw_rec.get("metadata"), dict) else {}
            if str(meta.get("type") or "").strip().lower() == "curriculum_group":
                return
            clean_txt = self._clean_chunk_text(str(raw_rec.get("page_content") or raw_rec.get("text") or ""))
            if not clean_txt:
                return
            norm_key = clean_txt[:200]
            if norm_key in seen_texts:
                return
            seen_texts.add(norm_key)
            sec_name = str(
                meta.get("section")
                or meta.get("Section")
                or raw_rec.get("section")
                or (milestone.linked_sections[0] if milestone.linked_sections else milestone.linked_chapter)
            ).strip()
            raw_page = meta.get("start_page") or meta.get("page") or raw_rec.get("page")
            page_num: Optional[int] = None
            if raw_page is not None:
                try:
                    p_int = int(raw_page)
                    if p_int >= 0:
                        page_num = p_int
                except (TypeError, ValueError):
                    page_num = None
            chunks.append(
                {
                    "text": clean_txt,
                    "section": sec_name,
                    "page": page_num,
                    "source_file": str(meta.get("source") or raw_rec.get("source_file") or default_doc),
                    "is_fallback": is_fallback,
                    "extra_texts": _extract_subsection_texts(meta),
                }
            )

        if self.vector_store is not None:
            for doc_id in doc_ids:
                doc_hits = 0
                if hasattr(self.vector_store, "get_section_exact"):
                    for sec in milestone.linked_sections:
                        try:
                            recs = self.vector_store.get_section_exact(doc_id, sec) or []
                            for r in recs:
                                _append_chunk(r, doc_id)
                                doc_hits += 1
                        except Exception:
                            pass
                    if doc_hits == 0:
                        try:
                            recs = self.vector_store.get_section_exact(doc_id, "") or []
                            for r in recs:
                                meta = (r.get("metadata") or {}) if isinstance(r, dict) else {}
                                r_chap = str(meta.get("Chapter") or meta.get("chapter") or "").strip().lower()
                                r_sec = str(meta.get("section") or meta.get("Section") or "").strip().lower()
                                if (not chap_low or not r_chap or r_chap == chap_low or r_sec in sec_lows):
                                    _append_chunk(r, doc_id)
                                    doc_hits += 1
                        except Exception:
                            pass
                if doc_hits == 0 and hasattr(self.vector_store, "get_all_sections_for_file"):
                    try:
                        recs = self.vector_store.get_all_sections_for_file(doc_id) or []
                        matched = []
                        for r in recs:
                            meta = (r.get("metadata") or {}) if isinstance(r, dict) else {}
                            r_chap = str(meta.get("Chapter") or meta.get("chapter") or "").strip().lower()
                            r_sec = str(meta.get("section") or meta.get("Section") or "").strip().lower()
                            if (r_chap and r_chap == chap_low) or (r_sec and r_sec in sec_lows):
                                matched.append(r)
                        for r in (matched or recs):
                            _append_chunk(r, doc_id)
                            doc_hits += 1
                    except Exception:
                        pass
                if doc_hits == 0 and hasattr(self.vector_store, "probe_candidate_sections"):
                    try:
                        query = f"{milestone.linked_chapter} {' '.join(milestone.acceptance_criteria)}".strip()
                        probed = self.vector_store.probe_candidate_sections(query, target_file=doc_id, limit=4) or []
                        for r in probed:
                            _append_chunk(r, doc_id)
                    except Exception:
                        pass

        # Supplement / offline fallback from syllabus units, graph concepts, and milestone-relevant blocks
        syl = self.graph_store.get_course_syllabus(course_id) if hasattr(self.graph_store, "get_course_syllabus") else None
        if isinstance(syl, dict):
            for u in (syl.get("units") or []):
                if not isinstance(u, dict):
                    continue
                u_chap = str(u.get("chapter") or "").strip().lower()
                if chap_low and u_chap and u_chap != chap_low:
                    continue
                u_sec = str(u.get("title") or milestone.linked_chapter).strip()
                parts = [
                    str(u.get("title") or "").strip(),
                    str(u.get("macro_context") or "").strip(),
                    " ".join(str(b).strip() for b in (u.get("teaching_beats") or []) if str(b).strip()),
                ]
                combined = " — ".join(p for p in parts if p)
                if combined:
                    _append_chunk({"text": combined, "section": u_sec, "page": None, "source_file": f"course::{course_id}"})

        if not chunks and hasattr(self.graph_store, "_concepts_store"):
            try:
                c_store = self.graph_store._concepts_store() or {}
                for cid in milestone.required_concept_ids:
                    c_obj = c_store.get(cid)
                    if isinstance(c_obj, dict):
                        desc = str(c_obj.get("description") or "").strip()
                        lbl = str(c_obj.get("display_label") or c_obj.get("canonical_name") or cid).strip()
                        txt = f"{lbl}: {desc}" if desc else lbl
                        _append_chunk(
                            {
                                "text": txt,
                                "section": milestone.linked_sections[0] if milestone.linked_sections else milestone.linked_chapter,
                                "page": None,
                                "source_file": f"course::{course_id}",
                            }
                        )
            except Exception:
                pass

        if workspace is not None:
            for blk in workspace.building_blocks:
                if blk.milestone_id in {None, "", milestone.milestone_id}:
                    txt = " | ".join(p for p in (blk.title, blk.latex, blk.content) if str(p or "").strip())
                    if txt:
                        _append_chunk(
                            {
                                "text": txt,
                                "section": blk.section_ref or (milestone.linked_sections[0] if milestone.linked_sections else milestone.linked_chapter),
                                "page": blk.page_number,
                                "source_file": blk.source_file or f"course::{course_id}",
                            },
                            is_fallback=True,
                        )

        if not chunks:
            fallback_txt = " | ".join(
                p
                for p in (
                    milestone.linked_chapter,
                    ", ".join(milestone.linked_sections),
                    milestone.description,
                    ", ".join(milestone.required_concept_ids),
                )
                if str(p or "").strip()
            )
            if fallback_txt:
                chunks.append(
                    {
                        "text": fallback_txt,
                        "section": milestone.linked_sections[0] if milestone.linked_sections else milestone.linked_chapter,
                        "page": None,
                        "source_file": f"course::{course_id}",
                        "is_fallback": True,
                        "extra_texts": [],
                    }
                )
        return chunks

    def _collect_course_citation_sources(
        self,
        *,
        course_id: str,
        course: Dict[str, Any],
        workspace: Optional[ProjectStudioWorkspace],
        milestone: ProjectMilestone,
        source_chunks: List[Dict[str, Any]],
    ) -> Tuple[set[str], set[str], List[str]]:
        known_files: set[str] = set()
        known_sections: set[str] = set()
        citation_texts: List[str] = []
        seen_texts: set[str] = set()
        doc_ids: List[str] = []

        def _add_file(val: Any) -> None:
            s = str(val or "").strip()
            if not s:
                return
            known_files.add(s.lower())
            base = os.path.basename(s).strip().lower()
            if base:
                known_files.add(base)

        def _add_section(val: Any) -> None:
            s = str(val or "").strip().lower()
            if s:
                known_sections.add(s)

        def _add_text(val: Any) -> None:
            clean = self._clean_chunk_text(str(val or ""))
            if not clean or clean in seen_texts:
                return
            seen_texts.add(clean)
            citation_texts.append(clean)

        _add_file(f"course::{course_id}")
        for d in (course.get("documents") or []):
            if isinstance(d, dict):
                did = str(d.get("doc_id") or "").strip()
                if did:
                    _add_file(did)
                    if did not in doc_ids:
                        doc_ids.append(did)
                _add_file(d.get("display_name"))

        if hasattr(self.graph_store, "get_course_doc_ids"):
            try:
                for did in (self.graph_store.get_course_doc_ids(course_id) or []):
                    ds = str(did or "").strip()
                    if ds:
                        _add_file(ds)
                        if ds not in doc_ids:
                            doc_ids.append(ds)
            except Exception:
                pass

        for sec in milestone.linked_sections:
            _add_section(sec)
        _add_section(milestone.linked_chapter)

        if workspace is not None:
            for lk in workspace.chapter_links:
                _add_file(lk.document_name)
                _add_section(lk.chapter_name)
                for sec in lk.section_names:
                    _add_section(sec)

        if hasattr(self.graph_store, "get_course_syllabus"):
            try:
                syl = self.graph_store.get_course_syllabus(course_id)
                if isinstance(syl, dict):
                    toc = syl.get("table_of_contents")
                    if isinstance(toc, dict):
                        for ch_name, secs in toc.items():
                            _add_section(ch_name)
                            if isinstance(secs, list):
                                for s in secs:
                                    _add_section(s)
                    for u in (syl.get("units") or []):
                        if isinstance(u, dict):
                            _add_section(u.get("chapter"))
                            _add_section(u.get("title"))
                            for sl in (u.get("source_slices") or []):
                                if isinstance(sl, dict):
                                    _add_file(sl.get("doc_id"))
                                    _add_section(sl.get("section"))
            except Exception:
                pass

        if hasattr(self.graph_store, "get_table_of_contents"):
            for did in doc_ids:
                try:
                    toc = self.graph_store.get_table_of_contents(did)
                    if isinstance(toc, dict):
                        for ch_name, secs in toc.items():
                            _add_section(ch_name)
                            if isinstance(secs, list):
                                for s in secs:
                                    _add_section(s)
                except Exception:
                    pass

        for ch in source_chunks:
            if ch.get("is_fallback"):
                continue
            _add_file(ch.get("source_file"))
            _add_section(ch.get("section"))
            _add_text(ch.get("text"))
            for ext in (ch.get("extra_texts") or []):
                _add_text(ext)

        if self.vector_store is not None:
            for did in doc_ids:
                recs: List[Dict[str, Any]] = []
                if hasattr(self.vector_store, "get_all_sections_for_file"):
                    try:
                        recs = self.vector_store.get_all_sections_for_file(did) or []
                    except Exception:
                        recs = []
                elif hasattr(self.vector_store, "get_section_exact"):
                    try:
                        recs = self.vector_store.get_section_exact(did, "") or []
                    except Exception:
                        recs = []
                for r in recs:
                    if not isinstance(r, dict):
                        continue
                    meta = r.get("metadata") if isinstance(r.get("metadata"), dict) else {}
                    if str(meta.get("type") or "").strip().lower() == "curriculum_group":
                        continue
                    _add_file(meta.get("source") or r.get("source_file") or did)
                    _add_section(meta.get("section") or meta.get("Section") or r.get("section"))
                    _add_text(r.get("page_content") or r.get("text"))
                    raw_subs = meta.get("subsections_json")
                    if isinstance(raw_subs, str) and raw_subs.strip():
                        try:
                            raw_subs = json.loads(raw_subs)
                        except Exception:
                            raw_subs = []
                    if isinstance(raw_subs, list):
                        for sub in raw_subs:
                            if isinstance(sub, dict):
                                for k in ("raw_text", "markdown", "title"):
                                    _add_text(sub.get(k))

        return known_files, known_sections, citation_texts

    @staticmethod
    def _is_math_unit(unit: str) -> bool:
        u = str(unit or "").strip()
        if not u:
            return False
        if u in {"+", "-", "*", "/", "^"}:
            return True
        if re.fullmatch(r"[a-zA-Z]{3,}(?:[/-][a-zA-Z]{3,})+", u):
            parts = re.split(r"[/-]", u.lower())
            if not all(p in _MATH_NAMES for p in parts):
                return False
        if any(c in u for c in "0123456789+-*/^_\\()[]{}"):
            return True
        if len(u) == 1 and u.isascii() and u.isalpha():
            return True
        if len(u) == 2 and u.isascii() and u.isalpha() and u.lower() not in _PROSE_WORDS_2:
            return True
        return u.lower() in _MATH_NAMES

    @classmethod
    def _scan_math_side(cls, seg: str, *, reverse: bool) -> Tuple[str, int]:
        n = len(seg)
        if not n:
            return ("", 0 if reverse else 0)
        if reverse:
            i = n
            best_start = n
            while i > 0:
                while i > 0 and seg[i - 1].isspace():
                    i -= 1
                if i <= 0:
                    break
                ch_end = seg[i - 1]
                if ch_end in ",;:?!([{=":
                    break
                if ch_end == "." and not (i - 2 >= 0 and seg[i - 2].isdigit() and i < n and seg[i].isdigit()):
                    break
                unit_end = i
                depth = 0
                while i > 0:
                    ch = seg[i - 1]
                    if ch in ")]}":
                        depth += 1
                        i -= 1
                        continue
                    if ch in "([{":
                        if depth == 0:
                            break
                        depth -= 1
                        i -= 1
                        continue
                    if depth == 0:
                        if ch.isspace() or ch in ",;:?!=":
                            break
                        if ch == "." and not (i - 2 >= 0 and seg[i - 2].isdigit() and i < n and seg[i].isdigit()):
                            break
                    i -= 1
                if depth != 0:
                    break
                unit = seg[i:unit_end]
                if not cls._is_math_unit(unit):
                    break
                best_start = i
            if best_start >= n:
                return "", n
            raw = seg[best_start:].strip()
            lead_op = re.match(r"^(?:[+*/^]+\s*|-\s+)", raw)
            if lead_op:
                best_start += lead_op.end()
                raw = raw[lead_op.end():].strip()
            if not raw:
                return "", n
            return raw, best_start

        i = 0
        while i < n and seg[i].isspace():
            i += 1
        first_start = i
        best_end = i
        while i < n:
            while i < n and seg[i].isspace():
                i += 1
            if i >= n:
                break
            ch_start = seg[i]
            if ch_start in ",;:?!)]}=":
                break
            if ch_start == "." and not (i + 1 < n and seg[i + 1].isdigit()):
                break
            depth = 0
            unit_start = i
            while i < n:
                ch = seg[i]
                if ch in "([{":
                    depth += 1
                    i += 1
                    continue
                if ch in ")]}":
                    if depth == 0:
                        break
                    depth -= 1
                    i += 1
                    continue
                if depth == 0:
                    if ch.isspace() or ch in ",;:?!=":
                        break
                    if ch == "." and not (i + 1 < n and seg[i + 1].isdigit()):
                        break
                i += 1
            if depth != 0:
                break
            unit = seg[unit_start:i]
            if not cls._is_math_unit(unit):
                break
            best_end = i
        if best_end <= first_start:
            return "", 0
        raw = seg[first_start:best_end].strip()
        trail_op = re.search(r"\s*[+\-*/^]+$", raw)
        if trail_op:
            raw = raw[:trail_op.start()].strip()
            best_end = first_start + len(raw)
        if not raw:
            return "", 0
        return raw, best_end

    @classmethod
    def _extract_equations(cls, text: str) -> List[Tuple[str, str, str]]:
        """Extract ``(raw_eq, lhs, rhs)`` tuples from inline/block math and inline prose equations."""
        raw = str(text or "")
        if not raw:
            return []
        eq_pat = re.compile(r"(?<![!<>=:])=(?![=>])")
        out: List[Tuple[str, str, str]] = []
        seen: set[str] = set()

        def _record(lhs: str, rhs: str) -> None:
            l_clean = lhs.strip().rstrip(".,;")
            r_clean = rhs.strip().rstrip(".,;")
            if not l_clean or not r_clean:
                return
            eq_str = f"{l_clean} = {r_clean}"
            if eq_str not in seen:
                seen.add(eq_str)
                out.append((eq_str, l_clean, r_clean))

        # 1. Extract explicit $$...$$ and $...$ spans containing '='
        for blk in re.findall(r"\$\$([\s\S]+?)\$\$|\$([^$\n]+?)\$", raw):
            span = (blk[0] or blk[1] or "").strip()
            if "=" not in span:
                continue
            for sub_line in span.splitlines():
                sub_clean = sub_line.strip().rstrip(".,;")
                if not sub_clean or "=" not in sub_clean:
                    continue
                for m in eq_pat.finditer(sub_clean):
                    lhs, _ = cls._scan_math_side(sub_clean[:m.start()], reverse=True)
                    rhs, _ = cls._scan_math_side(sub_clean[m.end():], reverse=False)
                    if lhs and rhs:
                        _record(lhs, rhs)

        # 2. Scan remaining prose lines (keeping non-'=' $...$ contents so split $lhs$ = $rhs$ works)
        def _replace_dollar(match: re.Match[str]) -> str:
            inner = (match.group(1) if match.group(1) is not None else match.group(2)) or ""
            if "=" in inner:
                return " ; "
            return f" {inner} "

        prose_text = re.sub(r"\$\$([\s\S]+?)\$\$|\$([^$\n]+?)\$", _replace_dollar, raw)
        for line in prose_text.splitlines():
            if "=" not in line:
                continue
            for m in eq_pat.finditer(line):
                lhs, _ = cls._scan_math_side(line[:m.start()], reverse=True)
                rhs, _ = cls._scan_math_side(line[m.end():], reverse=False)
                if lhs and rhs:
                    _record(lhs, rhs)

        return out

    @staticmethod
    def _is_definition_lhs(lhs: str) -> bool:
        s = str(lhs or "").strip().replace("$", "")
        if not s:
            return False
        s_no_sub = re.sub(r"_\{[^{}]*\}", "", s)
        s_no_sub = re.sub(r"_[a-zA-Z0-9]+", "", s_no_sub).strip()
        if not s_no_sub:
            return False
        if re.search(r"[+\-*/^]|\\frac|\\sqrt|\\det|\\nabla", s_no_sub):
            return False
        func_m = re.match(r"^\\?([a-zA-Z]+)\s*\(", s_no_sub)
        if func_m and func_m.group(1).lower() in _MATH_NAMES:
            return False
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", s_no_sub):
            return False
        return bool(
            re.fullmatch(
                r"(?:\\[a-zA-Z]+|[a-zA-Z][a-zA-Z0-9]*|[a-zA-Z]\s+[a-zA-Z])(?:\([a-zA-Z0-9_,\s]+\))?",
                s_no_sub,
            )
        )

    @staticmethod
    def _extract_balanced_group(text: str, pos: int, open_ch: str, close_ch: str) -> Tuple[Optional[str], int]:
        if pos >= len(text) or text[pos] != open_ch:
            return None, pos
        depth = 0
        i = pos
        while i < len(text):
            if text[i] == open_ch:
                depth += 1
            elif text[i] == close_ch:
                depth -= 1
                if depth == 0:
                    return text[pos + 1 : i], i + 1
            i += 1
        return None, pos

    @classmethod
    def _read_derivative_operand(cls, text: str, start: int) -> Tuple[Optional[str], int]:
        pos = start
        n = len(text)
        while pos < n and text[pos].isspace():
            pos += 1
        if pos >= n:
            return None, start
        if text[pos] in "([{":
            close_map = {"(": ")", "[": "]", "{": "}"}
            return cls._extract_balanced_group(text, pos, text[pos], close_map[text[pos]])
        depth = 0
        i = pos
        while i < n:
            ch = text[i]
            if ch in "([{":
                depth += 1
                i += 1
                continue
            if ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
                i += 1
                continue
            if depth == 0:
                if ch in "+-":
                    if i > pos:
                        break
                elif ch in "=,;":
                    break
            i += 1
        raw = text[pos:i].strip()
        return (raw or None), i

    @staticmethod
    def _normalize_subscripted_identifiers(expr: str) -> str:
        s = re.sub(r"([a-zA-Z]+)_\{([a-zA-Z0-9]+)\}", r"\1_\2", str(expr or ""))

        def _sub_trailing_digits(m: re.Match[str]) -> str:
            start = m.start()
            letters, digits = m.group(1), m.group(2)
            if start > 0 and s[start - 1].isdigit() and letters.lower() == "e":
                return m.group(0)
            return f"{letters}_{digits}"

        return re.sub(
            r"(?<![a-zA-Z_])([a-zA-Z]+)([0-9]+)(?![a-zA-Z0-9_])",
            _sub_trailing_digits,
            s,
        )

    @classmethod
    def _preprocess_math_for_sympy(cls, expr: str) -> str:
        s = str(expr or "").strip()
        if not s:
            return s
        s = re.sub(r"\\(?:left|right)", "", s)
        s = cls._normalize_subscripted_identifiers(s)
        try:
            import sympy as sp
            from runtime.react_tools import _parse_symbolic
        except Exception:
            return re.sub(r"\\lambda\b|\blambda\b", "lam_var", s)

        def _eval_diff(inner_raw: str, var_name: str, order_str: Optional[str]) -> Optional[str]:
            if not inner_raw or not var_name or var_name == "e":
                return None
            sanitized = re.sub(r"\\lambda\b|\blambda\b", "lam_var", inner_raw)
            sanitized = sanitized.replace("[", "(").replace("]", ")")
            inner_sym = _parse_symbolic(sanitized)
            if inner_sym is None:
                return None
            order = int(order_str) if order_str else 1
            diff_expr = sp.diff(inner_sym, sp.Symbol(var_name), order)
            return f"({diff_expr})"

        op_patterns = (
            re.compile(
                r"\\frac\s*\{\s*(?:d|\\partial)(?:\^(\d+))?\s*\}\s*\{\s*(?:d|\\partial)\s*([a-zA-Z])(?:\^\d+)?\s*\}"
            ),
            re.compile(r"(?<![a-zA-Z0-9_])d(?:\^(\d+))?\s*/\s*d([a-zA-Z])(?:\^\d+)?(?![a-zA-Z0-9_])"),
        )
        frac_start_re = re.compile(r"\\frac\s*\{")
        num_deriv_re = re.compile(r"^\s*(?:d|\\partial)(?:\^(\d+))?\s*([\s\S]+)$")
        den_deriv_re = re.compile(r"^\s*(?:d|\\partial)\s*([a-zA-Z])(?:\^\d+)?\s*$")

        for _ in range(8):
            replaced = False
            for pat in op_patterns:
                for m in pat.finditer(s):
                    operand, after = cls._read_derivative_operand(s, m.end())
                    if operand is None:
                        continue
                    diff_str = _eval_diff(operand, m.group(2), m.group(1))
                    if diff_str is not None:
                        s = f"{s[:m.start()]}{diff_str}{s[after:]}"
                        replaced = True
                        break
                if replaced:
                    break
            if replaced:
                continue

            for fm in frac_start_re.finditer(s):
                brace_pos = fm.end() - 1
                num, after_num = cls._extract_balanced_group(s, brace_pos, "{", "}")
                if num is None:
                    continue
                pos2 = after_num
                while pos2 < len(s) and s[pos2].isspace():
                    pos2 += 1
                den, after_den = cls._extract_balanced_group(s, pos2, "{", "}")
                if den is None:
                    continue
                dm = den_deriv_re.match(den)
                nm = num_deriv_re.match(num)
                if not dm or not nm:
                    continue
                operand, _ = cls._read_derivative_operand(nm.group(2), 0)
                if operand is None:
                    continue
                diff_str = _eval_diff(operand, dm.group(1), nm.group(1))
                if diff_str is not None:
                    s = f"{s[:fm.start()]}{diff_str}{s[after_den:]}"
                    replaced = True
                    break
            if not replaced:
                break

        s = re.sub(r"\\lambda\b|\blambda\b", "lam_var", s)
        return s

    def _verify_stem_math_detailed(
        self,
        *,
        draft_content: str,
        source_chunks: List[Dict[str, Any]],
        template_kind: MilestoneTemplateKind,
    ) -> Tuple[Optional[bool], str, bool]:
        text = str(draft_content or "")
        has_explicit_latex = bool(
            re.search(r"\$\$[\s\S]+?\$\$|\$[^$\n]+?\$|\\frac|\\sqrt", text)
        )
        student_eqs = self._extract_equations(text)
        source_eqs: List[Tuple[str, str, str]] = []
        for ch in source_chunks:
            if ch.get("is_fallback"):
                continue
            source_eqs.extend(self._extract_equations(str(ch.get("text") or "")))

        if template_kind == "argument_case":
            if not has_explicit_latex:
                return None, "", False
        elif template_kind != "stem_symbolic":
            has_non_def_eq = any(not self._is_definition_lhs(lhs) for _, lhs, _ in student_eqs)
            if not (has_explicit_latex or "^" in text or (source_eqs and has_non_def_eq)):
                return None, "", False

        try:
            import sympy as sp
            from runtime.react_tools import _parse_symbolic, check_math_equivalence
        except Exception:
            return None, "", False

        preprocessed_source_eqs = [
            (
                s_raw,
                re.sub(r"\s+", "", s_lhs).lower(),
                self._preprocess_math_for_sympy(s_lhs),
                self._preprocess_math_for_sympy(s_rhs),
            )
            for s_raw, s_lhs, s_rhs in source_eqs
        ]
        has_source_charpoly = any(
            bool(
                re.search(
                    r"(?:\\det|det)\s*\(\s*(?:[a-zA-Z]\s*-\s*(?:\\?lambda|lam_var)\s*(?:\*|\\cdot)?\s*[a-zA-Z]|(?:\\?lambda|lam_var)\s*(?:\*|\\cdot)?\s*[a-zA-Z]\s*-\s*[a-zA-Z])\s*\)",
                    s_lhs_e,
                    re.IGNORECASE,
                )
            )
            and check_math_equivalence(s_rhs_e, "0")
            for _, _, s_lhs_e, s_rhs_e in preprocessed_source_eqs
        )

        passed_checks = 0
        matched_source_eq = False
        for raw_eq, lhs, rhs in student_eqs:
            if has_source_charpoly:
                lhs_s = lhs.strip()
                rhs_s = rhs.strip()
                if (
                    re.fullmatch(r"(?:\\det|det)\s*\(\s*[a-zA-Z]\s*\)", lhs_s, re.IGNORECASE)
                    and re.fullmatch(r"\\?lambda", rhs_s, re.IGNORECASE)
                ) or (
                    re.fullmatch(r"\\?lambda", lhs_s, re.IGNORECASE)
                    and re.fullmatch(r"(?:\\det|det)\s*\(\s*[a-zA-Z]\s*\)", rhs_s, re.IGNORECASE)
                ):
                    return False, raw_eq, False

            lhs_eval = self._preprocess_math_for_sympy(lhs)
            rhs_eval = self._preprocess_math_for_sympy(rhs)
            if self._is_definition_lhs(lhs):
                # Definition / assignment: must match a source equation sharing LHS
                norm_lhs = re.sub(r"\s+", "", lhs).lower()
                matched_src = [s_rhs_e for _, s_norm_lhs, _, s_rhs_e in preprocessed_source_eqs if s_norm_lhs == norm_lhs]
                if matched_src:
                    if any(check_math_equivalence(rhs_eval, sr) for sr in matched_src):
                        passed_checks += 1
                        matched_source_eq = True
                    else:
                        return False, raw_eq, False
                continue

            matched_lhs_sources = [
                (s_lhs_e, s_rhs_e)
                for _, _, s_lhs_e, s_rhs_e in preprocessed_source_eqs
                if check_math_equivalence(lhs_eval, s_lhs_e)
            ]
            if matched_lhs_sources:
                if any(check_math_equivalence(rhs_eval, s_rhs_e) for _, s_rhs_e in matched_lhs_sources):
                    passed_checks += 1
                    matched_source_eq = True
                    continue
                lhs_sym_m = _parse_symbolic(lhs_eval)
                rhs_sym_m = _parse_symbolic(rhs_eval)
                if lhs_sym_m is not None and rhs_sym_m is not None and check_math_equivalence(lhs_eval, rhs_eval):
                    passed_checks += 1
                    continue
                return False, raw_eq, False

            lhs_sym = _parse_symbolic(lhs_eval)
            rhs_sym = _parse_symbolic(rhs_eval)
            if lhs_sym is not None and rhs_sym is not None:
                if check_math_equivalence(lhs_eval, rhs_eval):
                    passed_checks += 1
                else:
                    try:
                        diff_sym = sp.simplify(lhs_sym - rhs_sym)
                    except Exception:
                        diff_sym = None
                    if diff_sym == 0:
                        passed_checks += 1
                    else:
                        lhs_syms = lhs_sym.free_symbols
                        rhs_syms = rhs_sym.free_symbols
                        is_constant_mismatch = (
                            (not lhs_syms and not rhs_syms)
                            or (diff_sym is not None and not diff_sym.free_symbols)
                        )
                        is_same_symbol_non_identity = bool(lhs_syms) and (lhs_syms == rhs_syms)
                        if is_constant_mismatch or is_same_symbol_non_identity:
                            return False, raw_eq, False

        # Also check standalone math spans against source RHS expressions
        if passed_checks == 0 and preprocessed_source_eqs:
            for span_pair in re.findall(r"\$\$([\s\S]+?)\$\$|\$([^$\n]+?)\$", text):
                expr = (span_pair[0] or span_pair[1] or "").strip()
                if not expr or "=" in expr:
                    continue
                expr_eval = self._preprocess_math_for_sympy(expr)
                if any(check_math_equivalence(expr_eval, s_rhs_e) for _, _, _, s_rhs_e in preprocessed_source_eqs):
                    passed_checks += 1
                    matched_source_eq = True
                    break

        if passed_checks > 0:
            return True, "", matched_source_eq
        return None, "", matched_source_eq

    def _verify_stem_math(
        self,
        *,
        draft_content: str,
        source_chunks: List[Dict[str, Any]],
        template_kind: MilestoneTemplateKind,
    ) -> Tuple[Optional[bool], str]:
        verified, offending_eq, _ = self._verify_stem_math_detailed(
            draft_content=draft_content,
            source_chunks=source_chunks,
            template_kind=template_kind,
        )
        return verified, offending_eq

    _CLAUSE_NEGATION_RE = re.compile(
        r"\b(?:not|never|cannot|can't|isn't|aren't|doesn't|don't|didn't|neither|impossible|false|wrong|incorrect)\b"
        r"|!=|\\neq|≠|\b(?:không|khác|không thể|sai khi)\b",
        re.IGNORECASE,
    )
    _VI_NONZERO_PHRASE_RE = re.compile(r"\bkhác\s+(?:\$\s*0\s*\$|\$\s*không\s*\$|không\b|0\b)", re.IGNORECASE)
    _TERM_ALIAS_GROUPS: Tuple[Tuple[str, ...], ...] = (
        ("eigenvector", "vector riêng", "vectơ riêng"),
        ("eigenvalue", "trị riêng", "giá trị riêng"),
    )
    _CONCEPT_CANONICAL_HINTS: Dict[str, str] = {
        "vector riêng": "Eigenvector",
        "vectơ riêng": "Eigenvector",
        "trị riêng": "Eigenvalue",
        "giá trị riêng": "Eigenvalue",
    }

    @classmethod
    def _is_negated_clause(cls, cl: str) -> bool:
        # In Vietnamese, "khác 0" / "khác không" / "khác $0$" means "non-zero",
        # and "vector không" / "vectơ không" means "zero vector", not clause negation.
        masked = cls._VI_NONZERO_PHRASE_RE.sub(" ", cl)
        masked = re.sub(r"\b(?:vector|vectơ)\s+không\b", "vector 0", masked, flags=re.IGNORECASE)
        return bool(cls._CLAUSE_NEGATION_RE.search(masked))

    @classmethod
    def _nonzero_term_variants(cls, term: str) -> Tuple[str, ...]:
        low = term.strip().lower()
        for grp in cls._TERM_ALIAS_GROUPS:
            if low in grp:
                return grp
        return (term.strip(),)

    def _detect_deterministic_contradiction(
        self,
        *,
        draft_content: str,
        source_texts: Sequence[str],
        lang: Literal["vi", "en"],
    ) -> Tuple[bool, str, str, str]:
        """Detect affirmative draft claims that directly contradict textbook source statements."""
        raw_draft = str(draft_content or "").strip()
        if not raw_draft or not source_texts:
            return False, "", "", ""
        source_joined = "\n".join(str(t or "") for t in source_texts if str(t or "").strip())
        if not source_joined:
            return False, "", "", ""

        clauses: List[str] = []
        for line in raw_draft.splitlines():
            clean_line = line.strip()
            if not clean_line:
                continue
            for sent in re.split(r"(?<=[.!?;\n])\s+", clean_line):
                s = sent.strip()
                if s:
                    clauses.append(s)

        # 1. Non-zero entity / variable asserted to be zero (e.g., "non-zero eigenvector v" vs "eigenvector is ... zero vector v = 0")
        article_stopwords = {"a", "an", "in", "on", "of", "to", "or", "is"}
        vi_non_term_stopwords = {
            "cho", "với", "tại", "khi", "nếu", "mà", "của", "nên", "thì", "như",
            "hoặc", "hay", "các", "một", "hai", "bởi", "theo", "trong", "ngoài",
            "trên", "dưới", "còn", "từ", "đến", "có", "là", "bằng", "sau", "trước",
            "khác", "không", "tức", "nhưng", "vì", "do",
        }
        nonzero_terms: List[Tuple[str, str]] = []
        for m_nz in re.finditer(
            r"\bnon-?zero\s+([a-zA-Z]{3,})(?:\s+(?:\$([a-zA-Z])\$|([a-zA-Z])\b))?",
            source_joined,
            re.IGNORECASE,
        ):
            term = m_nz.group(1)
            raw_sym = (m_nz.group(2) or m_nz.group(3) or "").strip()
            var_sym = "" if raw_sym.lower() in article_stopwords else raw_sym
            nonzero_terms.append((term, var_sym))
        for m_vi_nz in re.finditer(
            r"\b(vector\s+riêng|vectơ\s+riêng|trị\s+riêng|giá\s+trị\s+riêng|[a-zA-Z]{3,})"
            r"(?:\s+(?:\$([a-zA-Z])\$|([a-zA-Z])\b))?\s+khác\s+(?:\$\s*0\s*\$|\$\s*không\s*\$|không\b|0\b)"
            r"(?:\s+(?:\$([a-zA-Z])\$|([a-zA-Z])\b))?",
            source_joined,
            re.IGNORECASE,
        ):
            term = re.sub(r"\s+", " ", m_vi_nz.group(1)).strip()
            if term.lower() in article_stopwords or term.lower() in vi_non_term_stopwords:
                continue
            raw_sym = (
                m_vi_nz.group(2)
                or m_vi_nz.group(3)
                or m_vi_nz.group(4)
                or m_vi_nz.group(5)
                or ""
            ).strip()
            var_sym = "" if raw_sym.lower() in article_stopwords else raw_sym
            nonzero_terms.append((term, var_sym))
        eigenvector_terms = {"eigenvector", "vector riêng", "vectơ riêng"}
        fallback_eigenvec_sym = ""
        for m_ev_sym in re.finditer(
            r"(?:^|[^a-zA-Z])[A-Z]\s*(?:\*|\\cdot)?\s*([a-zA-Z])\s*=\s*(?:\\?[lL]ambda)\s*(?:\*|\\cdot)?\s*\1\b",
            source_joined,
        ):
            cand_sym = m_ev_sym.group(1).strip()
            if (
                cand_sym.lower() not in article_stopwords
                and cand_sym.lower() not in vi_non_term_stopwords
            ):
                fallback_eigenvec_sym = cand_sym
                break
        if fallback_eigenvec_sym:
            nonzero_terms = [
                (
                    term,
                    fallback_eigenvec_sym
                    if (not var_sym and term.lower() in eigenvector_terms)
                    else var_sym,
                )
                for term, var_sym in nonzero_terms
            ]
        nonzero_vars = [
            g1 or g2
            for g1, g2 in re.findall(
                r"(?:\$([a-zA-Z])\$|\b([a-zA-Z])\b)\s*(?:(?:!=|\\neq|≠)\s*(?:\$\s*0\s*\$|0\b)|\bkhác\s+(?:\$\s*0\s*\$|\$\s*không\s*\$|không\b|0\b))",
                source_joined,
                re.IGNORECASE,
            )
            if (g1 or g2)
        ]
        for cl in clauses:
            if self._is_negated_clause(cl):
                continue
            for term, var_sym in nonzero_terms:
                term_hint = self._CONCEPT_CANONICAL_HINTS.get(term.lower(), term)
                term_pat = "|".join(re.escape(tv) for tv in self._nonzero_term_variants(term))
                if not re.search(rf"\bnon-?zero\s+(?:{term_pat})\b", cl, re.IGNORECASE):
                    if re.search(
                        rf"\b(?:{term_pat})\b[^.!?\n;=]*\b(?:is|are|was|equals?|always|be|là|bằng)\b[^.!?\n;=]*(?:(?<!non-)\bzero\b|\b(?:vector|vectơ)\s+(?:\$\s*0\s*\$|0\b|không\b))",
                        cl,
                        re.IGNORECASE,
                    ):
                        detail = tr(
                            lang,
                            f"Mâu thuẫn định nghĩa với giáo trình: '{cl}' (giáo trình yêu cầu {term} khác 0).",
                            f"Contradicts textbook definition: '{cl}' (source requires non-zero {term}).",
                        )
                        return True, term_hint, detail, cl
                if var_sym and re.search(rf"(?<![a-zA-Z0-9_)\]]){re.escape(var_sym)}\s*=\s*0\b", cl):
                    detail = tr(
                        lang,
                        f"Mâu thuẫn điều kiện khác 0 trong giáo trình: '{cl}'.",
                        f"Contradicts textbook non-zero condition: '{cl}'.",
                    )
                    return True, term_hint, detail, cl
            for var_sym in nonzero_vars:
                if re.search(rf"(?<![a-zA-Z0-9_)\]]){re.escape(var_sym)}\s*=\s*0\b", cl):
                    detail = tr(
                        lang,
                        f"Mâu thuẫn điều kiện {var_sym} != 0 trong giáo trình: '{cl}'.",
                        f"Contradicts textbook condition {var_sym} != 0: '{cl}'.",
                    )
                    return True, "", detail, cl

        # 2. Determinant equated directly to eigenvalue when source specifies det(A - lambda [*|\cdot]? I) = 0
        if re.search(
            r"(?:\\det|det)\s*\(\s*(?:[a-zA-Z]\s*-\s*(?:\\?lambda)\s*(?:\*|\\cdot)?\s*[a-zA-Z]|(?:\\?lambda)\s*(?:\*|\\cdot)?\s*[a-zA-Z]\s*-\s*[a-zA-Z])\s*\)\s*=\s*0",
            source_joined,
            re.IGNORECASE,
        ):
            for cl in clauses:
                if self._is_negated_clause(cl):
                    continue
                if re.search(
                    r"(?:(?:\\det|det)\s*\(\s*[a-zA-Z]\s*\)\s*=\s*(?:\\?lambda)\b|(?:\\?lambda)\s*=\s*(?:\\det|det)\s*\(\s*[a-zA-Z]\s*\))",
                    cl,
                    re.IGNORECASE,
                ):
                    detail = tr(
                        lang,
                        f"Nhầm lẫn trị riêng với định thức: '{cl}'.",
                        f"Confuses eigenvalue with determinant: '{cl}'.",
                    )
                    return True, "Eigenvalue", detail, cl

        # 3. Opposite gradient direction polarity
        if re.search(r"\bnegative\s+gradient\b", source_joined, re.IGNORECASE) and not re.search(
            r"\bpositive\s+gradient\b", source_joined, re.IGNORECASE
        ):
            for cl in clauses:
                if self._is_negated_clause(cl):
                    continue
                if re.search(r"\bpositive\s+gradient\b", cl, re.IGNORECASE):
                    detail = tr(
                        lang,
                        f"Ngược hướng đạo hàm với giáo trình: '{cl}'.",
                        f"Contradicts textbook gradient direction: '{cl}'.",
                    )
                    return True, "Gradient Descent", detail, cl

        return False, "", "", ""

    def _validate_citations_grounded(
        self,
        *,
        citations: List[DeliverableCitation],
        known_files_lower: set[str],
        known_sections_lower: set[str],
        citation_source_texts: List[str],
    ) -> Tuple[bool, bool]:
        """Return ``(citation_invalid, has_grounded_citation)``."""
        if not citations:
            return False, False
        citation_invalid = False
        has_substantive_ref = False
        for cit in citations:
            sf = str(cit.source_file or "").strip()
            if sf:
                sf_low = sf.lower()
                sf_base = os.path.basename(sf).lower()
                if sf_low not in known_files_lower and sf_base not in known_files_lower:
                    citation_invalid = True
                    break
            sec = str(cit.section_name or "").strip()
            if sec:
                if known_sections_lower:
                    sec_low = sec.lower()
                    if sec_low not in known_sections_lower and not (
                        len(sec_low) >= 4
                        and any(sec_low in ks or (len(ks) >= 4 and ks in sec_low) for ks in known_sections_lower)
                    ):
                        citation_invalid = True
                        break
            qt = str(cit.quote or "").strip()
            if qt:
                has_substantive_ref = True
                if not citation_source_texts:
                    citation_invalid = True
                    break
                if verify_literal_evidence(qt, citation_source_texts, min_len=3):
                    continue
                clauses = [
                    cl.strip().rstrip(".!?;")
                    for cl in re.split(r"(?<=[.!?;\n])\s+", qt)
                    if len(normalize_evidence_text(cl.strip().rstrip(".!?;"))) >= 3
                ]
                if not clauses or not all(
                    verify_literal_evidence(cl, citation_source_texts, min_len=3)
                    for cl in clauses
                ):
                    citation_invalid = True
                    break
            elif sf and sec:
                has_substantive_ref = True
        return citation_invalid, (not citation_invalid and has_substantive_ref)

    @staticmethod
    def _split_snippets(text: str) -> List[str]:
        raw = str(text or "").strip()
        if not raw:
            return []
        parts: List[str] = []
        for line in raw.splitlines():
            clean_line = line.strip()
            if not clean_line:
                continue
            parts.append(clean_line)
            for sent in re.split(r"(?<=[.!?])\s+", clean_line):
                s = sent.strip()
                if s and len(s) >= 3 and s not in parts:
                    parts.append(s)
        return parts or [raw]

    def _try_llm_grounded_critique(
        self,
        *,
        milestone: ProjectMilestone,
        criteria: List[str],
        draft_content: str,
        citations: List[DeliverableCitation],
        source_chunks: List[Dict[str, Any]],
        lang: Literal["vi", "en"],
    ) -> Optional[Dict[str, Any]]:
        if self.llm_service is None:
            return None
        llm = getattr(self.llm_service, "chat_llm", None) or getattr(self.llm_service, "llm", None)
        if llm is None or not callable(getattr(llm, "invoke", None)):
            return None

        chunks_text = "\n".join(
            f"[{i}] ({c.get('section') or ''}, p.{c.get('page')}) {str(c.get('text') or '')[:450]}"
            for i, c in enumerate(source_chunks[:6])
        )
        crit_text = "\n".join(f"{i}. {c}" for i, c in enumerate(criteria))
        cits_text = "\n".join(f"- ({c.section_name}, p.{c.page_number}): {c.quote}" for c in citations[:6])
        prompt = (
            f"Evaluate the student's milestone submission against acceptance criteria in {'English' if lang == 'en' else 'Vietnamese'}.\n"
            "Return STRICT JSON only: {\"criteria_verdicts\": [{\"criterion_index\": 0, \"status\": \"met|partial|unmet\", "
            "\"student_evidence_quote\": \"exact substring from draft/citations\", "
            "\"source_evidence_quote\": \"exact substring from source chunks\", "
            "\"feedback\": \"short review\"}], "
            "\"misconception\": {\"concept\": \"\", \"detail\": \"\", \"evidence_quote\": \"exact substring from draft\"}}\n"
            f"Milestone: {milestone.title} ({milestone.linked_chapter})\n"
            f"Criteria:\n{crit_text}\n"
            f"Student Draft:\n{draft_content[:2000]}\n"
            f"Student Citations:\n{cits_text}\n"
            f"Source Chunks:\n{chunks_text}"
        )
        try:
            resp = llm.invoke([("human", prompt)])
            raw = resp.content if hasattr(resp, "content") else resp
            if not isinstance(raw, str):
                return None
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
            parsed = json.loads(cleaned)
            if not isinstance(parsed, dict) or not parsed:
                return None
            if not parsed.get("criteria_verdicts"):
                return None
            return parsed
        except Exception:
            return None

    def _apply_anti_spoiler_filter(
        self,
        hint: str,
        source_chunks: Sequence[Dict[str, Any]],
        *,
        lang: Literal["vi", "en"],
        recommended_chapter: str = "",
        recommended_section: str = "",
    ) -> str:
        filtered = str(hint or "").strip()
        filtered = re.sub(r"```[\s\S]*?```", " [...] ", filtered)
        filtered = re.sub(r"\$\$[\s\S]*?\$\$", " [...] ", filtered)
        filtered = re.sub(r"\$[^$\n]*=[^$\n]*\$", " [...] ", filtered)
        eq_spans: List[Tuple[int, int]] = []
        for m in re.finditer(r"(?<![!<>=:])=(?![=>])", filtered):
            eq_idx = m.start()
            line_start = filtered.rfind("\n", 0, eq_idx) + 1
            nl_pos = filtered.find("\n", eq_idx + 1)
            line_end = nl_pos if nl_pos != -1 else len(filtered)
            left_seg = filtered[line_start:eq_idx]
            right_seg = filtered[eq_idx + 1 : line_end]
            lhs, lhs_off = self._scan_math_side(left_seg, reverse=True)
            rhs, rhs_end = self._scan_math_side(right_seg, reverse=False)
            if not lhs and not rhs:
                continue
            if not lhs and rhs:
                adj_l = re.search(r"([A-Za-z0-9_]+)\s*$", left_seg)
                if adj_l and adj_l.group(1).lower() not in _PROSE_WORDS_2:
                    lhs = adj_l.group(1)
                    lhs_off = adj_l.start(1)
            elif lhs and not rhs:
                adj_r = re.match(r"^\s*([A-Za-z0-9_]+)", right_seg)
                if adj_r and adj_r.group(1).lower() not in _PROSE_WORDS_2:
                    rhs = adj_r.group(1)
                    rhs_end = adj_r.end(1)
            if lhs and rhs:
                eq_spans.append((line_start + lhs_off, eq_idx + 1 + rhs_end))
        if eq_spans:
            merged_spans: List[Tuple[int, int]] = []
            for sp_start, sp_end in sorted(eq_spans):
                if merged_spans and sp_start <= merged_spans[-1][1]:
                    merged_spans[-1] = (merged_spans[-1][0], max(merged_spans[-1][1], sp_end))
                else:
                    merged_spans.append((sp_start, sp_end))
            for sp_start, sp_end in reversed(merged_spans):
                filtered = f"{filtered[:sp_start]}[...]{filtered[sp_end:]}"
        for pat in _SPOILER_PHRASE_PATTERNS:
            filtered = pat.sub("", filtered)

        # Strip any >= 6-word verbatim sequence copied from textbook chunks
        for ch in source_chunks:
            ch_words = re.findall(r"\S+", str(ch.get("text") or ""))
            if len(ch_words) < 6:
                continue
            for i in range(0, len(ch_words) - 5):
                ngram = " ".join(ch_words[i : i + 6])
                if len(ngram) >= 24 and ngram.lower() in filtered.lower():
                    filtered = re.sub(re.escape(ngram), "[...]", filtered, flags=re.IGNORECASE)

        filtered = re.sub(r"\s+", " ", filtered).strip()
        if not filtered or filtered == "[...]":
            sec_label = recommended_section or recommended_chapter or tr(lang, "chương tương ứng", "the linked chapter")
            filtered = tr(
                lang,
                f"Hãy đối chiếu lại mục '{sec_label}' và giải thích vì sao luận điểm của bạn đáp ứng tiêu chí đang thiếu?",
                f"Revisit '{sec_label}' and explain how your argument or derivation satisfies the missing criterion?",
            )
        if not filtered.endswith("?"):
            filtered = filtered.rstrip(".!") + "?"
        return filtered

    def _build_zpd_socratic_hint(
        self,
        *,
        hint_level: int,
        focus_criterion: CriterionReviewResult,
        recommended_chapter: str,
        recommended_section: str,
        sympy_verified: Optional[bool],
        lang: Literal["vi", "en"],
    ) -> str:
        sec_str = recommended_section or recommended_chapter
        page_note = (
            tr(lang, f" (trang {focus_criterion.source_page})", f" (p. {focus_criterion.source_page})")
            if focus_criterion.source_page
            else ""
        )
        if hint_level <= 1:
            return tr(
                lang,
                f"Bản nộp hiện chưa đủ minh chứng cho tiêu chí '{focus_criterion.criterion_text}'. "
                f"Bạn có thể làm rõ mối liên hệ với kiến thức nền ở '{recommended_chapter}' như thế nào?",
                f"Your submission needs stronger grounded evidence for '{focus_criterion.criterion_text}'. "
                f"How does your approach connect to the core mechanism in '{recommended_chapter}'?",
            )
        if hint_level == 2:
            if sympy_verified is False:
                return tr(
                    lang,
                    f"Hãy kiểm tra lại phép biến đổi đại số/biểu tượng đối chiếu với mục '{sec_str}'{page_note}. "
                    f"Bước khai triển hoặc dấu phép tính nào đang chưa cân bằng giữa hai vế?",
                    f"Review your symbolic derivation against '{sec_str}'{page_note}. "
                    f"Which algebraic step or cross-term is unbalanced between the two sides?",
                )
            return tr(
                lang,
                f"Hãy xem lại mục '{sec_str}'{page_note} thuộc '{recommended_chapter}'. "
                f"Điều kiện áp dụng hoặc dẫn chứng nào từ phần này còn thiếu trong phần lập luận của bạn?",
                f"Re-examine '{sec_str}'{page_note} in '{recommended_chapter}'. "
                f"Which boundary condition or primary source citation from this section is missing in your reasoning?",
            )
        # Level 3: targeted diagnostic scaffold without revealing the answer
        if sympy_verified is False:
            return tr(
                lang,
                f"Kiểm tra đối chiếu từng số hạng ở biểu thức bạn vừa viết với định nghĩa gốc tại '{sec_str}'{page_note}. "
                f"Nếu thay một giá trị thử cụ thể (ví dụ 2 và 1) vào hai vế, sự sai khác xuất hiện ở hạng tử nào?",
                f"Check each term of your expression against the definition in '{sec_str}'{page_note}. "
                f"If you test concrete sample values on both sides, which specific term causes the mismatch?",
            )
        return tr(
            lang,
            f"Ở tiêu chí '{focus_criterion.criterion_text}', hãy trích một câu/ý trực tiếp từ '{sec_str}'{page_note} "
            f"và chỉ rõ từng bước vì sao dữ kiện đó chứng minh cho kết luận của bạn?",
            f"For '{focus_criterion.criterion_text}', which concrete passage in '{sec_str}'{page_note} "
            f"directly supports your claim, and how does each step link that evidence to your conclusion?",
        )

    def evaluate_submission(
        self,
        user_id: str,
        course_id: str,
        milestone: ProjectMilestone,
        deliverable: ProjectDeliverable,
        *,
        workspace: Optional[ProjectStudioWorkspace] = None,
        language: str = "",
    ) -> ProjectSubmissionRevision:
        revision, _ = self._evaluate_submission_internal(
            user_id,
            course_id,
            milestone,
            deliverable,
            workspace=workspace,
            language=language,
        )
        return revision

    def _evaluate_submission_internal(
        self,
        user_id: str,
        course_id: str,
        milestone: ProjectMilestone,
        deliverable: ProjectDeliverable,
        *,
        workspace: Optional[ProjectStudioWorkspace] = None,
        language: str = "",
    ) -> Tuple[ProjectSubmissionRevision, List[Tuple[str, str, str]]]:
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        course = self._require_course(course_id)
        now_ms = int(time.time() * 1000)

        draft_content = str(deliverable.draft_content or "")
        citations = list(deliverable.citations or [])
        citation_quotes = [str(c.quote or "").strip() for c in citations if str(c.quote or "").strip()]
        student_sources = [s for s in [draft_content, *citation_quotes] if s.strip()]

        effective_criteria = [
            str(c).strip()
            for c in (deliverable.acceptance_criteria or milestone.acceptance_criteria)
            if str(c).strip()
        ]
        if not effective_criteria:
            effective_criteria = self._system_acceptance_criteria(milestone.linked_chapter or "Milestone", lang)

        source_chunks = self._retrieve_milestone_source_chunks(
            user_id=clean_uid,
            course_id=course_id,
            course=course,
            workspace=workspace,
            milestone=milestone,
        )
        non_fallback_chunks = [ch for ch in source_chunks if not ch.get("is_fallback")]
        source_texts = [str(ch["text"]) for ch in non_fallback_chunks if str(ch.get("text") or "").strip()]
        has_real_source_chunks = bool(source_texts)

        known_files_lower, known_sections_lower, citation_source_texts = self._collect_course_citation_sources(
            course_id=course_id,
            course=course,
            workspace=workspace,
            milestone=milestone,
            source_chunks=source_chunks,
        )
        citation_invalid, has_grounded_citation = self._validate_citations_grounded(
            citations=citations,
            known_files_lower=known_files_lower,
            known_sections_lower=known_sections_lower,
            citation_source_texts=citation_source_texts,
        )

        sympy_verified, offending_eq, matched_source_eq = self._verify_stem_math_detailed(
            draft_content=draft_content,
            source_chunks=source_chunks,
            template_kind=milestone.template_kind,
        )
        contradiction_found, contra_concept_hint, contra_detail, contra_quote = self._detect_deterministic_contradiction(
            draft_content=draft_content,
            source_texts=source_texts,
            lang=lang,
        )

        llm_parsed = self._try_llm_grounded_critique(
            milestone=milestone,
            criteria=effective_criteria,
            draft_content=draft_content,
            citations=citations,
            source_chunks=non_fallback_chunks or source_chunks,
            lang=lang,
        )
        llm_by_idx: Dict[int, Dict[str, Any]] = {}
        if isinstance(llm_parsed, dict):
            for item in (llm_parsed.get("criteria_verdicts") or []):
                if isinstance(item, dict) and "criterion_index" in item:
                    try:
                        llm_by_idx[int(item["criterion_index"])] = item
                    except (TypeError, ValueError):
                        pass

        draft_snippets = self._split_snippets(draft_content)
        draft_only_tokens = self._tokenize_meaningful(draft_content)
        citation_tokens = self._tokenize_meaningful(" ".join(citation_quotes))
        draft_meaningful = draft_only_tokens | citation_tokens
        source_all_toks = set().union(*(self._tokenize_meaningful(t) for t in source_texts)) if source_texts else set()
        uncertainty_only = is_uncertainty_reply(draft_content) and not citation_quotes
        draft_grounded_in_source = bool(draft_only_tokens & source_all_toks) or matched_source_eq
        source_has_equations = any(bool(self._extract_equations(t)) for t in source_texts)
        has_citation_quote = bool(citation_quotes)
        if has_grounded_citation and (has_citation_quote or not source_has_equations):
            has_evidence_depth = True
        elif source_has_equations:
            has_evidence_depth = bool(matched_source_eq)
        else:
            has_evidence_depth = len(draft_only_tokens & source_all_toks) >= 5 and len(draft_content.strip()) >= 60

        criteria_results: List[CriterionReviewResult] = []
        for idx, crit_text in enumerate(effective_criteria):
            crit_tokens = self._tokenize_meaningful(
                crit_text + " " + milestone.linked_chapter + " " + " ".join(milestone.required_concept_ids)
            )
            llm_item = llm_by_idx.get(idx)

            # Determine student & source quotes with strict EvidenceGuard verification
            llm_hallucinated = False
            student_quote = ""
            source_quote = ""
            chosen_chunk: Dict[str, Any] = (
                non_fallback_chunks[0]
                if non_fallback_chunks
                else (source_chunks[0] if source_chunks else {"text": "", "section": milestone.linked_chapter, "page": None})
            )

            if llm_item is not None:
                raw_sq = str(llm_item.get("student_evidence_quote") or "").strip()
                raw_cq = str(llm_item.get("source_evidence_quote") or "").strip()
                if raw_sq:
                    if verify_literal_evidence(raw_sq, student_sources, min_len=3):
                        student_quote = raw_sq
                    else:
                        llm_hallucinated = True
                if raw_cq:
                    if verify_literal_evidence(raw_cq, source_texts, min_len=3):
                        source_quote = raw_cq
                        matched_ch = next(
                            (ch for ch in non_fallback_chunks if verify_literal_evidence(raw_cq, [ch["text"]], min_len=3)),
                            None,
                        )
                        if matched_ch is not None:
                            chosen_chunk = matched_ch
                    else:
                        llm_hallucinated = True

            draft_has_topical_signal = bool(draft_only_tokens & (crit_tokens | source_all_toks)) or matched_source_eq
            # Deterministic quote selection if not provided by verified LLM output
            if not student_quote and not llm_hallucinated:
                candidate_pool = (
                    (draft_snippets + citation_quotes)
                    if (draft_has_topical_signal or not draft_snippets)
                    else draft_snippets
                )
                if candidate_pool:
                    best_sq = ""
                    best_score = -1
                    for snip in candidate_pool:
                        if len(normalize_evidence_text(snip)) < 3:
                            continue
                        s_toks = self._tokenize_meaningful(snip)
                        score = len(s_toks & crit_tokens) * 3 + len(s_toks)
                        if score > best_score:
                            best_score = score
                            best_sq = snip
                    student_quote = best_sq

            if not source_quote and not llm_hallucinated and non_fallback_chunks:
                # Prefer chunks aligned with student's attached citations or highest overlap with criterion+draft
                cit_secs = {c.section_name.strip().lower() for c in citations if c.section_name.strip()}
                best_ch = chosen_chunk
                best_src_snip = ""
                best_src_score = -1
                query_toks = crit_tokens | draft_meaningful
                draft_or_cit_toks = draft_only_tokens | citation_tokens
                for ch in non_fallback_chunks:
                    sec_bonus = 4 if str(ch.get("section") or "").strip().lower() in cit_secs else 0
                    for snip in self._split_snippets(str(ch.get("text") or "")):
                        if len(normalize_evidence_text(snip)) < 3:
                            continue
                        stoks = self._tokenize_meaningful(snip)
                        overlap_cnt = len(stoks & query_toks)
                        if overlap_cnt == 0 and not matched_source_eq:
                            continue
                        score = overlap_cnt * 2 + len(stoks & draft_or_cit_toks) + sec_bonus + min(len(stoks), 6)
                        if score > best_src_score:
                            best_src_score = score
                            best_src_snip = snip
                            best_ch = ch
                source_quote = best_src_snip
                chosen_chunk = best_ch

            student_ok = bool(student_quote) and verify_literal_evidence(student_quote, student_sources, min_len=3)
            source_ok = bool(source_quote) and verify_literal_evidence(source_quote, source_texts, min_len=3)
            guard_passed = bool(
                student_ok
                and source_ok
                and not llm_hallucinated
                and not citation_invalid
                and has_real_source_chunks
                and draft_grounded_in_source
            )

            # Coverage check: draft itself must carry topical overlap or grounded source-equation equivalence
            draft_overlap_tokens = draft_only_tokens & (crit_tokens | source_all_toks)
            has_substance = len(draft_content.strip()) >= 20 and not uncertainty_only
            has_relevance = (
                len(draft_overlap_tokens) >= 2
                or (matched_source_eq and len(draft_content.strip()) >= 8)
            )

            if llm_hallucinated:
                verdict_status: CriterionVerdictStatus = "partial" if (student_ok or source_ok) else "unmet"
                feedback = tr(
                    lang,
                    "Trích dẫn kiểm chứng chưa khớp nguyên văn với bài làm hoặc nguồn giáo trình.",
                    "Evidence quote failed literal verification against the submission or textbook source.",
                )
            elif sympy_verified is False:
                verdict_status = "partial" if student_ok else "unmet"
                feedback = tr(
                    lang,
                    "Biểu thức toán học/biểu tượng chưa tương đương giữa các vế.",
                    "Symbolic math verification detected an algebraic mismatch.",
                )
            elif citation_invalid:
                verdict_status = "partial" if (student_ok and has_substance) else "unmet"
                feedback = tr(
                    lang,
                    "Trích dẫn đính kèm không khớp với tài liệu hoặc giáo trình của môn học.",
                    "Attached citation failed verification against the course textbook or section.",
                )
            elif contradiction_found:
                verdict_status = "partial" if (student_ok and has_substance) else "unmet"
                feedback = contra_detail
            elif llm_item is not None and guard_passed:
                raw_st = str(llm_item.get("status") or "partial").strip().lower()
                if raw_st == "met" and has_substance and has_relevance and has_evidence_depth:
                    verdict_status = "met"
                elif raw_st in {"partial", "met"}:
                    verdict_status = "partial"
                else:
                    verdict_status = "unmet"
                feedback = str(llm_item.get("feedback") or "").strip()
            elif guard_passed and has_substance and has_relevance and has_evidence_depth:
                verdict_status = "met"
                feedback = tr(
                    lang,
                    "Đạt tiêu chí: đã đối chiếu bằng chứng kép từ bài làm và giáo trình.",
                    "Criterion met with dual-grounded evidence from draft and textbook source.",
                )
            elif student_ok and not uncertainty_only and len(draft_content.strip()) >= 5:
                verdict_status = "partial"
                feedback = tr(
                    lang,
                    "Đã có ý triển khai nhưng cần bổ sung lập luận/trích dẫn bám sát giáo trình hơn.",
                    "Partial progress: strengthen alignment with textbook concepts and supporting citations.",
                )
            else:
                verdict_status = "unmet"
                feedback = tr(
                    lang,
                    "Chưa có minh chứng cụ thể đáp ứng tiêu chí này.",
                    "Missing concrete grounded evidence for this acceptance criterion.",
                )

            criteria_results.append(
                CriterionReviewResult(
                    criterion_index=idx,
                    criterion_text=crit_text,
                    status=verdict_status,
                    student_evidence_quote=student_quote if student_ok else "",
                    source_evidence_quote=source_quote if source_ok else "",
                    source_section=str(chosen_chunk.get("section") or milestone.linked_chapter),
                    source_page=chosen_chunk.get("page"),
                    evidence_guard_passed=guard_passed,
                    sympy_verified=sympy_verified if (milestone.template_kind == "stem_symbolic" or sympy_verified is not None) else None,
                    feedback=feedback,
                )
            )

        passed = (
            bool(criteria_results)
            and all(r.status == "met" and r.evidence_guard_passed for r in criteria_results)
            and (sympy_verified is not False)
            and not contradiction_found
        )

        prior_attempts = [r for r in milestone.revisions if r.deliverable_id == deliverable.deliverable_id]
        attempt_num = len(prior_attempts) + 1
        hint_level = min(3, max(1, attempt_num))
        next_version = len(milestone.revisions) + 1

        recommended_chapter = milestone.linked_chapter
        first_unmet = next((r for r in criteria_results if r.status != "met"), criteria_results[0])
        recommended_section = first_unmet.source_section or (
            milestone.linked_sections[0] if milestone.linked_sections else ""
        )

        socratic_hint = ""
        anti_spoiler_filtered = True
        if not passed:
            raw_hint = self._build_zpd_socratic_hint(
                hint_level=hint_level,
                focus_criterion=first_unmet,
                recommended_chapter=recommended_chapter,
                recommended_section=recommended_section,
                sympy_verified=sympy_verified,
                lang=lang,
            )
            socratic_hint = self._apply_anti_spoiler_filter(
                raw_hint,
                source_chunks,
                lang=lang,
                recommended_chapter=recommended_chapter,
                recommended_section=recommended_section,
            )

        # Misconception detection gated strictly by EvidenceGuard (source_kind="project")
        detected_misconceptions: List[Tuple[str, str, str]] = []  # (concept_id, detail, quote)
        candidate_misc_detail = ""
        candidate_misc_quote = ""
        candidate_misc_concept = ""

        if sympy_verified is False and offending_eq:
            candidate_misc_detail = tr(
                lang,
                f"Sai lệch phép biến đổi biểu thức trong bài nộp: {offending_eq}",
                f"Symbolic math error in submission: {offending_eq}",
            )
            candidate_misc_quote = offending_eq
            if contradiction_found and contra_concept_hint:
                candidate_misc_concept = contra_concept_hint
        elif contradiction_found and contra_detail and contra_quote:
            candidate_misc_detail = contra_detail
            candidate_misc_quote = contra_quote
            candidate_misc_concept = contra_concept_hint
        elif isinstance(llm_parsed, dict) and isinstance(llm_parsed.get("misconception"), dict):
            m_obj = llm_parsed["misconception"]
            candidate_misc_detail = str(m_obj.get("detail") or "").strip()
            candidate_misc_quote = str(m_obj.get("evidence_quote") or "").strip()
            candidate_misc_concept = str(m_obj.get("concept") or "").strip()

        if candidate_misc_detail and candidate_misc_quote and not passed:
            ev = evaluate_misconception_evidence(
                misconception=candidate_misc_detail,
                evidence_quote=candidate_misc_quote,
                source_kind="project",
                candidate_sources=[draft_content],
            )
            if ev.get("verified"):
                target_cid = ""
                if milestone.required_concept_ids:
                    if candidate_misc_concept:
                        low_mc = candidate_misc_concept.lower()
                        mc_aliases = {low_mc}
                        for grp in self._TERM_ALIAS_GROUPS:
                            if low_mc in grp:
                                mc_aliases.update(grp)
                        target_cid = next(
                            (
                                c
                                for c in milestone.required_concept_ids
                                if any(a in c.lower() or c.lower() in a for a in mc_aliases)
                            ),
                            "",
                        )
                    if not target_cid:
                        q_toks = self._tokenize_meaningful(candidate_misc_quote)
                        concepts_meta: Dict[str, Any] = {}
                        if hasattr(self.graph_store, "_concepts_store"):
                            try:
                                concepts_meta = self.graph_store._concepts_store() or {}
                            except Exception:
                                concepts_meta = {}
                        clean_learned_ids: set[str] = set()
                        if hasattr(self.graph_store, "get_concept_readiness"):
                            try:
                                readiness = self.graph_store.get_concept_readiness(
                                    clean_uid, milestone.required_concept_ids
                                ) or []
                                clean_learned_ids = {
                                    str(r.get("concept_id") or "")
                                    for r in readiness
                                    if isinstance(r, dict) and r.get("status") == "learned"
                                }
                            except Exception:
                                clean_learned_ids = set()
                        elif hasattr(self.graph_store, "_learned_store"):
                            try:
                                learned_u = set((self.graph_store._learned_store() or {}).get(clean_uid, set()))
                                misc_u = {
                                    cid_k
                                    for (uid_k, cid_k) in (
                                        (self.graph_store._misconceptions_store() or {}).keys()
                                        if hasattr(self.graph_store, "_misconceptions_store")
                                        else ()
                                    )
                                    if uid_k == clean_uid
                                }
                                clean_learned_ids = learned_u - misc_u
                            except Exception:
                                clean_learned_ids = set()

                        edges_list: List[Dict[str, Any]] = []
                        if hasattr(self.graph_store, "_edges_store"):
                            try:
                                edges_list = list(self.graph_store._edges_store() or [])
                            except Exception:
                                edges_list = []
                        ms_cids_set = set(milestone.required_concept_ids)
                        prereq_adj: Dict[str, List[str]] = {}
                        for e in edges_list:
                            if not isinstance(e, dict):
                                continue
                            if str(e.get("relation") or "").strip() != "PREREQUISITE_OF":
                                continue
                            src_e = str(e.get("source") or "").strip()
                            tgt_e = str(e.get("target") or "").strip()
                            if src_e and tgt_e:
                                prereq_adj.setdefault(src_e, []).append(tgt_e)
                        prereq_sources_in_ms: set[str] = set()
                        for start_cid in ms_cids_set:
                            visited_reach: set[str] = {start_cid}
                            queue_reach: List[str] = list(prereq_adj.get(start_cid, ()))
                            while queue_reach:
                                curr_cid = queue_reach.pop()
                                if curr_cid in visited_reach:
                                    continue
                                visited_reach.add(curr_cid)
                                if curr_cid in ms_cids_set:
                                    prereq_sources_in_ms.add(start_cid)
                                    break
                                queue_reach.extend(prereq_adj.get(curr_cid, ()))
                        has_non_clean = any(cid not in clean_learned_ids for cid in milestone.required_concept_ids)
                        has_any_main_in_ms = any(
                            bool((concepts_meta.get(c) or {}).get("is_main"))
                            for c in milestone.required_concept_ids
                            if isinstance(concepts_meta.get(c), dict)
                        )
                        has_non_clean_main = any(
                            cid not in clean_learned_ids and bool((concepts_meta.get(cid) or {}).get("is_main"))
                            for cid in milestone.required_concept_ids
                            if isinstance(concepts_meta.get(cid), dict)
                        )

                        def _concept_score(cid: str) -> Tuple[int, int, int]:
                            c_toks = self._tokenize_meaningful(cid)
                            score = len(c_toks & q_toks) * 4 + len(c_toks & draft_only_tokens) * 3
                            c_obj = concepts_meta.get(cid) if isinstance(concepts_meta.get(cid), dict) else None
                            if score == 0 and c_obj is not None:
                                meta_txt = f"{c_obj.get('display_label') or ''} {c_obj.get('description') or ''}"
                                score += len(self._tokenize_meaningful(meta_txt) & (q_toks | draft_only_tokens))
                            not_clean_learned = 0 if cid in clean_learned_ids else 1
                            is_main_c = bool(c_obj.get("is_main")) if c_obj is not None else False
                            is_protected_prereq = (
                                not candidate_misc_concept
                                and cid in clean_learned_ids
                                and has_non_clean
                                and (
                                    cid in prereq_sources_in_ms
                                    or (has_non_clean_main and not is_main_c)
                                    or not has_any_main_in_ms
                                )
                            )
                            return (0 if is_protected_prereq else 1, score, not_clean_learned)

                        target_cid = max(milestone.required_concept_ids, key=_concept_score)
                elif workspace is not None:
                    for lk in workspace.chapter_links:
                        if lk.chapter_name.strip().lower() == milestone.linked_chapter.strip().lower() and lk.unlocked_by_concepts:
                            target_cid = lk.unlocked_by_concepts[0]
                            break
                if target_cid:
                    detected_misconceptions.append((target_cid, ev["misconception"], ev["evidence_quote"]))

        return (
            ProjectSubmissionRevision(
                revision_id=f"rev_{uuid.uuid4().hex[:8]}",
                version=next_version,
                submitted_at_ms=now_ms,
                deliverable_id=deliverable.deliverable_id,
                draft_snapshot=draft_content,
                citations_snapshot=list(citations),
                passed=passed,
                criteria_results=criteria_results,
                socratic_hint=socratic_hint,
                hint_level=hint_level,
                anti_spoiler_filtered=anti_spoiler_filtered,
                misconception_concepts=[cid for cid, _, _ in detected_misconceptions],
                recommended_chapter=recommended_chapter,
                recommended_section=recommended_section,
            ),
            detected_misconceptions,
        )

    def _find_course_for_project_id(self, user_id: str, project_id: str) -> Optional[str]:
        if not hasattr(self.graph_store, "list_courses"):
            return None
        for c in (self.graph_store.list_courses() or []):
            if not isinstance(c, dict):
                continue
            cid = str(c.get("course_id") or "").strip()
            if not cid:
                continue
            raw_ps = None
            if hasattr(self.graph_store, "get_course_project_state"):
                try:
                    raw_ps = self.graph_store.get_course_project_state(cid, user_id=user_id)
                except Exception:
                    raw_ps = None
            if isinstance(raw_ps, dict):
                ws = raw_ps.get("workspace")
                if isinstance(ws, dict) and str(ws.get("project_id") or "").strip() == project_id:
                    return cid
        return None

    def submit_deliverable(
        self,
        user_id: str,
        project_id: str,
        milestone_id: str,
        deliverable: ProjectDeliverable,
        *,
        course_id: str = "",
        language: str = "",
    ) -> ProjectMilestone:
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        clean_pid = str(project_id or "").strip()
        resolved_cid = str(course_id or "").strip() or (self._find_course_for_project_id(clean_uid, clean_pid) or "")
        if not resolved_cid:
            raise ResourceNotFoundError(f"Project workspace not found: {clean_pid}")

        state = self.get_project_state(clean_uid, resolved_cid, language=lang)
        ws = state.workspace
        if ws is None or (clean_pid and ws.project_id != clean_pid):
            raise ResourceNotFoundError(f"Project workspace not found: {clean_pid}")

        clean_mid = str(milestone_id or "").strip()
        ms = next((m for m in ws.milestones if m.milestone_id == clean_mid), None)
        if ms is None:
            raise ResourceNotFoundError(f"Milestone not found: {clean_mid}")

        target_deliv = next((d for d in ms.deliverables if d.deliverable_id == deliverable.deliverable_id), None)
        if target_deliv is None and len(ms.deliverables) == 1:
            target_deliv = ms.deliverables[0]
        if target_deliv is None:
            raise ResourceNotFoundError(f"Deliverable not found: {deliverable.deliverable_id}")

        # Anti-Ghostwriting: NEVER trust caller-supplied is_verified=True or feedback; merge draft/citations only
        merged_draft = deliverable.draft_content if str(deliverable.draft_content or "").strip() else target_deliv.draft_content
        merged_citations = (
            self._normalize_citations(deliverable.citations)
            if deliverable.citations
            else list(target_deliv.citations)
        )
        eval_deliv = target_deliv.model_copy(
            update={
                "draft_content": merged_draft,
                "citations": merged_citations,
                "acceptance_criteria": list(target_deliv.acceptance_criteria or ms.acceptance_criteria or deliverable.acceptance_criteria),
                "is_verified": False,
                "feedback": "",
            }
        )

        revision, verified_misconceptions = self._evaluate_submission_internal(
            clean_uid,
            resolved_cid,
            ms,
            eval_deliv,
            workspace=ws,
            language=lang,
        )

        now_ms = revision.submitted_at_ms
        target_deliv.draft_content = merged_draft
        target_deliv.citations = merged_citations
        if deliverable.submitted_uri is not None:
            target_deliv.submitted_uri = deliverable.submitted_uri
        target_deliv.updated_at_ms = now_ms

        # Append immutable revision (never mutating earlier entries in ms.revisions)
        ms.revisions.append(revision)
        ws.active_milestone_id = ms.milestone_id

        if revision.passed:
            target_deliv.is_verified = True
            target_deliv.feedback = tr(
                lang,
                "Đã nghiệm thu đạt toàn bộ tiêu chí với bằng chứng kép.",
                "Verified all acceptance criteria with dual-grounded evidence.",
            )
            ms.status = (
                "completed"
                if (ms.deliverables and all(d.is_verified for d in ms.deliverables))
                else "submitted"
            )
            if ms.status == "completed":
                # Synthesis stability boost via FSRS (rating=4 Easy) only when all milestone deliverables pass
                for cid in ms.required_concept_ids:
                    clean_c = str(cid or "").strip()
                    if not clean_c:
                        continue
                    if hasattr(self.graph_store, "record_fsrs_review"):
                        try:
                            self.graph_store.record_fsrs_review(clean_uid, clean_c, rating=4)
                            continue
                        except Exception:
                            pass
                    if hasattr(self.graph_store, "mark_concept_as_learned"):
                        try:
                            self.graph_store.mark_concept_as_learned(clean_c, user_id=clean_uid)
                        except Exception:
                            pass
        else:
            target_deliv.is_verified = False
            target_deliv.feedback = revision.socratic_hint
            ms.status = "submitted"
            for mc_cid, mc_detail, mc_quote in verified_misconceptions:
                persist_verified_misconception(
                    self.graph_store,
                    mc_cid,
                    mc_detail,
                    user_id=clean_uid,
                    evidence_quote=mc_quote,
                    source="project",
                )

        self._recalculate_completion(ws)
        ws.updated_at_ms = now_ms
        self._hydrate_milestone_badges(clean_uid, ws)
        saved_state = self._save_state(resolved_cid, clean_uid, state)
        saved_ws = saved_state.workspace or ws
        updated_ms = next((m for m in saved_ws.milestones if m.milestone_id == ms.milestone_id), ms)
        return updated_ms

    def export_portfolio_markdown(
        self,
        user_id: str,
        course_id: str,
        *,
        project_id: str = "",
        language: str = "",
    ) -> Dict[str, Any]:
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self._resolve_lang(clean_uid, language)
        course = self._require_course(course_id)
        state = self.get_project_state(clean_uid, course_id, language=lang)
        ws = state.workspace
        if ws is None:
            raise ResourceNotFoundError(f"Project workspace not found for course: {course_id}")
        if project_id and ws.project_id != project_id:
            raise ResourceNotFoundError(f"Project workspace mismatch: {project_id}")

        now_ms = int(time.time() * 1000)
        course_title = str(course.get("title") or course_id).strip()
        lines: List[str] = [
            f"# {ws.title}",
            "",
            f"- **{tr(lang, 'Môn học', 'Course')}**: {course_title}",
            f"- **{tr(lang, 'Ngành học', 'Discipline')}**: `{ws.discipline}`",
            f"- **{tr(lang, 'Tiến độ hoàn thành', 'Completion')}**: {ws.completion_percent:.1f}%",
            f"- **{tr(lang, 'Ngôn ngữ', 'Language')}**: `{lang.upper()}`",
            "",
            f"## {tr(lang, 'Tóm tắt Dự án', 'Project Summary')}",
            "",
            ws.summary or tr(lang, "_Chưa có mô tả._", "_No summary provided._"),
            "",
        ]

        if ws.building_blocks:
            lines.append(f"## {tr(lang, 'Khay Nguyên liệu đã mở khóa', 'Unlocked Building Blocks')}")
            lines.append("")
            for blk in ws.building_blocks:
                ref_parts = [p for p in (blk.section_ref, f"p.{blk.page_number}" if blk.page_number is not None else "") if p]
                ref_str = f" ({', '.join(ref_parts)})" if ref_parts else ""
                lines.append(f"### [{blk.kind}] {blk.title}{ref_str}")
                if blk.latex:
                    lines.append("")
                    lines.append(f"$$\n{blk.latex.strip()}\n$$")
                if blk.diagram_spec and blk.diagram_spec.strip():
                    lines.append("")
                    lines.append(f"```mermaid\n{blk.diagram_spec.strip()}\n```")
                if blk.content:
                    lines.append("")
                    lines.append(blk.content.strip())
                lines.append("")

        lines.append(f"## {tr(lang, 'Các Cột mốc & Sản phẩm', 'Milestones & Deliverables')}")
        lines.append("")
        for ms in ws.milestones:
            lines.append(f"### {ms.title} (`{ms.status}`)")
            lines.append(f"- **{tr(lang, 'Chương liên kết', 'Linked Chapter')}**: {ms.linked_chapter}")
            if ms.concept_badges:
                badge_labels: List[str] = []
                for b in ms.concept_badges:
                    b_lbl = b.label
                    if lang == "en" and has_vietnamese_diacritics(b_lbl) and not has_vietnamese_diacritics(b.concept_id):
                        b_lbl = b.concept_id
                    badge_labels.append(f"{b_lbl} (`{b.status}`)")
                badge_str = ", ".join(badge_labels)
                lines.append(f"- **{tr(lang, 'Kiến thức nền', 'Concept Readiness')}**: {badge_str}")
            lines.append("")

            for d in ms.deliverables:
                ver_label = tr(lang, "Đã nghiệm thu", "Verified") if d.is_verified else tr(lang, "Bản nháp", "Draft")
                lines.append(f"#### {d.title} — *{ver_label}*")
                lines.append("")
                if d.draft_content.strip():
                    lines.append(d.draft_content.strip())
                else:
                    lines.append(tr(lang, "_Chưa có nội dung bản nháp._", "_No draft content yet._"))
                lines.append("")

                if d.citations:
                    lines.append(f"**{tr(lang, 'Trích dẫn nguồn', 'Citations')}:**")
                    for cit in d.citations:
                        page_s = f", p.{cit.page_number}" if cit.page_number is not None else ""
                        quote_s = f": \"{cit.quote}\"" if cit.quote else ""
                        lines.append(f"- {cit.source_file} — {cit.section_name}{page_s}{quote_s}")
                    lines.append("")

            if ms.revisions:
                if len(ms.deliverables) >= 2:
                    latest_by_deliv: Dict[str, ProjectSubmissionRevision] = {}
                    for rev in ms.revisions:
                        latest_by_deliv[rev.deliverable_id] = rev
                    revs_to_render = list(latest_by_deliv.values()) or [ms.revisions[-1]]
                else:
                    revs_to_render = [ms.revisions[-1]]
                for latest in revs_to_render:
                    deliv_title = next(
                        (d.title for d in ms.deliverables if d.deliverable_id == latest.deliverable_id),
                        latest.deliverable_id,
                    )
                    header_suffix = f" [{deliv_title}]" if len(ms.deliverables) >= 2 else ""
                    lines.append(
                        f"**{tr(lang, 'Lịch sử nghiệm thu gần nhất', 'Latest Review')}{header_suffix}** "
                        f"(v{latest.version}, {'PASS' if latest.passed else 'REVISION NEEDED'}):"
                    )
                    for cr in latest.criteria_results:
                        lines.append(
                            f"- [{cr.status.upper()}] {cr.criterion_text} "
                            f"(EvidenceGuard: `{'OK' if cr.evidence_guard_passed else 'FAIL'}`)"
                        )
                    lines.append("")

        ascii_title = (
            unicodedata.normalize(
                "NFKD",
                ws.title.strip().replace("đ", "d").replace("Đ", "D"),
            )
            .encode("ascii", "ignore")
            .decode("ascii")
        )
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", ascii_title.lower()).strip("_") or ws.project_id
        return {
            "filename": f"{slug[:60]}_portfolio.md",
            "markdown": "\n".join(lines).strip() + "\n",
            "generated_at_ms": now_ms,
        }
