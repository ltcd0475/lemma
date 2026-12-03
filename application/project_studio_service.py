"""Course-level Project suggestion, chapter-aligned Milestone mapping, and lossless freeze service (Stage 2)."""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from application.discipline_profiler import (
    DISCIPLINE_CATEGORIES,
    DisciplineProfiler,
    build_pedagogy_adapter_for_category,
)
from application.exceptions import ResourceNotFoundError, ValidationError
from application.syllabus_merger import CourseSyllabusBuilder
from core.extension_contracts import (
    ChapterProjectLink,
    CourseProjectState,
    DisciplineCategory,
    ProjectDeliverable,
    ProjectDifficulty,
    ProjectMilestone,
    ProjectMilestoneStatus,
    ProjectSelectionMode,
    ProjectStudioWorkspace,
    ProjectSuggestion,
)


_DIFFICULTY_LEVELS: Tuple[ProjectDifficulty, ProjectDifficulty, ProjectDifficulty] = (
    "starter",
    "intermediate",
    "advanced",
)

_DISCIPLINE_SUGGESTION_TEMPLATES: Dict[str, List[Dict[str, Any]]] = {
    "computer_science": [
        {
            "title_vi": "Xây dựng Module Thực thi & Kiểm thử: {topic}",
            "summary_vi": "Triển khai lõi thuật toán từ {course_title}, kèm bộ unit test và bảng đo độ phức tạp.",
            "project_type": "Software Prototype",
            "deliverables": ["Mã nguồn module cốt lõi", "Bộ test kiểm chứng edge-case", "Sơ đồ kiến trúc dữ liệu"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Benchmark & Trực quan hóa Luồng Xử lý: {topic}",
            "summary_vi": "So sánh hiệu năng nhiều cấu trúc/thuật toán trên dữ liệu thực nghiệm của {course_title}.",
            "project_type": "Algorithmic Benchmark",
            "deliverables": ["Notebook thực nghiệm & benchmark", "Biểu đồ so sánh thời gian/bộ nhớ", "Báo cáo phân tích đánh đổi"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Hệ thống Mini End-to-End Ứng dụng {topic}",
            "summary_vi": "Tích hợp toàn bộ pipeline từ chương đầu đến chương cuối thành sản phẩm chạy thực tế.",
            "project_type": "Interactive ML/Systems Lab",
            "deliverables": ["Ứng dụng/Pipeline hoàn chỉnh", "Sơ đồ luồng hệ thống", "Tài liệu thiết kế & kiểm thử"],
            "estimated_minutes": 240,
        },
    ],
    "stem_theoretical": [
        {
            "title_vi": "Bộ Chứng minh & Kiểm nghiệm Biểu tượng: {topic}",
            "summary_vi": "Hệ thống hóa các định lý trọng tâm của {course_title} kèm kiểm chứng số và phản ví dụ.",
            "project_type": "Mathematical Modeling & Proof",
            "deliverables": ["Sổ tay chứng minh từng bước", "Bảng kiểm tra phản ví dụ & điều kiện biên", "Notebook kiểm nghiệm SymPy"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Mô hình Hóa & Khảo sát Nhạy Tham số: {topic}",
            "summary_vi": "Xây dựng mô hình toán học trực quan hóa nghiệm và sự hội tụ qua các chương.",
            "project_type": "Interactive Visual Explorer",
            "deliverables": ["Mô phỏng tham số tương tác", "Đồ thị khảo sát nghiệm & ổn định", "Báo cáo phân tích toán học"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Nghiên cứu Chuyên đề Liên chương: {topic}",
            "summary_vi": "Kết nối khung lý thuyết nền tảng tới một bài toán mở rộng tổng hợp của {course_title}.",
            "project_type": "Numerical Experiment",
            "deliverables": ["Bài luận mô hình hóa", "Mô phỏng số đối chiếu lý thuyết", "Phụ lục dẫn xuất chi tiết"],
            "estimated_minutes": 220,
        },
    ],
    "engineering_applied": [
        {
            "title_vi": "Thiết kế Sơ đồ Khối & Tính chọn Thông số: {topic}",
            "summary_vi": "Áp dụng công thức thiết kế từ {course_title} để tính chọn thông số kỹ thuật chuẩn xác.",
            "project_type": "System Design & Simulation",
            "deliverables": ["Sơ đồ khối hệ thống", "Bảng tính chọn thông số & sai số", "Báo cáo kiểm tra điều kiện biên"],
            "estimated_minutes": 100,
        },
        {
            "title_vi": "Mô phỏng Đáp ứng Động & Điều chỉnh Tham số: {topic}",
            "summary_vi": "Khảo sát đáp ứng hệ thống dưới các chế độ tải/nhiễu khác nhau theo từng chương.",
            "project_type": "Control/Signal Prototype",
            "deliverables": ["Kịch bản mô phỏng đáp ứng", "Đồ thị phân tích ổn định", "Nhật ký tinh chỉnh thông số"],
            "estimated_minutes": 160,
        },
        {
            "title_vi": "Nguyên mẫu Kỹ thuật & Phân tích Đánh đổi: {topic}",
            "summary_vi": "Thiết kế giải pháp kỹ thuật hoàn chỉnh cân bằng hiệu năng, chi phí và độ tin cậy.",
            "project_type": "Engineering Tradeoff Analysis",
            "deliverables": ["Hồ sơ thiết kế kỹ thuật", "Mô phỏng tổng hợp", "Ma trận đánh đổi phương án"],
            "estimated_minutes": 240,
        },
    ],
    "humanities_law": [
        {
            "title_vi": "Hồ sơ Phân tích Án lệ & Đối chiếu Điều luật: {topic}",
            "summary_vi": "Xây dựng bản đồ lập luận pháp lý/học thuyết và đối chiếu nguồn trích dẫn gốc của {course_title}.",
            "project_type": "Comparative Case & Precedent Memo",
            "deliverables": ["Sơ đồ lập luận & nguồn trích dẫn", "Bảng đối chiếu quan điểm/án lệ", "Tình huống phản biện giả định"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Bản Ghi nhớ Tranh tụng / Phản biện Đa chiều: {topic}",
            "summary_vi": "Phân tích một tình huống phức tạp dưới góc độ nguyên đơn, bị đơn và hội đồng xét xử/học giả.",
            "project_type": "Structured Argument Synthesis",
            "deliverables": ["Cây lập luận đa chiều", "Trích lục điều khoản/tài liệu gốc", "Báo cáo tổng hợp phản biện"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Chuyên luận Phê bình & Khuyến nghị Chính sách: {topic}",
            "summary_vi": "Tổng hợp khung lý thuyết liên chương để đánh giá thực tiễn áp dụng và đề xuất cải cách.",
            "project_type": "Policy/Textual Critique",
            "deliverables": ["Chuyên luận phân tích chuyên sâu", "Ma trận tiêu chí so sánh", "Phụ lục trích dẫn đối chiếu"],
            "estimated_minutes": 210,
        },
    ],
    "social_sciences": [
        {
            "title_vi": "Bản đồ Khung Lý thuyết & Giả thuyết Nghiên cứu: {topic}",
            "summary_vi": "Hệ thống hóa các biến số xã hội, cơ chế nhân quả và tình huống phản biện từ {course_title}.",
            "project_type": "Structured Argument Synthesis",
            "deliverables": ["Sơ đồ cơ chế nhân quả", "Bảng đối chiếu trường phái nghiên cứu", "Đề cương giả thuyết"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Nghiên cứu Tình huống So sánh (Comparative Case Study): {topic}",
            "summary_vi": "So sánh hai bối cảnh xã hội/thể chế bằng bộ tiêu chí rút ra từ từng chương học.",
            "project_type": "Comparative Case & Precedent Memo",
            "deliverables": ["Ma trận so sánh hai bối cảnh", "Trích dẫn nghiên cứu đối chiếu", "Phân tích phản biện giới hạn"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Báo cáo Phân tích Chính sách Công & Tác động Xã hội: {topic}",
            "summary_vi": "Thiết kế đề xuất can thiệp dựa trên bằng chứng thực nghiệm và phản biện các rủi ro ngoại ý.",
            "project_type": "Policy/Textual Critique",
            "deliverables": ["Báo cáo chính sách hoàn chỉnh", "Sơ đồ các bên liên quan", "Phân tích phản biện rủi ro"],
            "estimated_minutes": 210,
        },
    ],
    "economics_finance": [
        {
            "title_vi": "Bản tin Phân tích Chính sách & Cân bằng Thị trường: {topic}",
            "summary_vi": "Kết hợp sơ đồ truyền dẫn chính sách, trích dẫn số liệu và mô hình cung-cầu của {course_title}.",
            "project_type": "Policy Impact Brief",
            "deliverables": ["Sơ đồ kênh truyền dẫn chính sách", "Bảng kịch bản tác động vĩ mô/vi mô", "Phân tích phản biện giả định"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Case Study Định giá / Kinh tế lượng Thực chứng: {topic}",
            "summary_vi": "Phân tích bộ chỉ số thực tế và đối chiếu mô hình lý thuyết qua từng chương.",
            "project_type": "Empirical Market Case Study",
            "deliverables": ["Bộ dữ liệu & bảng tính định lượng", "Biểu đồ độ nhạy biến số", "Báo cáo kết luận đầu tư/chính sách"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Mô hình So sánh Chiến lược Tài chính / Kinh tế Vĩ mô: {topic}",
            "summary_vi": "Đánh giá đa kịch bản rủi ro và phản biện đánh đổi chính sách trên toàn môn học.",
            "project_type": "Comparative Valuation Model",
            "deliverables": ["Mô hình định giá/dự báo tổng hợp", "Ma trận so sánh kịch bản", "Báo cáo khuyến nghị điều hành"],
            "estimated_minutes": 220,
        },
    ],
    "natural_sciences": [
        {
            "title_vi": "Sơ đồ Cơ chế & Kiểm chứng Thực nghiệm: {topic}",
            "summary_vi": "Tổng hợp cơ chế phản ứng/quá trình tự nhiên trong {course_title} kèm bảng dữ liệu đối chứng.",
            "project_type": "Mechanism & Pathway Atlas",
            "deliverables": ["Sơ đồ cơ chế đa bước", "Bảng tính định lượng thực nghiệm", "Ghi chú sai số & điều kiện chuẩn"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Phân tích Dữ liệu Hiện tượng Tự nhiên: {topic}",
            "summary_vi": "Xử lý chuỗi số liệu quan sát và đối chiếu với quy luật lý thuyết qua các chương.",
            "project_type": "Data Analysis Report",
            "deliverables": ["Bảng dữ liệu xử lý", "Đồ thị khớp đường cong", "Báo cáo giải thích hiện tượng"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Thiết kế Đề án Thí nghiệm Tổng hợp: {topic}",
            "summary_vi": "Thiết kế quy trình kiểm chứng giả thuyết khoa học với nhóm đối chứng và phân tích kết quả.",
            "project_type": "Experimental/Clinical Case Study",
            "deliverables": ["Quy trình thí nghiệm chuẩn", "Sơ đồ biến số & đối chứng", "Báo cáo tổng kết khoa học"],
            "estimated_minutes": 210,
        },
    ],
    "medicine_biology": [
        {
            "title_vi": "Bản đồ Con đường Sinh học / Cơ chế Bệnh sinh: {topic}",
            "summary_vi": "Hệ thống hóa cơ chế phân tử/sinh lý trong {course_title} qua sơ đồ tầng tương tác.",
            "project_type": "Mechanism & Pathway Atlas",
            "deliverables": ["Sơ đồ cơ chế sinh học/bệnh sinh", "Bảng đối chiếu dấu hiệu & chỉ số", "Tóm tắt điểm can thiệp"],
            "estimated_minutes": 90,
        },
        {
            "title_vi": "Phân tích Ca Lâm sàng & Chẩn đoán Phân biệt: {topic}",
            "summary_vi": "Vận dụng kiến thức từng chương để lập luận chẩn đoán và loại trừ nguyên nhân.",
            "project_type": "Experimental/Clinical Case Study",
            "deliverables": ["Cây quyết định chẩn đoán phân biệt", "Bảng dữ liệu xét nghiệm/sinh hiệu", "Biện luận hướng xử trí"],
            "estimated_minutes": 150,
        },
        {
            "title_vi": "Tổng quan Bằng chứng & Phác đồ Điều trị: {topic}",
            "summary_vi": "Đối chiếu cơ chế tác dụng, chống chỉ định và nghiên cứu bằng chứng trên toàn môn học.",
            "project_type": "Data Analysis Report",
            "deliverables": ["Báo cáo tổng quan bằng chứng", "Ma trận so sánh phác đồ", "Sơ đồ theo dõi đáp ứng"],
            "estimated_minutes": 210,
        },
    ],
    "general": [
        {
            "title_vi": "Sơ đồ Tổng hợp Tri thức Liên chương: {topic}",
            "summary_vi": "Kết nối các khái niệm cốt lõi của {course_title} thành một bản đồ tư duy có cấu trúc.",
            "project_type": "Applied Concept Synthesis",
            "deliverables": ["Sơ đồ hệ thống khái niệm", "Bảng ví dụ ứng dụng từng chương", "Tóm tắt bài học rút ra"],
            "estimated_minutes": 75,
        },
        {
            "title_vi": "Hồ sơ Nghiên cứu Tình huống Thực tiễn: {topic}",
            "summary_vi": "Áp dụng kiến thức của {course_title} để phân tích một tình huống thực tế đa chiều.",
            "project_type": "Structured Case Brief",
            "deliverables": ["Báo cáo phân tích tình huống", "Bảng tiêu chí đánh giá", "Sơ đồ đề xuất giải pháp"],
            "estimated_minutes": 120,
        },
        {
            "title_vi": "Đồ án Tổng kết Ứng dụng Toàn môn: {topic}",
            "summary_vi": "Tổng hợp thành phẩm hoàn chỉnh xâu chuỗi toàn bộ các chương trong {course_title}.",
            "project_type": "Guided Mini-Capstone",
            "deliverables": ["Sản phẩm tổng kết hoàn chỉnh", "Tài liệu thuyết minh", "Checklist tự đánh giá"],
            "estimated_minutes": 180,
        },
    ],
}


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

    def _resolve_mode_metadata(self, course_id: str, course: Dict[str, Any]) -> Dict[str, Any]:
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
        return {
            "category": category,
            "recommend_no_project": bool(mode_raw.get("recommend_no_project", False)),
            "recommend_no_project_reason": str(mode_raw.get("recommend_no_project_reason") or ""),
        }

    def _get_course_syllabus(self, course_id: str, course: Dict[str, Any], user_id: str) -> Dict[str, Any]:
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
                        c_name = str(chap or "").strip() or "Chương tổng quan"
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

    def get_project_state(self, user_id: str, course_id: str) -> CourseProjectState:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        meta = self._resolve_mode_metadata(course_id, course)
        raw_ps = None
        if hasattr(self.graph_store, "get_course_project_state"):
            try:
                raw_ps = self.graph_store.get_course_project_state(course_id, user_id=clean_uid)
            except Exception:
                raw_ps = None
        if isinstance(raw_ps, dict):
            state = CourseProjectState.model_validate({**raw_ps, "course_id": course_id})
            state.recommend_no_project = meta["recommend_no_project"]
            state.recommend_no_project_reason = meta["recommend_no_project_reason"]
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
    ) -> List[ProjectSuggestion]:
        templates = _DISCIPLINE_SUGGESTION_TEMPLATES.get(category) or _DISCIPLINE_SUGGESTION_TEMPLATES["general"]
        chap_names = [str(c.get("chapter") or "").strip() for c in chapters if str(c.get("chapter") or "").strip()]
        topic_focus = ", ".join(chap_names[:2]) if chap_names else course_title
        suggestions: List[ProjectSuggestion] = []
        for idx, diff in enumerate(_DIFFICULTY_LEVELS):
            tpl = templates[idx % len(templates)]
            sid = f"sug_{course_id[:8]}_{category[:6]}_{diff}_{hashlib.md5(f'{course_id}:{category}:{diff}:{topic_focus}'.encode('utf-8')).hexdigest()[:6]}"
            title = tpl["title_vi"].format(topic=topic_focus, course_title=course_title)
            summary = tpl["summary_vi"].format(topic=topic_focus, course_title=course_title)
            suggestions.append(
                ProjectSuggestion(
                    suggestion_id=sid,
                    title=title,
                    summary=summary,
                    project_type=tpl["project_type"],
                    discipline=category,
                    difficulty=diff,
                    deliverables=list(tpl["deliverables"]),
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
    ) -> CourseProjectState:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        state = self.get_project_state(clean_uid, course_id)
        meta = self._resolve_mode_metadata(course_id, course)
        category: DisciplineCategory = meta["category"]

        if (
            not refresh
            and len(state.suggestions) == 3
            and all(s.discipline == category for s in state.suggestions)
        ):
            state.recommend_no_project = meta["recommend_no_project"]
            state.recommend_no_project_reason = meta["recommend_no_project_reason"]
            return self._save_state(course_id, clean_uid, state)

        if state.suggestions:
            self._archive_suggestions(course_id, clean_uid, state.suggestions)

        syllabus = self._get_course_syllabus(course_id, course, clean_uid)
        chapters = CourseSyllabusBuilder.extract_ordered_chapters(syllabus)
        course_title = str(course.get("title") or "Môn học").strip()
        suggestions = self._build_deterministic_suggestions(
            course_id=course_id,
            course_title=course_title,
            category=category,
            chapters=chapters,
        )

        self._archive_suggestions(course_id, clean_uid, suggestions)
        state.suggestions = suggestions
        state.recommend_no_project = meta["recommend_no_project"]
        state.recommend_no_project_reason = meta["recommend_no_project_reason"]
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

            if chapter_completed or ms.status == "completed":
                ms.status = "completed"
                completed_count += 1
            elif ms.status == "submitted":
                pass
            elif chapter_partial or ms.status == "in_progress":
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
            m.milestone_id == prev_active_id and m.status in {"available", "in_progress"}
            for m in workspace.milestones
        ):
            workspace.active_milestone_id = prev_active_id
        workspace.updated_at_ms = int(time.time() * 1000)
        return workspace

    def _build_milestone_for_chapter(
        self,
        *,
        project_id: str,
        course_id: str,
        order_index: int,
        chapter_desc: Dict[str, Any],
        category: DisciplineCategory,
        project_title: str,
    ) -> Tuple[ProjectMilestone, ChapterProjectLink]:
        chap_name = str(chapter_desc.get("chapter") or f"Chương {order_index + 1}").strip()
        sections = [str(s).strip() for s in (chapter_desc.get("sections") or []) if str(s).strip()]
        units = [u for u in (chapter_desc.get("units") or []) if isinstance(u, dict)]
        doc_ids = [str(d).strip() for d in (chapter_desc.get("doc_ids") or []) if str(d).strip()]

        req_concepts: List[str] = []
        for u in units:
            for sl in (u.get("source_slices") or []):
                if isinstance(sl, dict):
                    for ent in (sl.get("main_entities") or []):
                        e_s = str(ent or "").strip()
                        if e_s and e_s not in req_concepts:
                            req_concepts.append(e_s)

        adapter = build_pedagogy_adapter_for_category(category)
        deliv_types = adapter.get("deliverable_types") or ["report"]
        artifact_type = deliv_types[order_index % len(deliv_types)]
        if artifact_type not in {"code", "notebook", "report", "diagram", "simulation", "dataset", "other"}:
            artifact_type = "report"

        ms_id = f"ms_{hashlib.md5(f'{project_id}:{chap_name}'.encode('utf-8')).hexdigest()[:8]}"
        deliv_id = f"deliv_{ms_id}"
        sec_preview = ", ".join(sections[:3]) if sections else chap_name
        deliverable = ProjectDeliverable(
            deliverable_id=deliv_id,
            title=f"Sản phẩm chặng: {chap_name}",
            description=f"Áp dụng kiến thức từ [{sec_preview}] vào '{project_title}'.",
            artifact_type=artifact_type,  # type: ignore[arg-type]
            acceptance_criteria=[
                f"Liên kết rõ khái niệm trọng tâm của {chap_name}",
                "Có minh chứng/lập luận phù hợp đặc thù ngành học",
            ],
        )

        milestone = ProjectMilestone(
            milestone_id=ms_id,
            title=f"Milestone {order_index + 1}: {chap_name}",
            description=f"Khớp chương '{chap_name}' ({len(sections)} mục học tập).",
            status="available" if order_index == 0 else "locked",
            order_index=order_index,
            linked_chapter=chap_name,
            linked_sections=sections,
            required_concept_ids=req_concepts[:12],
            deliverables=[deliverable],
            acceptance_criteria=list(deliverable.acceptance_criteria),
            estimated_minutes=30 + 15 * max(1, min(len(sections), 4)),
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
    ) -> ProjectStudioWorkspace:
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
        )
        return self._auto_tick_completed_chapters(
            user_id=user_id,
            course_id=course_id,
            workspace=ws,
            chapters=effective_chapters,
        )

    def select_project(
        self,
        user_id: str,
        course_id: str,
        *,
        selection_mode: ProjectSelectionMode,
        suggestion_id: str = "",
        custom_title: str = "",
        custom_summary: str = "",
    ) -> CourseProjectState:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        state = self.get_project_state(clean_uid, course_id)
        meta = self._resolve_mode_metadata(course_id, course)
        category: DisciplineCategory = meta["category"]

        if selection_mode == "none":
            state.enabled = False
            state.frozen = False
            state.selection_mode = "none"
            state.workspace = None
            state.chapter_links = []
            state.recommend_no_project = meta["recommend_no_project"]
            state.recommend_no_project_reason = meta["recommend_no_project_reason"]
            state.updated_at_ms = int(time.time() * 1000)
            return self._save_state(course_id, clean_uid, state)

        syllabus = self._get_course_syllabus(course_id, course, clean_uid)
        chapters = CourseSyllabusBuilder.extract_ordered_chapters(syllabus)

        if selection_mode == "suggested":
            if not state.suggestions:
                state = self.generate_suggestions(clean_uid, course_id, refresh=False)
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
            title = chosen.title
            summary = chosen.summary
        elif selection_mode == "custom":
            clean_title = str(custom_title or "").strip()
            if not clean_title:
                raise ValidationError("Custom project title cannot be empty.")
            title = clean_title
            summary = str(custom_summary or "").strip() or f"Đề tài tự chọn cho môn {course.get('title') or course_id}."
        else:
            raise ValidationError(f"Unsupported project selection_mode: {selection_mode}")

        ws = self._create_workspace_from_chapters(
            user_id=clean_uid,
            course_id=course_id,
            title=title,
            summary=summary,
            category=category,
            chapters=chapters,
        )
        state.enabled = True
        state.frozen = False
        state.selection_mode = selection_mode
        state.workspace = ws
        state.chapter_links = list(ws.chapter_links)
        state.recommend_no_project = meta["recommend_no_project"]
        state.recommend_no_project_reason = meta["recommend_no_project_reason"]
        state.updated_at_ms = int(time.time() * 1000)
        return self._save_state(course_id, clean_uid, state)

    def toggle_project(
        self,
        user_id: str,
        course_id: str,
        *,
        enabled: bool,
    ) -> CourseProjectState:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        state = self.get_project_state(clean_uid, course_id)
        meta = self._resolve_mode_metadata(course_id, course)
        state.recommend_no_project = meta["recommend_no_project"]
        state.recommend_no_project_reason = meta["recommend_no_project_reason"]

        if not enabled:
            state.enabled = False
            state.frozen = bool(state.workspace is not None)
            state.updated_at_ms = int(time.time() * 1000)
            return self._save_state(course_id, clean_uid, state)

        # Re-enable / mid-stream enable
        if state.workspace is not None:
            state.enabled = True
            state.frozen = False
            syllabus = self._get_course_syllabus(course_id, course, clean_uid)
            return self.sync_milestones_with_syllabus(clean_uid, course_id, syllabus=syllabus, force_state=state)

        if not state.suggestions:
            state = self.generate_suggestions(clean_uid, course_id, refresh=False)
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
    ) -> CourseProjectState:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        state = force_state if force_state is not None else self.get_project_state(clean_uid, course_id)
        meta = self._resolve_mode_metadata(course_id, course)
        state.recommend_no_project = meta["recommend_no_project"]
        state.recommend_no_project_reason = meta["recommend_no_project_reason"]

        if state.workspace is None:
            state.updated_at_ms = int(time.time() * 1000)
            return self._save_state(course_id, clean_uid, state)

        resolved_syl = syllabus if isinstance(syllabus, dict) else self._get_course_syllabus(course_id, course, clean_uid)
        chapters = CourseSyllabusBuilder.extract_ordered_chapters(resolved_syl)
        if not chapters:
            if not (course.get("documents") or []):
                ws = state.workspace
                ws.discipline = meta["category"]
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
                state.workspace = ws
                state.chapter_links = list(ws.chapter_links)
                state.updated_at_ms = int(time.time() * 1000)
            return self._save_state(course_id, clean_uid, state)

        ws = state.workspace
        ws.discipline = meta["category"]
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
            chap_name = str(ch.get("chapter") or f"Chương {idx + 1}").strip()
            chap_key = chap_name.lower()
            seen_chap_keys.add(chap_key)
            sections = [str(s).strip() for s in (ch.get("sections") or []) if str(s).strip()]
            doc_ids = [str(d).strip() for d in (ch.get("doc_ids") or []) if str(d).strip()]

            prev_ms = existing_ms_by_chap.get(chap_key)
            if prev_ms is not None:
                prev_ms.order_index = idx
                prev_ms.linked_chapter = chap_name
                if sections:
                    prev_ms.linked_sections = sections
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
                )
                new_milestones.append(ms)
                new_links.append(link)

        # Preserve any already-completed/in-progress/submitted milestones from chapters not in current snapshot
        for prev_ms in ws.milestones:
            ckey = prev_ms.linked_chapter.strip().lower()
            if ckey not in seen_chap_keys and prev_ms.status in {"completed", "in_progress", "submitted"}:
                prev_ms.order_index = len(new_milestones)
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
        state.updated_at_ms = int(time.time() * 1000)
        return self._save_state(course_id, clean_uid, state)

    # ------------------------------------------------------------------
    # IProjectStudioService protocol compliance (Stage 3 boundary safe)
    # ------------------------------------------------------------------

    def create_or_sync_workspace(
        self,
        user_id: str,
        course_id: str,
        chapters: List[str],
    ) -> ProjectStudioWorkspace:
        course = self._require_course(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        state = self.get_project_state(clean_uid, course_id)
        meta = self._resolve_mode_metadata(course_id, course)
        chap_descs = [
            {"chapter": str(ch).strip(), "sections": [], "doc_ids": [], "units": []}
            for ch in (chapters or [])
            if str(ch).strip()
        ]
        if state.workspace is None:
            ws = self._create_workspace_from_chapters(
                user_id=clean_uid,
                course_id=course_id,
                title=f"Project: {course.get('title') or course_id}",
                summary="",
                category=meta["category"],
                chapters=chap_descs,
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
        updated = self.sync_milestones_with_syllabus(clean_uid, course_id, syllabus=fake_syl, force_state=state)
        assert updated.workspace is not None
        return updated.workspace

    def get_workspace(
        self,
        user_id: str,
        course_id: str,
    ) -> Optional[ProjectStudioWorkspace]:
        state = self.get_project_state(user_id, course_id)
        if not state.enabled and state.frozen:
            return None
        return state.workspace

    def sync_chapter_progress(
        self,
        user_id: str,
        course_id: str,
        chapter_name: str,
        learned_concepts: List[str],
    ) -> ProjectStudioWorkspace:
        state = self.get_project_state(user_id, course_id)
        if state.workspace is None:
            return self.create_or_sync_workspace(user_id, course_id, [chapter_name])
        learned_low = {str(c).strip().lower() for c in (learned_concepts or []) if str(c).strip()}
        for ms in state.workspace.milestones:
            if ms.linked_chapter.strip().lower() == str(chapter_name or "").strip().lower():
                req = {c.strip().lower() for c in ms.required_concept_ids if c.strip()}
                if not req or req.issubset(learned_low):
                    ms.status = "completed"
                elif req & learned_low:
                    ms.status = "in_progress"
        completed_cnt = sum(1 for m in state.workspace.milestones if m.status == "completed")
        total_cnt = len(state.workspace.milestones)
        state.workspace.completion_percent = round((completed_cnt / total_cnt) * 100.0, 1) if total_cnt else 0.0
        self._save_state(course_id, user_id, state)
        return state.workspace

    def submit_deliverable(
        self,
        user_id: str,
        project_id: str,
        milestone_id: str,
        deliverable: ProjectDeliverable,
    ) -> ProjectMilestone:
        raise NotImplementedError("Stage 3 Project Studio deliverable submission is out of Stage 2 scope.")
