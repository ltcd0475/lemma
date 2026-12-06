"""Unified application facade for Your Learning."""

from collections.abc import Callable, Iterable, Mapping
import hashlib
import json
import os
import re
import threading
import time
from typing import Any
import uuid

from application.contracts import (
    AnswerResult,
    ChatTurnView,
    CurriculumView,
    DocumentSummary,
    GradeQuizRequest,
    GradingView,
    IngestDocumentRequest,
    KnowledgeGraphView,
    LearningProgress,
    LessonRequest,
    QuestionRequest,
    QuizRequest,
    QuizView,
    ResumeLessonRequest,
    SourceBriefingView,
)
from application.discipline_profiler import (
    DISCIPLINE_CATEGORIES,
    DisciplineProfiler,
    infer_no_project_reason_code,
    localize_no_project_reason,
)
from application.events import ApplicationEvent, EventKind
from application.exceptions import InvalidModeError, OperationFailedError, ResourceNotFoundError, ValidationError
from application.ingestion_service import IngestionService
from application.mode_switch_service import ModeSwitchService
from application.project_studio_service import ProjectStudioService
from application.syllabus_merger import CourseSyllabusBuilder
from core.evidence_guard import persist_verified_misconception
from core.extension_contracts import (
    CourseModeState,
    CourseProjectState,
    DisciplineProfile,
    IngestionModeConfig,
    LosslessModeSwitchRequest,
    ProjectBuildingBlock,
    ProjectDeliverable,
)
from core.i18n import normalize_lang, tr
from application.mappers import (
    map_chat_history,
    map_knowledge_graph,
    map_learning_progress,
    map_runtime_event,
)
from runtime.protocols import fallback_slice_markdown_beats, parse_json_list


class LearningApplication:
    """Groups framework-neutral use cases without pass-through indirection."""

    ALLOWED_QA_MODES = {"AUTO_QA", "LOCAL_QA", "GLOBAL_QA"}

    def __init__(
        self,
        *,
        ingestion: IngestionService,
        runtime_engine: Any,
        vector_store: Any,
        graph_store: Any,
        asset_store: Any = None,
        discipline_profiler: Any = None,
        mode_switch_service: Any = None,
        project_studio_service: Any = None,
    ):
        self.ingestion = ingestion
        self.runtime_engine = runtime_engine
        self.vector_store = vector_store
        self.graph_store = graph_store
        self.asset_store = asset_store
        self._course_mode_lock = threading.RLock()
        self._project_sync_lock = threading.RLock()
        llm_service = getattr(runtime_engine, "llm_service", None) or getattr(ingestion, "llm_service", None)
        self.discipline_profiler = discipline_profiler or DisciplineProfiler(llm_service=llm_service)
        self.mode_switch_service = mode_switch_service or ModeSwitchService(
            graph_store=graph_store,
            vector_store=vector_store,
            runtime_engine=runtime_engine,
            ingestion_service=ingestion,
            profiler=self.discipline_profiler,
        )
        self.project_studio_service = project_studio_service or ProjectStudioService(
            graph_store=graph_store,
            vector_store=vector_store,
            profiler=self.discipline_profiler,
            llm_service=llm_service,
        )
        if hasattr(ingestion, "on_job_update") and getattr(ingestion, "on_job_update", None) is None:
            try:
                ingestion.on_job_update = self._on_ingestion_job_update
            except Exception:
                pass

    def get_user_language(self, user_id: str = "guest_01") -> str:
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        if hasattr(self.graph_store, "get_user_language"):
            try:
                return normalize_lang(self.graph_store.get_user_language(clean_uid))
            except Exception:
                pass
        return "vi"

    def resolve_language(self, user_id: str, explicit_language: Any = "") -> str:
        raw = str(explicit_language or "").strip()
        if raw:
            return normalize_lang(raw)
        return self.get_user_language(user_id)

    def ask(self, request: QuestionRequest) -> AnswerResult:
        mode = request.mode.strip().upper()
        if mode not in self.ALLOWED_QA_MODES:
            raise InvalidModeError(f"Unsupported QA mode: {request.mode}")
        if not request.query.strip():
            raise ValidationError("Question cannot be empty.")
        if mode == "LOCAL_QA" and (not request.target_file.strip() or not request.target_section.strip()):
            raise ValidationError("Local QA requires a target file and section.")

        extra_kwargs: dict[str, Any] = {}
        if request.annotated_image_b64:
            extra_kwargs["annotated_image_b64"] = request.annotated_image_b64
        if request.figure_id:
            extra_kwargs["figure_id"] = request.figure_id
        if request.widget_state:
            extra_kwargs["widget_state"] = request.widget_state
        if request.board_context:
            extra_kwargs["board_context"] = request.board_context
        if request.focused_element_id:
            extra_kwargs["focused_element_id"] = request.focused_element_id
        if getattr(request, "course_id", ""):
            extra_kwargs["course_id"] = str(request.course_id).strip()
        if getattr(request, "playhead_commit", None):
            extra_kwargs["playhead_commit"] = dict(request.playhead_commit)
        if getattr(request, "workspace_telemetry", None):
            extra_kwargs["workspace_telemetry"] = dict(request.workspace_telemetry)
        lang = self.resolve_language(request.user_id, getattr(request, "language", ""))
        if lang != "vi":
            extra_kwargs["language"] = lang

        try:
            try:
                raw = self.runtime_engine.process_action(
                    action_mode=mode,
                    query=request.query,
                    target_file=request.target_file,
                    target_section=request.target_section,
                    user_id=request.user_id,
                    **extra_kwargs,
                )
            except TypeError:
                extra_kwargs.pop("course_id", None)
                extra_kwargs.pop("playhead_commit", None)
                extra_kwargs.pop("workspace_telemetry", None)
                raw = self.runtime_engine.process_action(
                    action_mode=mode,
                    query=request.query,
                    target_file=request.target_file,
                    target_section=request.target_section,
                    user_id=request.user_id,
                    **extra_kwargs,
                )
        except Exception as exc:
            raise OperationFailedError("The question could not be answered.") from exc

        if isinstance(raw, AnswerResult):
            return raw
        if isinstance(raw, dict):
            content = str(raw.get("content", raw.get("answer", "")))
            metadata = {key: value for key, value in raw.items() if key not in {"content", "answer"}}
            return AnswerResult(content=content, metadata=metadata)
        return AnswerResult(content=str(raw))

    def stream_ask(self, request: QuestionRequest, cancel_event: Any = None) -> Iterable[ApplicationEvent]:
        mode = request.mode.strip().upper()
        if mode not in self.ALLOWED_QA_MODES:
            raise InvalidModeError(f"Unsupported QA mode: {request.mode}")
        if not request.query.strip():
            raise ValidationError("Question cannot be empty.")
        if mode == "LOCAL_QA" and (not request.target_file.strip() or not request.target_section.strip()):
            raise ValidationError("Local QA requires a target file and section.")

        if not hasattr(self.runtime_engine, "stream_qa_action"):
            res = self.ask(request)
            if res.content:
                yield ApplicationEvent(kind=EventKind.TOKEN_DELTA, content=res.content, agent_name="professor")
            yield ApplicationEvent(kind=EventKind.FINAL, content=res.content, agent_name="professor", payload=res.metadata)
            return

        lang = self.resolve_language(request.user_id, getattr(request, "language", ""))
        stream_kwargs: dict[str, Any] = {}
        if lang != "vi":
            stream_kwargs["language"] = lang
        if getattr(request, "course_id", ""):
            stream_kwargs["course_id"] = str(request.course_id).strip()
        if getattr(request, "playhead_commit", None):
            stream_kwargs["playhead_commit"] = dict(request.playhead_commit)
        if getattr(request, "workspace_telemetry", None):
            stream_kwargs["workspace_telemetry"] = dict(request.workspace_telemetry)

        def _invoke_stream():
            sentinel = object()
            try:
                it = iter(
                    self.runtime_engine.stream_qa_action(
                        action_mode=mode,
                        query=request.query,
                        target_file=request.target_file,
                        target_section=request.target_section,
                        user_id=request.user_id,
                        annotated_image_b64=request.annotated_image_b64,
                        figure_id=request.figure_id,
                        widget_state=request.widget_state,
                        board_context=request.board_context,
                        focused_element_id=request.focused_element_id,
                        cancel_event=cancel_event,
                        **stream_kwargs,
                    )
                )
                first = next(it, sentinel)
            except TypeError:
                fallback_kw = {
                    k: v
                    for k, v in stream_kwargs.items()
                    if k not in {"course_id", "playhead_commit", "workspace_telemetry"}
                }
                it = iter(
                    self.runtime_engine.stream_qa_action(
                        action_mode=mode,
                        query=request.query,
                        target_file=request.target_file,
                        target_section=request.target_section,
                        user_id=request.user_id,
                        annotated_image_b64=request.annotated_image_b64,
                        figure_id=request.figure_id,
                        widget_state=request.widget_state,
                        board_context=request.board_context,
                        focused_element_id=request.focused_element_id,
                        cancel_event=cancel_event,
                        **fallback_kw,
                    )
                )
                first = next(it, sentinel)
            if first is not sentinel:
                yield first
            yield from it

        yield from self._iter_runtime_events(
            _invoke_stream,
            "The question stream could not be completed.",
        )

    @staticmethod
    def _virtual_course_id(file_name: str) -> str:
        clean = str(file_name or "").strip()
        if clean.startswith("course::"):
            return clean[len("course::"):].strip()
        return ""

    def _get_syllabus_builder(self) -> CourseSyllabusBuilder:
        llm = getattr(self.runtime_engine, "llm_service", None) or getattr(self.ingestion, "llm_service", None)
        return CourseSyllabusBuilder(
            vector_store=self.vector_store,
            graph_store=self.graph_store,
            llm_service=llm,
        )

    def refresh_course_syllabus(
        self,
        course_id: str,
        *,
        user_id: str = "guest_01",
        polish_with_llm: bool = False,
    ) -> dict[str, Any] | None:
        clean_cid = str(course_id or "").strip()
        if not clean_cid or not hasattr(self.graph_store, "get_course"):
            return None
        course = self.graph_store.get_course(clean_cid)
        if not isinstance(course, dict):
            return None
        builder = self._get_syllabus_builder()
        syllabus = builder.build_or_update_syllabus(
            course,
            user_id=user_id.strip() or "guest_01",
            polish_with_llm=polish_with_llm,
        )
        if hasattr(self.graph_store, "save_course_syllabus"):
            self.graph_store.save_course_syllabus(clean_cid, syllabus)
        return syllabus

    def _require_course_exists(self, course_id: str) -> dict[str, Any]:
        clean_cid = str(course_id or "").strip()
        if not clean_cid:
            raise ValidationError("Course ID is required.")
        if not hasattr(self.graph_store, "get_course"):
            raise ResourceNotFoundError(f"Course not found: {clean_cid}")
        course = self.graph_store.get_course(clean_cid)
        if not isinstance(course, dict):
            raise ResourceNotFoundError(f"Course not found: {clean_cid}")
        return course

    def _get_course_mode_lock(self) -> threading.RLock:
        lock = getattr(self, "_course_mode_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._course_mode_lock = lock
        return lock

    def _get_project_sync_lock(self) -> threading.RLock:
        lock = getattr(self, "_project_sync_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._project_sync_lock = lock
        return lock

    def _sync_milestones_for_all_course_users(
        self,
        course_id: str,
        *,
        syllabus: dict[str, Any] | None = None,
        primary_user_id: str = "",
        generate_suggestions_if_deep: bool = False,
        eff_depth: str = "deep",
        rec_no_proj: bool = False,
        language: str = "",
    ) -> None:
        clean_cid = str(course_id or "").strip()
        if not clean_cid or not hasattr(self, "project_studio_service") or self.project_studio_service is None:
            return
        clean_primary = str(primary_user_id or "").strip()
        try:
            with self._get_project_sync_lock():
                course = self.graph_store.get_course(clean_cid) if hasattr(self.graph_store, "get_course") else None
                if not isinstance(course, dict):
                    return
                user_ids: list[str] = []
                p_states = course.get("project_states")
                if isinstance(p_states, dict):
                    user_ids.extend(str(u).strip() for u in p_states.keys() if str(u).strip())
                if not p_states and isinstance(course.get("project_state"), dict):
                    legacy_ws = course["project_state"].get("workspace")
                    legacy_uid = (
                        str(legacy_ws.get("user_id") or "").strip()
                        if isinstance(legacy_ws, dict)
                        else ""
                    )
                    target_legacy_uid = legacy_uid or "guest_01"
                    if target_legacy_uid not in user_ids:
                        user_ids.append(target_legacy_uid)
                if clean_primary and clean_primary not in user_ids:
                    user_ids.append(clean_primary)
                if not user_ids:
                    user_ids = ["guest_01"]

                for target_uid in user_ids:
                    target_lang = self.resolve_language(
                        target_uid,
                        language if (not clean_primary or target_uid == clean_primary) else "",
                    )
                    ps = self.project_studio_service.get_project_state(target_uid, clean_cid, language=target_lang)
                    if ps.workspace is not None:
                        ps = self.project_studio_service.sync_milestones_with_syllabus(
                            target_uid,
                            clean_cid,
                            syllabus=syllabus,
                            force_state=ps,
                            language=target_lang,
                        )
                    elif generate_suggestions_if_deep and target_uid == clean_primary:
                        ps = self.project_studio_service.sync_milestones_with_syllabus(
                            target_uid,
                            clean_cid,
                            syllabus=syllabus,
                            force_state=ps,
                            language=target_lang,
                        )
                    if (
                        generate_suggestions_if_deep
                        and target_uid == clean_primary
                        and eff_depth == "deep"
                        and not rec_no_proj
                        and not ps.suggestions
                    ):
                        self.project_studio_service.generate_suggestions(
                            target_uid,
                            clean_cid,
                            refresh=False,
                            language=target_lang,
                        )
        except Exception:
            pass

    def _on_ingestion_job_update(self, payload: dict[str, Any]) -> None:
        if not isinstance(payload, dict) or not hasattr(self.graph_store, "get_course_mode_state"):
            return
        cid = str(payload.get("course_id") or "").strip()
        fname = str(payload.get("file_name") or "").strip()
        if not cid and fname and hasattr(self.graph_store, "find_course_by_doc"):
            try:
                found = self.graph_store.find_course_by_doc(fname)
                if isinstance(found, dict):
                    cid = str(found.get("course_id") or "").strip()
            except Exception:
                cid = ""
        if not cid:
            return
        should_refresh_syllabus = False
        job_user_id = str(payload.get("user_id") or "").strip()
        try:
            with self._get_course_mode_lock():
                existing = self.graph_store.get_course_mode_state(cid)
                if not isinstance(existing, dict):
                    return
                agg = self.get_ingestion_status(f"course::{cid}")
                raw_status = str(agg.get("status") or payload.get("bg_extraction_status") or "idle").lower()
                if raw_status in {"processing", "active"}:
                    bg_status = "processing"
                elif raw_status in {"pending", "queued"}:
                    bg_status = "pending"
                elif raw_status in {"error", "cancelled"}:
                    bg_status = "idle"
                elif raw_status == "completed":
                    bg_status = "completed"
                else:
                    bg_status = "idle"
                bg_progress = float(agg.get("percent", payload.get("bg_extraction_progress", 0.0)) or 0.0)
                if raw_status in {"error", "cancelled"} and bg_progress >= 100.0 and int(agg.get("total", 0) or 0) <= 0:
                    bg_progress = 0.0
                deep_ready = bool(bg_status == "completed" and bg_progress >= 100.0)
                updated_fields = dict(existing)
                updated_fields["course_id"] = cid
                updated_fields["bg_extraction_status"] = bg_status
                updated_fields["bg_extraction_progress"] = max(0.0, min(100.0, bg_progress))
                updated_fields["deep_ready"] = deep_ready
                updated_fields["updated_at_ms"] = int(time.time() * 1000)
                updated = CourseModeState.model_validate(updated_fields).model_dump()
                if hasattr(self.graph_store, "save_course_mode_state"):
                    self.graph_store.save_course_mode_state(cid, updated)
                should_refresh_syllabus = (bg_status == "completed")
        except Exception:
            return

        if should_refresh_syllabus:
            syllabus = None
            try:
                syllabus = self.refresh_course_syllabus(
                    cid,
                    user_id=job_user_id or "guest_01",
                    polish_with_llm=False,
                )
            except Exception:
                syllabus = None
            self._sync_milestones_for_all_course_users(
                cid,
                syllabus=syllabus,
                primary_user_id=job_user_id,
            )

    def _reconcile_live_ingest_status(
        self,
        course_id: str,
        file_name: str,
        *,
        bg_status: str,
        bg_progress: float,
        deep_ready: bool,
    ) -> tuple[str, float, bool]:
        live_status = bg_status
        live_progress = float(bg_progress)
        live_deep_ready = bool(deep_ready)
        try:
            req_live = self.get_ingestion_status(file_name) if file_name else None
            req_raw = (
                str(req_live.get("status") or "").strip().lower()
                if isinstance(req_live, dict)
                else ""
            )
            if req_raw in {"processing", "active", "pending", "queued"}:
                live_status = "processing" if req_raw in {"processing", "active"} else "pending"
                live_progress = float(req_live.get("percent", live_progress) or 0.0)
                live_deep_ready = False
            elif req_raw in {"error", "cancelled"}:
                course_live = self.get_ingestion_status(f"course::{course_id}")
                live_status = "idle"
                live_progress = float((course_live or {}).get("percent", 0.0) or 0.0)
                live_deep_ready = False
            elif req_raw == "completed":
                course_live = self.get_ingestion_status(f"course::{course_id}")
                course_raw = (
                    str(course_live.get("status") or "").strip().lower()
                    if isinstance(course_live, dict)
                    else ""
                )
                if course_raw in {"processing", "active", "pending", "queued"}:
                    live_status = "processing" if course_raw in {"processing", "active"} else "pending"
                    live_progress = float(course_live.get("percent", live_progress) or 0.0)
                    live_deep_ready = False
                elif course_raw in {"error", "cancelled"}:
                    live_status = "idle"
                    live_progress = float(course_live.get("percent", 0.0) or 0.0)
                    live_deep_ready = False
                elif course_raw == "completed":
                    live_status = "completed"
                    live_progress = 100.0
                    live_deep_ready = True
        except Exception:
            pass
        return live_status, max(0.0, min(100.0, float(live_progress))), bool(live_deep_ready)

    def _resolve_document_profiling_input(self, request: IngestDocumentRequest) -> tuple[str, int, int]:
        """Resolve real extracted text, page_count, and section_count for binary uploads."""
        raw_content = getattr(request, "content", "") or ""
        raw_file_bytes = getattr(request, "file_bytes", None)
        stripped = raw_content.strip()
        is_binary_placeholder = (
            not stripped
            or stripped.startswith("[binary:")
            or (bool(raw_file_bytes) and len(stripped) < 80)
        )

        content_for_profiling = raw_content
        resolved_page_count = 0
        resolved_section_count = 0
        got_extracted_sample = False

        if hasattr(self.ingestion, "get_extracted_text_sample"):
            try:
                sample_res = self.ingestion.get_extracted_text_sample(request.file_name)
                if isinstance(sample_res, tuple) and len(sample_res) == 3:
                    sample_text, s_pages, s_secs = sample_res
                    resolved_page_count = max(0, int(s_pages or 0))
                    resolved_section_count = max(0, int(s_secs or 0))
                    clean_sample = str(sample_text or "").strip()
                    if is_binary_placeholder and clean_sample and not clean_sample.startswith("[binary:"):
                        content_for_profiling = str(sample_text)
                        got_extracted_sample = True
            except Exception:
                pass

        if is_binary_placeholder and not got_extracted_sample and self.vector_store is not None:
            vs_records: list[dict[str, Any]] = []
            if hasattr(self.vector_store, "get_all_sections_for_file"):
                try:
                    raw_recs = self.vector_store.get_all_sections_for_file(request.file_name)
                    if isinstance(raw_recs, list):
                        vs_records = raw_recs
                except Exception:
                    vs_records = []
            if not vs_records and hasattr(self.vector_store, "get_section_exact"):
                try:
                    raw_recs = self.vector_store.get_section_exact(request.file_name, "")
                    if isinstance(raw_recs, list):
                        vs_records = raw_recs
                except Exception:
                    vs_records = []

            if vs_records:
                parts: list[str] = []
                total_len = 0
                max_page = resolved_page_count
                sec_cnt = 0
                max_chars = 16000
                for rec in vs_records:
                    if not isinstance(rec, dict):
                        continue
                    meta = rec.get("metadata") or {}
                    rec_type = str(meta.get("type") or "").strip()
                    if rec_type and rec_type != "section_anchor":
                        continue
                    sec_cnt += 1
                    end_p = meta.get("end_page") or meta.get("start_page") or 0
                    try:
                        max_page = max(max_page, int(end_p or 0))
                    except (TypeError, ValueError):
                        pass
                    raw_pc = str(rec.get("page_content") or "").strip()
                    if raw_pc.startswith("[Pedagogical Context:") and "]\n\n" in raw_pc:
                        clean_pc = raw_pc.split("]\n\n", 1)[1].strip() or raw_pc
                    else:
                        clean_pc = raw_pc
                    if clean_pc and total_len < max_chars:
                        rem = max_chars - total_len
                        snip = clean_pc[:rem]
                        parts.append(snip)
                        total_len += len(snip) + 2
                fallback_text = "\n\n".join(parts).strip()[:max_chars]
                if fallback_text:
                    content_for_profiling = fallback_text
                if max_page > 0:
                    resolved_page_count = max_page
                if sec_cnt > 0:
                    resolved_section_count = sec_cnt

        return content_for_profiling, resolved_page_count, resolved_section_count

    def _sync_course_mode_and_project_on_ingest(
        self,
        request: IngestDocumentRequest,
        course_id: str,
        *,
        bg_status: str,
        bg_progress: float,
        deep_ready: bool,
        language: str = "",
    ) -> None:
        clean_cid = str(course_id or "").strip()
        if not clean_cid or not hasattr(self.graph_store, "get_course"):
            return
        course = self.graph_store.get_course(clean_cid)
        if not isinstance(course, dict):
            return
        uid = str(getattr(request, "user_id", "guest_01") or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(uid, language or getattr(request, "language", ""))

        toc: dict[str, list[str]] = {}
        if hasattr(self.graph_store, "get_table_of_contents"):
            try:
                raw_toc = self.graph_store.get_table_of_contents(request.file_name)
                if isinstance(raw_toc, dict):
                    toc = raw_toc
            except Exception:
                toc = {}

        content_for_profiling, resolved_page_count, resolved_section_count = (
            self._resolve_document_profiling_input(request)
        )
        doc_title = getattr(request, "display_name", "") or getattr(request, "file_name", "")
        auto_prof = self.discipline_profiler.profile_document(
            content_for_profiling,
            toc,
            title=doc_title,
            page_count=resolved_page_count,
        )
        rec_no_proj, rec_reason_code, rec_reason = self.discipline_profiler.classify_reference_or_short_doc(
            content_for_profiling,
            toc,
            title=doc_title,
            page_count=resolved_page_count,
            section_count=resolved_section_count,
            language=lang,
        )

        raw_cfg = getattr(request, "ingestion_config", None) or {}
        req_depth = str(
            getattr(request, "depth_choice", None)
            or raw_cfg.get("depth_choice")
            or ""
        ).strip().lower()
        req_override = getattr(request, "discipline_override", None) or raw_cfg.get("discipline_override")
        if req_override is not None:
            req_override = str(req_override).strip().lower() or None
            if req_override and req_override not in DISCIPLINE_CATEGORIES:
                req_override = None

        with self._get_course_mode_lock():
            latest_course = self.graph_store.get_course(clean_cid)
            if isinstance(latest_course, dict):
                course = latest_course

            existing_mode = (
                self.graph_store.get_course_mode_state(clean_cid)
                if hasattr(self.graph_store, "get_course_mode_state")
                else None
            )

            prior_auto_prof: DisciplineProfile | None = None
            raw_prior_auto = (
                self.graph_store.get_course_auto_discipline_profile(clean_cid)
                if hasattr(self.graph_store, "get_course_auto_discipline_profile")
                else None
            )
            if isinstance(raw_prior_auto, dict):
                try:
                    prior_auto_prof = DisciplineProfile.model_validate(raw_prior_auto)
                except Exception:
                    prior_auto_prof = None
            elif (
                isinstance(existing_mode, dict)
                and not existing_mode.get("discipline_override")
                and isinstance(existing_mode.get("discipline_profile"), dict)
            ):
                try:
                    prior_auto_prof = DisciplineProfile.model_validate(existing_mode["discipline_profile"])
                except Exception:
                    prior_auto_prof = None

            eff_auto_prof = auto_prof
            if prior_auto_prof is not None and prior_auto_prof.category != "general":
                if auto_prof.category == "general" or auto_prof.confidence <= prior_auto_prof.confidence:
                    eff_auto_prof = prior_auto_prof

            if hasattr(self.graph_store, "save_course_auto_discipline_profile"):
                try:
                    self.graph_store.save_course_auto_discipline_profile(clean_cid, eff_auto_prof.model_dump())
                except Exception:
                    pass

            if isinstance(existing_mode, dict):
                eff_depth = "express" if str(existing_mode.get("depth_mode") or "").lower() == "express" else "deep"
                eff_override = existing_mode.get("discipline_override") or req_override
                # Multi-doc courses become substantive if any attached doc is substantive
                doc_cnt = len(course.get("documents") or [])
                if doc_cnt > 1 and (not existing_mode.get("recommend_no_project", False) or not rec_no_proj):
                    rec_no_proj = False
                    rec_reason = ""
                    rec_reason_code = ""
                elif existing_mode.get("recommend_no_project") and rec_no_proj:
                    existing_code = str(existing_mode.get("recommend_no_project_reason_code") or "").strip()
                    existing_reason = str(existing_mode.get("recommend_no_project_reason") or "").strip()
                    if existing_code or existing_reason:
                        rec_reason_code = existing_code or infer_no_project_reason_code(existing_reason)
                        rec_reason = localize_no_project_reason(
                            rec_reason_code,
                            lang,
                            fallback_reason=existing_reason,
                        )
            else:
                eff_depth = "express" if req_depth == "express" else "deep"
                eff_override = req_override

            final_prof = (
                self.discipline_profiler.apply_discipline_override(eff_auto_prof, eff_override)
                if eff_override
                else eff_auto_prof
            )

            live_bg_status, live_bg_progress, live_deep_ready = self._reconcile_live_ingest_status(
                clean_cid,
                request.file_name,
                bg_status=bg_status,
                bg_progress=bg_progress,
                deep_ready=deep_ready,
            )

            mode_state = CourseModeState(
                course_id=clean_cid,
                depth_mode=eff_depth,  # type: ignore[arg-type]
                discipline_profile=final_prof,
                discipline_override=eff_override,  # type: ignore[arg-type]
                bg_extraction_status=live_bg_status,  # type: ignore[arg-type]
                bg_extraction_progress=live_bg_progress,
                deep_ready=live_deep_ready,
                recommend_no_project=bool(rec_no_proj),
                recommend_no_project_reason=rec_reason,
                recommend_no_project_reason_code=rec_reason_code,
                updated_at_ms=int(time.time() * 1000),
            ).model_dump()

            if hasattr(self.graph_store, "save_course_mode_state"):
                self.graph_store.save_course_mode_state(clean_cid, mode_state)

        # Refresh syllabus & sync project milestones across all course users
        syllabus = None
        try:
            syllabus = self.refresh_course_syllabus(clean_cid, user_id=uid, polish_with_llm=False)
        except Exception:
            syllabus = None

        self._sync_milestones_for_all_course_users(
            clean_cid,
            syllabus=syllabus,
            primary_user_id=uid,
            generate_suggestions_if_deep=True,
            eff_depth=eff_depth,
            rec_no_proj=bool(rec_no_proj),
            language=lang,
        )

    def ingest(self, request: IngestDocumentRequest, *, language: str = "") -> Iterable[ApplicationEvent]:
        uid = str(getattr(request, "user_id", "guest_01") or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(uid, language or getattr(request, "language", ""))
        meta = self._finalize_course_attachment(request, language=lang)
        cid = str(getattr(request, "course_id", "") or meta.get("course_id") or "").strip()

        def _stream_and_sync() -> Iterable[ApplicationEvent]:
            synced = False
            for ev in self.ingestion.ingest(request):
                if ev.kind == EventKind.FINAL and cid and not synced:
                    synced = True
                    try:
                        self._sync_course_mode_and_project_on_ingest(
                            request,
                            cid,
                            bg_status="completed",
                            bg_progress=100.0,
                            deep_ready=True,
                            language=lang,
                        )
                    except Exception:
                        pass
                yield ev

        return _stream_and_sync()

    def ingest_fast_start(self, request: IngestDocumentRequest, *, language: str = "") -> dict[str, Any]:
        if not request.file_name or not request.file_name.strip():
            raise ValidationError("Document file_name is required.")
        if not request.content or not request.content.strip():
            raise ValidationError("Document content cannot be empty.")
        uid = str(getattr(request, "user_id", "guest_01") or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(uid, language or getattr(request, "language", ""))
        meta = self._finalize_course_attachment(request, language=lang)
        cid = str(getattr(request, "course_id", "") or meta.get("course_id") or "").strip()
        if cid and not getattr(request, "course_id", ""):
            request = IngestDocumentRequest(
                content=request.content,
                file_name=request.file_name,
                user_id=request.user_id,
                file_bytes=request.file_bytes,
                course_id=cid,
                course_title=meta.get("course_title", request.course_title),
                display_name=meta.get("display_name", request.display_name),
                ingestion_config=request.ingestion_config,
                depth_choice=getattr(request, "depth_choice", None),
                discipline_override=getattr(request, "discipline_override", None),
                language=lang,
            )
        result = self.ingestion.ingest_fast_start(request)
        if cid:
            raw_status = str((result or {}).get("status") or "processing").lower() if isinstance(result, dict) else "processing"
            bg_status = "completed" if raw_status == "completed" else "processing"
            bg_pct = float((result or {}).get("percent", 0.0) or 0.0) if isinstance(result, dict) else 0.0
            deep_ready = bool((result or {}).get("deep_ready", bg_status == "completed")) if isinstance(result, dict) else False
            try:
                self._sync_course_mode_and_project_on_ingest(
                    request,
                    cid,
                    bg_status=bg_status,
                    bg_progress=bg_pct,
                    deep_ready=deep_ready,
                    language=lang,
                )
            except Exception:
                pass
        return result

    @staticmethod
    def _pretty_stem(raw_name: str, language: str = "vi") -> str:
        clean = re.sub(r"^doc_[0-9a-f]{8}__", "", os.path.basename(str(raw_name or "").strip()))
        stem = os.path.splitext(clean)[0].strip()
        return stem or clean or tr(language, "Môn học mới", "New Course")

    def _finalize_course_attachment(
        self,
        request: IngestDocumentRequest,
        *,
        language: str = "",
    ) -> dict[str, str]:
        doc_id = str(request.file_name or "").strip()
        uid = str(getattr(request, "user_id", "guest_01") or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(uid, language or getattr(request, "language", ""))
        if not doc_id or not hasattr(self.graph_store, "attach_document_to_course"):
            return {"course_id": "", "course_title": "", "display_name": self._pretty_stem(doc_id, lang)}
        cid = str(getattr(request, "course_id", "") or "").strip()
        c_title = str(getattr(request, "course_title", "") or "").strip()
        disp = str(getattr(request, "display_name", "") or "").strip() or self._pretty_stem(doc_id, lang)

        if cid:
            existing = self.graph_store.get_course(cid) if hasattr(self.graph_store, "get_course") else None
            if existing is None and hasattr(self.graph_store, "create_course"):
                self.graph_store.create_course(title=c_title or disp, course_id=cid)
            course = self.graph_store.attach_document_to_course(
                course_id=cid,
                doc_id=doc_id,
                display_name=disp,
            )
            return {
                "course_id": cid,
                "course_title": str(course.get("title") or c_title or disp),
                "display_name": disp,
            }

        existing_course = (
            self.graph_store.find_course_by_doc(doc_id)
            if hasattr(self.graph_store, "find_course_by_doc")
            else None
        )
        if existing_course is not None:
            return {
                "course_id": str(existing_course.get("course_id") or ""),
                "course_title": str(existing_course.get("title") or ""),
                "display_name": disp,
            }

        auto_title = c_title or disp
        auto_cid = (
            f"course_auto_{hashlib.md5(doc_id.encode('utf-8')).hexdigest()[:8]}"
            if not c_title
            else f"course_{uuid.uuid4().hex[:8]}"
        )
        if hasattr(self.graph_store, "create_course"):
            self.graph_store.create_course(title=auto_title, course_id=auto_cid)
        course = self.graph_store.attach_document_to_course(
            course_id=auto_cid,
            doc_id=doc_id,
            display_name=disp,
        )
        return {
            "course_id": auto_cid,
            "course_title": str(course.get("title") or auto_title),
            "display_name": disp,
        }

    def prepare_ingest_request(
        self,
        *,
        raw_name: str,
        content: str,
        file_bytes: bytes | None = None,
        user_id: str = "local_user",
        course_id: str = "",
        course_title: str = "",
        display_name: str = "",
        depth_choice: str | None = None,
        discipline_override: str | None = None,
        ingestion_config: dict[str, Any] | None = None,
        language: str = "",
    ) -> tuple[IngestDocumentRequest, dict[str, str]]:
        lang = self.resolve_language(user_id, language)
        clean_raw = str(raw_name or "").strip() or "uploaded_doc.md"
        clean_cid = str(course_id or "").strip()
        clean_ctitle = str(course_title or "").strip()
        clean_disp = str(display_name or "").strip()

        raw_cfg = dict(ingestion_config or {})
        raw_depth_input = depth_choice if depth_choice is not None else raw_cfg.get("depth_choice")
        req_depth = "express" if str(raw_depth_input or "deep").strip().lower() == "express" else "deep"
        raw_ovr_input = discipline_override if discipline_override is not None else raw_cfg.get("discipline_override")
        req_override = str(raw_ovr_input).strip().lower() if raw_ovr_input else None

        def _build_mode_cfg(resolved_depth: str, resolved_override: str | None) -> dict[str, Any]:
            return IngestionModeConfig(
                depth_choice="express" if resolved_depth == "express" else "deep",
                discipline_override=resolved_override,  # type: ignore[arg-type]
                auto_detect_discipline=bool(raw_cfg.get("auto_detect_discipline", True)),
                extract_visual_figures=True,
                build_full_dag=True,
                preserve_raw_chunks=bool(raw_cfg.get("preserve_raw_chunks", True)),
            ).model_dump()

        has_workspace_params = bool(clean_cid or clean_ctitle or clean_disp)
        if not has_workspace_params:
            req = IngestDocumentRequest(
                file_name=clean_raw,
                content=content,
                file_bytes=file_bytes,
                user_id=user_id,
                ingestion_config=_build_mode_cfg(req_depth, req_override),
                depth_choice=req_depth if raw_depth_input is not None else None,
                discipline_override=req_override,
                language=lang,
            )
            meta = self._finalize_course_attachment(req, language=lang)
            meta["depth_choice"] = req_depth
            meta["inherited_from_course"] = "false"
            meta["language"] = lang
            return req, meta

        safe_base = re.sub(r"[^a-zA-Z0-9._-]+", "_", os.path.basename(clean_raw)).strip("_") or "document.md"
        doc_id = f"doc_{uuid.uuid4().hex[:8]}__{safe_base}"
        final_disp = clean_disp or self._pretty_stem(clean_raw, lang)

        existing_course: dict[str, Any] | None = None
        if clean_cid and hasattr(self.graph_store, "get_course"):
            existing_course = self.graph_store.get_course(clean_cid)

        inherited_from_course = False
        resolved_depth = req_depth
        resolved_override = req_override
        if isinstance(existing_course, dict):
            existing_mode = existing_course.get("mode_state") if isinstance(existing_course.get("mode_state"), dict) else {}
            if existing_mode or existing_course.get("documents"):
                inherited_from_course = True
                if existing_mode:
                    resolved_depth = (
                        "express"
                        if str(existing_mode.get("depth_mode") or "").strip().lower() == "express"
                        else "deep"
                    )
                    if existing_mode.get("discipline_override"):
                        resolved_override = str(existing_mode["discipline_override"]).strip().lower()

        if not clean_cid:
            clean_cid = f"course_{uuid.uuid4().hex[:8]}"
            if hasattr(self.graph_store, "create_course"):
                self.graph_store.create_course(title=clean_ctitle or final_disp, course_id=clean_cid)
        elif existing_course is None:
            if hasattr(self.graph_store, "create_course"):
                self.graph_store.create_course(title=clean_ctitle or final_disp, course_id=clean_cid)

        course_title_resolved = clean_ctitle or final_disp
        if hasattr(self.graph_store, "attach_document_to_course"):
            attached = self.graph_store.attach_document_to_course(
                course_id=clean_cid,
                doc_id=doc_id,
                display_name=final_disp,
                original_filename=clean_raw,
            )
            course_title_resolved = str(attached.get("title") or course_title_resolved)

        req = IngestDocumentRequest(
            file_name=doc_id,
            content=content,
            file_bytes=file_bytes,
            user_id=user_id,
            course_id=clean_cid,
            course_title=course_title_resolved,
            display_name=final_disp,
            ingestion_config=_build_mode_cfg(resolved_depth, resolved_override),
            depth_choice=resolved_depth,
            discipline_override=resolved_override,
            language=lang,
        )
        return req, {
            "doc_id": doc_id,
            "course_id": clean_cid,
            "course_title": course_title_resolved,
            "display_name": final_disp,
            "depth_choice": resolved_depth,
            "inherited_from_course": "true" if inherited_from_course else "false",
            "language": lang,
        }

    def _get_vector_section_statuses_for_doc(self, doc_id: str) -> dict[str, str]:
        if self.vector_store is None:
            return {}
        raw_recs: Any = None
        if hasattr(self.vector_store, "get_all_sections_for_file"):
            try:
                cand = self.vector_store.get_all_sections_for_file(doc_id)
                if isinstance(cand, list):
                    raw_recs = cand
            except Exception:
                raw_recs = None
        if not raw_recs and hasattr(self.vector_store, "get_section_exact"):
            try:
                cand = self.vector_store.get_section_exact(doc_id, "")
                if isinstance(cand, list):
                    raw_recs = cand
            except Exception:
                raw_recs = None
        if not isinstance(raw_recs, list):
            return {}
        out: dict[str, str] = {}
        for rec in raw_recs:
            if not isinstance(rec, dict):
                continue
            meta = rec.get("metadata") or {}
            if str(meta.get("type") or "").strip().lower() == "curriculum_group":
                continue
            sec = str(meta.get("section") or meta.get("Section") or "").strip()
            if not sec:
                continue
            st = str(meta.get("ingestion_status") or "ready").strip().lower()
            if st in {"processing", "active"}:
                norm_st = "processing"
            elif st in {"pending", "queued", "cancelled"}:
                norm_st = "pending"
            elif st == "error":
                norm_st = "error"
            else:
                norm_st = "ready"
            out[sec] = norm_st
        return out

    def _resolve_doc_status_with_vector_fallback(
        self,
        doc_id: str,
        *,
        pre_fetched: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if pre_fetched is not None:
            st = dict(pre_fetched)
        else:
            try:
                st = dict(self.ingestion.get_ingestion_status(doc_id) or {})
            except Exception:
                st = {}
        doc_status = str(st.get("status") or "idle").strip().lower()
        if doc_status == "idle" and not (st.get("sections") or {}):
            vec_map = self._get_vector_section_statuses_for_doc(doc_id)
            if vec_map:
                vec_total = len(vec_map)
                vec_completed = sum(1 for v in vec_map.values() if v == "ready")
                pct = round((vec_completed / max(1, vec_total)) * 100.0, 1)
                all_ready = vec_completed >= vec_total
                st["sections"] = vec_map
                st["total"] = vec_total
                st["completed"] = vec_completed
                st["percent"] = pct
                st["status"] = "completed" if all_ready else "idle"
                st["bg_extraction_status"] = "completed" if all_ready else "idle"
                st["bg_extraction_progress"] = pct
                st["deep_ready"] = all_ready
        return st

    def _persisted_mode_is_incomplete(self, course_id: str) -> bool:
        if not hasattr(self.graph_store, "get_course_mode_state"):
            return False
        try:
            raw_ms = self.graph_store.get_course_mode_state(course_id)
        except Exception:
            raw_ms = None
        if not isinstance(raw_ms, dict):
            return False
        bg_st = str(raw_ms.get("bg_extraction_status") or "").strip().lower()
        deep_r = bool(raw_ms.get("deep_ready", False))
        return (not deep_r) and (bg_st != "completed")

    def _aggregate_virtual_slice_status(
        self,
        unit: dict[str, Any],
        raw_status_by_doc: dict[str, dict[str, Any]],
        *,
        default_idle_status: str = "ready",
    ) -> str:
        states: list[str] = []
        for sl in (unit.get("source_slices") or []):
            if not isinstance(sl, dict):
                continue
            did = str(sl.get("doc_id") or "").strip()
            sec = str(sl.get("section") or "").strip()
            doc_raw = raw_status_by_doc.get(did) or {}
            st_map = doc_raw.get("sections") or {}
            doc_status = str(doc_raw.get("status") or "").strip().lower()
            slice_st = str(sl.get("ingestion_status") or "").strip().lower()
            if sec in st_map and str(st_map.get(sec) or "").strip():
                st = str(st_map.get(sec)).strip().lower()
            elif doc_status == "error":
                st = "error"
            elif doc_status in {"cancelled", "processing", "pending", "queued", "active"}:
                st = "pending"
            elif doc_status == "idle":
                if slice_st in {"error", "pending", "queued", "processing", "active", "ready"}:
                    st = "pending" if slice_st in {"queued", "processing", "active"} else slice_st
                else:
                    st = default_idle_status
            else:
                st = "ready"
            states.append(st)
        if any(s in {"processing", "active"} for s in states):
            return "processing"
        if any(s in {"pending", "queued"} for s in states):
            return "pending"
        if any(s == "error" for s in states):
            return "error"
        return "ready"

    def get_ingestion_status(self, file_name: str) -> dict[str, Any]:
        self._require_file_name(file_name)
        cid = self._virtual_course_id(file_name)
        if not cid:
            return self._resolve_doc_status_with_vector_fallback(file_name)
        _, doc_ids = self._resolve_course_scope(cid)
        raw_by_doc: dict[str, dict[str, Any]] = {}
        total = 0
        completed = 0
        overall_states: list[str] = []
        has_any_live_job = False
        for did in doc_ids:
            try:
                live_st = self.ingestion.get_ingestion_status(did) or {}
            except Exception:
                live_st = {}
            live_status = str(live_st.get("status") or "idle").strip().lower()
            if live_status != "idle":
                has_any_live_job = True
            st = self._resolve_doc_status_with_vector_fallback(did, pre_fetched=live_st)
            raw_by_doc[did] = st
            total += int(st.get("total", 0) or 0)
            completed += int(st.get("completed", 0) or 0)
            overall_states.append(str(st.get("status") or "idle").lower())

        syllabus = (
            self.graph_store.get_course_syllabus(cid)
            if hasattr(self.graph_store, "get_course_syllabus")
            else None
        )
        if not isinstance(syllabus, dict) or not syllabus.get("units"):
            syllabus = self.refresh_course_syllabus(cid, polish_with_llm=False) or {}

        persisted_incomplete = (not has_any_live_job) and self._persisted_mode_is_incomplete(cid)
        default_idle_st = "pending" if persisted_incomplete else "ready"

        unit_sections: dict[str, str] = {}
        for u in (syllabus.get("units") or []):
            if isinstance(u, dict) and u.get("title"):
                unit_sections[str(u["title"])] = self._aggregate_virtual_slice_status(
                    u,
                    raw_by_doc,
                    default_idle_status=default_idle_st,
                )

        if not doc_ids:
            pct = 0.0
            agg_status = "idle"
        else:
            has_pending_unit = any(v in {"pending", "queued", "processing", "active"} for v in unit_sections.values())
            has_error_unit = any(v == "error" for v in unit_sections.values())
            if total <= 0 and unit_sections:
                total = len(unit_sections)
                completed = sum(1 for v in unit_sections.values() if v == "ready")
            elif not has_any_live_job and (has_pending_unit or has_error_unit) and completed >= total and unit_sections:
                total = max(total, len(unit_sections))
                completed = min(completed, sum(1 for v in unit_sections.values() if v == "ready"))
            has_active = any(s in {"processing", "queued", "active"} for s in overall_states)
            has_pending = any(s == "pending" for s in overall_states)
            has_error = any(s == "error" for s in overall_states)
            has_cancelled = any(s == "cancelled" for s in overall_states)
            all_completed = all(s == "completed" for s in overall_states)
            if total > 0:
                pct = round((completed / total) * 100.0, 1)
                if (has_pending_unit or has_error_unit or not all_completed) and pct >= 100.0 and not (
                    not has_any_live_job and all_completed and not has_pending_unit and not has_error_unit
                ):
                    pct = 99.9
            else:
                pct = 100.0 if (all_completed and not has_error and not has_cancelled and not persisted_incomplete) else 0.0
            if has_active:
                agg_status = "processing"
            elif has_pending:
                agg_status = "pending"
            elif has_error:
                agg_status = "error"
            elif has_cancelled:
                agg_status = "cancelled"
            elif all_completed and not has_pending_unit and not has_error_unit:
                agg_status = "completed"
            elif not has_any_live_job:
                all_docs_had_no_vec = all(not (raw_by_doc.get(d, {}).get("sections")) for d in doc_ids)
                if (
                    unit_sections
                    and total > 0
                    and completed >= total
                    and not has_pending_unit
                    and not has_error_unit
                    and (all_completed or (not persisted_incomplete and all_docs_had_no_vec))
                ):
                    agg_status = "completed"
                else:
                    agg_status = "idle"
            else:
                agg_status = "idle"

        return {
            "file_name": file_name,
            "course_id": cid,
            "status": agg_status,
            "total": total,
            "completed": completed,
            "percent": pct,
            "sections": unit_sections,
        }

    def prioritize_section(
        self,
        file_name: str,
        section_name: str,
        wait_seconds: float = 0.0,
    ) -> dict[str, Any]:
        self._require_file_name(file_name)
        if not section_name.strip():
            raise ValidationError("Section name is required.")
        cid = self._virtual_course_id(file_name)
        if not cid:
            return self.ingestion.prioritize_section(file_name, section_name, wait_seconds=wait_seconds)
        syllabus = (
            self.graph_store.get_course_syllabus(cid)
            if hasattr(self.graph_store, "get_course_syllabus")
            else None
        )
        if not isinstance(syllabus, dict) or not syllabus.get("units"):
            syllabus = self.refresh_course_syllabus(cid, polish_with_llm=False) or {}
        clean_target = section_name.strip()
        low_target = clean_target.lower()
        matched_unit = next(
            (
                u for u in (syllabus.get("units") or [])
                if isinstance(u, dict)
                and (
                    str(u.get("title") or "").strip().lower() == low_target
                    or str(u.get("unit_id") or "").strip() == clean_target
                )
            ),
            None,
        )
        slice_results: list[dict[str, Any]] = []
        if isinstance(matched_unit, dict):
            for sl in (matched_unit.get("source_slices") or []):
                if not isinstance(sl, dict) or not sl.get("doc_id") or not sl.get("section"):
                    continue
                try:
                    slice_results.append(
                        self.ingestion.prioritize_section(
                            str(sl["doc_id"]),
                            str(sl["section"]),
                            wait_seconds=wait_seconds,
                        )
                    )
                except Exception:
                    pass
        return {
            "file_name": file_name,
            "section": section_name,
            "status": "prioritized" if slice_results else "ready",
            "results": slice_results,
        }

    def _iter_runtime_events(
        self,
        stream_factory: Callable[[], Iterable[Any]],
        error_message: str,
    ) -> Iterable[ApplicationEvent]:
        try:
            for raw in stream_factory():
                if isinstance(raw, ApplicationEvent):
                    yield raw
                elif isinstance(raw, Mapping):
                    yield map_runtime_event(raw)
                else:
                    yield ApplicationEvent(kind=EventKind.CHUNK, content=str(raw))
        except Exception as exc:
            yield ApplicationEvent(
                kind=EventKind.ERROR,
                message=error_message,
                payload={"exception_type": type(exc).__name__},
            )

    def stream_lesson(self, request: LessonRequest) -> Iterable[ApplicationEvent]:
        if not request.target_file.strip() or not request.target_section.strip():
            raise ValidationError("Lesson delivery requires a target file and section.")
        if not request.step_data:
            raise ValidationError("Lesson step data is required.")

        extra_lesson_kwargs: dict[str, Any] = {}
        if request.cancel_event is not None:
            extra_lesson_kwargs["cancel_event"] = request.cancel_event
        if getattr(request, "workspace_telemetry", None):
            extra_lesson_kwargs["workspace_telemetry"] = dict(request.workspace_telemetry)
        lang = self.resolve_language(request.user_id, getattr(request, "language", ""))
        if lang != "vi":
            extra_lesson_kwargs["language"] = lang

        def _invoke_lesson():
            sentinel = object()
            try:
                it = iter(
                    self.runtime_engine.process_action(
                        action_mode="LEARNING",
                        target_file=request.target_file,
                        target_section=request.target_section,
                        step_data=request.step_data,
                        user_id=request.user_id,
                        **extra_lesson_kwargs,
                    )
                )
                first = next(it, sentinel)
            except TypeError:
                fallback_kw = {k: v for k, v in extra_lesson_kwargs.items() if k != "workspace_telemetry"}
                it = iter(
                    self.runtime_engine.process_action(
                        action_mode="LEARNING",
                        target_file=request.target_file,
                        target_section=request.target_section,
                        step_data=request.step_data,
                        user_id=request.user_id,
                        **fallback_kw,
                    )
                )
                first = next(it, sentinel)
            if first is not sentinel:
                yield first
            yield from it

        return self._iter_runtime_events(
            _invoke_lesson,
            "The lesson could not be completed.",
        )

    def resume_lesson(self, request: ResumeLessonRequest) -> Iterable[ApplicationEvent]:
        if not request.target_file.strip() or not request.target_section.strip():
            raise ValidationError("Resuming a lesson requires a target file and section.")
        action = (request.action or "answer").strip().lower()
        if action not in {"answer", "continue"}:
            raise ValidationError(f"Unsupported resume action: {request.action}")

        resume_kwargs: dict[str, Any] = {}
        if request.selected_box is not None:
            resume_kwargs["selected_box"] = request.selected_box
        if request.board_answer:
            resume_kwargs["board_answer"] = request.board_answer
        if request.cancel_event is not None:
            resume_kwargs["cancel_event"] = request.cancel_event
        if getattr(request, "playhead_commit", None):
            resume_kwargs["playhead_commit"] = dict(request.playhead_commit)
        if getattr(request, "workspace_telemetry", None):
            resume_kwargs["workspace_telemetry"] = dict(request.workspace_telemetry)
        lang = self.resolve_language(request.user_id, getattr(request, "language", ""))
        if lang != "vi":
            resume_kwargs["language"] = lang

        def _invoke_resume():
            sentinel = object()
            try:
                it = iter(
                    self.runtime_engine.resume_lesson(
                        user_id=request.user_id,
                        target_file=request.target_file,
                        target_section=request.target_section,
                        student_reply=request.student_reply,
                        action=action,
                        **resume_kwargs,
                    )
                )
                first = next(it, sentinel)
            except TypeError:
                fallback_kw = {
                    k: v
                    for k, v in resume_kwargs.items()
                    if k not in {"workspace_telemetry", "playhead_commit"}
                }
                it = iter(
                    self.runtime_engine.resume_lesson(
                        user_id=request.user_id,
                        target_file=request.target_file,
                        target_section=request.target_section,
                        student_reply=request.student_reply,
                        action=action,
                        **fallback_kw,
                    )
                )
                first = next(it, sentinel)
            if first is not sentinel:
                yield first
            yield from it

        return self._iter_runtime_events(
            _invoke_resume,
            "The paused lesson could not be resumed.",
        )

    def pop_lesson_frame(
        self,
        user_id: str,
        file_name: str,
        section_name: str,
        *,
        resume_after_pop: bool = False,
        language: str = "",
        cancel_event: Any = None,
    ) -> Iterable[ApplicationEvent]:
        self._require_file_name(file_name)
        if not section_name.strip():
            raise ValidationError("Section name is required.")

        lang = self.resolve_language(user_id, language)
        pop_kwargs: dict[str, Any] = {
            "user_id": user_id,
            "target_file": file_name,
            "target_section": section_name,
            "resume_after_pop": resume_after_pop,
            "cancel_event": cancel_event,
        }
        if lang != "vi":
            pop_kwargs["language"] = lang

        return self._iter_runtime_events(
            lambda: self.runtime_engine.pop_side_frame(**pop_kwargs),
            "Could not return from the clarification branch.",
        )

    def trigger_checkpoint_struggle(
        self,
        user_id: str,
        file_name: str,
        section_name: str,
        language: str = "",
    ) -> Iterable[ApplicationEvent]:
        self._require_file_name(file_name)
        if not section_name.strip():
            raise ValidationError("Section name is required.")
        rt = getattr(self.runtime_engine, "multi_agent_runtime", None)
        if rt is None or not hasattr(rt, "trigger_checkpoint_struggle"):
            return []
        lang = self.resolve_language(user_id, language)
        kw: dict[str, Any] = {"user_id": user_id, "target_file": file_name, "target_section": section_name}
        if lang != "vi":
            kw["language"] = lang
        return self._iter_runtime_events(
            lambda: rt.trigger_checkpoint_struggle(**kw),
            "Could not trigger checkpoint scaffolding.",
        )

    def observe_scratchpad(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        sheet_id: str,
        items: list[dict[str, Any]] | None = None,
        annotated_image_b64: str = "",
        board_context: dict[str, Any] | None = None,
        language: str = "",
    ) -> dict[str, Any]:
        if not hasattr(self.runtime_engine, "observe_student_scratchpad"):
            return {"board_actions": [], "has_error": False, "summary_hint": ""}
        lang = self.resolve_language(user_id, language)
        kw: dict[str, Any] = {
            "user_id": user_id,
            "target_file": target_file,
            "target_section": target_section,
            "sheet_id": sheet_id,
            "items": items,
            "annotated_image_b64": annotated_image_b64,
            "board_context": board_context,
        }
        if lang != "vi":
            kw["language"] = lang
        return self.runtime_engine.observe_student_scratchpad(**kw)

    def evaluate_simulation_settled(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        widget_id: str,
        values: dict[str, Any],
        sim_meta: dict[str, Any] | None = None,
        sim_card_id: str = "",
        board_context: dict[str, Any] | None = None,
        language: str = "",
    ) -> dict[str, Any] | None:
        if not hasattr(self.runtime_engine, "evaluate_simulation_critical_point"):
            return None
        lang = self.resolve_language(user_id, language)
        kw: dict[str, Any] = {
            "user_id": user_id,
            "target_file": target_file,
            "target_section": target_section,
            "widget_id": widget_id,
            "values": values,
            "sim_meta": sim_meta,
            "sim_card_id": sim_card_id,
            "board_context": board_context,
        }
        if lang != "vi":
            kw["language"] = lang
        return self.runtime_engine.evaluate_simulation_critical_point(**kw)

    def trigger_sleep_consolidation(
        self,
        user_id: str,
        file_name: str,
        section_name: str = "",
        reason: str = "idle",
    ) -> None:
        consolidator = getattr(self, "sleep_consolidator", None)
        if consolidator is None:
            rt = getattr(self.runtime_engine, "multi_agent_runtime", None)
            consolidator = getattr(rt, "sleep_consolidator", None)
        if consolidator is not None and file_name:
            consolidator.schedule(
                user_id=user_id,
                target_file=file_name,
                current_section=section_name,
                reason=reason,
            )

    def get_active_session(self, user_id: str, file_name: str, section_name: str) -> dict[str, Any] | None:
        self._require_file_name(file_name)
        if not section_name.strip():
            raise ValidationError("Section name is required.")

        raw: Any = None
        if hasattr(self.runtime_engine, "get_active_session"):
            raw = self.runtime_engine.get_active_session(user_id, file_name, section_name)
        if not isinstance(raw, dict) and hasattr(self.graph_store, "get_lesson_session"):
            raw = self.graph_store.get_lesson_session(user_id, file_name, section_name)
        if not isinstance(raw, dict):
            return None

        excluded = {"supervisor", "planner", "critic", "composer", "memory", "graph"}
        restored_messages: list[dict[str, str]] = []
        restored_board_state: Any = raw.get("board_state")
        if restored_board_state is None and raw.get("board_state_json"):
            try:
                restored_board_state = json.loads(str(raw["board_state_json"]))
            except Exception:
                restored_board_state = None

        restored_call_stack: list[dict[str, Any]] = (
            list(raw.get("call_stack")) if isinstance(raw.get("call_stack"), list) else []
        )
        if not restored_call_stack and raw.get("call_stack_json"):
            try:
                parsed_cs = json.loads(str(raw["call_stack_json"]))
                if isinstance(parsed_cs, list):
                    restored_call_stack = [f for f in parsed_cs if isinstance(f, dict)]
            except Exception:
                restored_call_stack = []

        restored_active_frame: dict[str, Any] | None = (
            raw.get("active_frame") if isinstance(raw.get("active_frame"), dict) else None
        )
        if restored_active_frame is None and raw.get("active_frame_json"):
            try:
                parsed_af = json.loads(str(raw["active_frame_json"]))
                if isinstance(parsed_af, dict):
                    restored_active_frame = parsed_af
            except Exception:
                restored_active_frame = None

        bb_raw = raw.get("blackboard_json")
        if isinstance(bb_raw, str) and bb_raw.strip():
            try:
                bb_data = json.loads(bb_raw)
                if not isinstance(restored_board_state, dict):
                    art_board = (bb_data.get("artifacts") or {}).get("board_state")
                    if isinstance(art_board, dict):
                        restored_board_state = art_board
                if not restored_call_stack and isinstance(bb_data.get("call_stack"), list):
                    restored_call_stack = [
                        {k: v for k, v in f.items() if k != "messages"}
                        for f in bb_data["call_stack"]
                        if isinstance(f, dict) and f.get("status", "active") == "active"
                    ]
                for msg in bb_data.get("agent_messages", []) or []:
                    if not isinstance(msg, dict):
                        continue
                    agent = str(msg.get("agent_name", "")).strip()
                    content = str(msg.get("content", "")).strip()
                    meta = msg.get("metadata") or {}
                    if (
                        agent
                        and agent not in excluded
                        and content
                        and meta.get("success") is not False
                        and not meta.get("error")
                    ):
                        restored_messages.append({
                            "agent_name": agent,
                            "role": str(msg.get("role", "")),
                            "content": content,
                        })
            except Exception:
                restored_messages = []

        if restored_active_frame is None and restored_call_stack:
            restored_active_frame = restored_call_stack[-1]

        target_box = raw.get("target_box")
        if target_box is None and raw.get("target_box_json"):
            try:
                parsed_tb = json.loads(str(raw["target_box_json"]))
                target_box = parsed_tb if isinstance(parsed_tb, list) else None
            except Exception:
                target_box = None

        pending_blank = raw.get("pending_blank")
        if pending_blank is None and raw.get("pending_blank_json"):
            try:
                parsed_pb = json.loads(str(raw["pending_blank_json"]))
                pending_blank = parsed_pb if isinstance(parsed_pb, dict) else None
            except Exception:
                pending_blank = None

        depth_mode = str(raw.get("depth_mode") or "").strip().lower()
        if not depth_mode and raw.get("step_data_json"):
            try:
                sd_obj = json.loads(str(raw["step_data_json"]))
                if isinstance(sd_obj, dict):
                    depth_mode = str(sd_obj.get("depth_mode") or "").strip().lower()
            except Exception:
                depth_mode = ""

        return {
            "session_id": str(raw.get("session_id", "")),
            "file": str(raw.get("file", file_name)),
            "section": str(raw.get("section", section_name)),
            "status": str(raw.get("status", "WAITING_SOCRATIC")),
            "depth_mode": "express" if depth_mode == "express" else "deep",
            "current_step_idx": int(raw.get("current_step_idx", 1) or 1),
            "total_steps": int(raw.get("total_steps", 1) or 1),
            "paused_agent": str(raw.get("paused_agent", "")),
            "next_agent": str(raw.get("next_agent", "")),
            "paused_concept": str(raw.get("paused_concept", "")),
            "pending_question": str(raw.get("pending_question", "")),
            "target_figure_id": str(raw.get("target_figure_id", "")),
            "target_hotspot_label": str(raw.get("target_hotspot_label", "")),
            "target_box": target_box,
            "board_state": restored_board_state if isinstance(restored_board_state, dict) else None,
            "pending_blank": pending_blank if isinstance(pending_blank, dict) else None,
            "call_stack": restored_call_stack,
            "active_frame": restored_active_frame,
            "restored_messages": restored_messages,
        }

    def list_course_stack_state(self, user_id: str, file_name: str) -> dict[str, list[dict[str, Any]]]:
        """Return completed section handovers and parked/active section sessions for the Course Call-Stack."""
        self._require_file_name(file_name)
        clean_uid = user_id.strip() or "guest_01"
        handovers: list[dict[str, Any]] = []
        if hasattr(self.graph_store, "list_section_handovers"):
            try:
                raw_h = self.graph_store.list_section_handovers(clean_uid, file_name)
                if isinstance(raw_h, list):
                    handovers = [dict(h) for h in raw_h if isinstance(h, dict)]
            except Exception:
                handovers = []

        parked_sessions: list[dict[str, Any]] = []
        if hasattr(self.graph_store, "list_lesson_sessions"):
            try:
                raw_s = self.graph_store.list_lesson_sessions(clean_uid, file_name)
                if isinstance(raw_s, list):
                    for s in raw_s:
                        if not isinstance(s, dict) or not s.get("section"):
                            continue
                        s_depth = str(s.get("depth_mode") or "").strip().lower()
                        if not s_depth and s.get("step_data_json"):
                            try:
                                parsed_sd = json.loads(str(s["step_data_json"]))
                                if isinstance(parsed_sd, dict):
                                    s_depth = str(parsed_sd.get("depth_mode") or "").strip().lower()
                            except Exception:
                                s_depth = ""
                        parked_sessions.append({
                            "section": str(s.get("section") or ""),
                            "status": str(s.get("status") or "WAITING_SOCRATIC"),
                            "current_step_idx": int(s.get("current_step_idx", 1) or 1),
                            "total_steps": int(s.get("total_steps", 2) or 2),
                            "paused_concept": str(s.get("paused_concept") or ""),
                            "pending_question": str(s.get("pending_question") or ""),
                            "depth_mode": "express" if s_depth == "express" else "deep",
                        })
            except Exception:
                parked_sessions = []

        return {"handovers": handovers, "parked_sessions": parked_sessions}

    def clear_active_session(self, user_id: str, file_name: str, section_name: str) -> None:
        self._require_file_name(file_name)
        if not section_name.strip():
            raise ValidationError("Section name is required.")
        if hasattr(self.runtime_engine, "clear_active_session"):
            self.runtime_engine.clear_active_session(user_id, file_name, section_name)
        if hasattr(self.graph_store, "clear_lesson_session"):
            self.graph_store.clear_lesson_session(user_id, file_name, section_name)

    def generate_quiz(self, request: QuizRequest) -> QuizView:
        if not request.target_file.strip() or not request.target_section.strip():
            raise ValidationError("Quiz generation requires a target file and section.")
        lang = self.resolve_language(request.user_id, getattr(request, "language", ""))
        try:
            if lang != "vi":
                try:
                    questions, error = self.runtime_engine.get_lesson_quiz(
                        request.target_file,
                        request.target_section,
                        user_id=request.user_id,
                        language=lang,
                    )
                    return QuizView(questions=list(questions or []), error=error)
                except TypeError:
                    pass
            try:
                questions, error = self.runtime_engine.get_lesson_quiz(
                    request.target_file,
                    request.target_section,
                    user_id=request.user_id,
                )
            except TypeError:
                questions, error = self.runtime_engine.get_lesson_quiz(
                    request.target_file,
                    request.target_section,
                )
        except Exception as exc:
            raise OperationFailedError("The quiz could not be generated.") from exc
        return QuizView(questions=list(questions or []), error=error)

    def grade_quiz(self, request: GradeQuizRequest) -> GradingView:
        if not request.quiz:
            raise ValidationError("A quiz is required for grading.")
        lang = self.resolve_language(request.user_id, getattr(request, "language", ""))
        try:
            if lang != "vi":
                try:
                    raw = self.runtime_engine.grade_lesson_quiz(
                        request.quiz,
                        request.answers,
                        user_id=request.user_id,
                        language=lang,
                    )
                except TypeError:
                    raw = self.runtime_engine.grade_lesson_quiz(request.quiz, request.answers, user_id=request.user_id)
            else:
                raw = self.runtime_engine.grade_lesson_quiz(request.quiz, request.answers, user_id=request.user_id)
        except Exception as exc:
            raise OperationFailedError("The quiz could not be graded.") from exc
        result = raw.get("grading_result", raw) if isinstance(raw, dict) else {}
        remediation = raw.get("remediation_plan", {}) if isinstance(raw, dict) else {}

        details = list(result.get("details", []) or [])
        concept_failures: dict[str, tuple[str, str]] = {}
        concept_passes: set[str] = set()
        for idx, q in enumerate(request.quiz):
            concept = str(q.get("concept_id") or q.get("concept") or "").strip()
            if not concept:
                continue
            submitted = request.answers.get(str(idx), request.answers.get(idx))
            is_correct: bool | None = None
            if idx < len(details) and isinstance(details[idx], dict) and "is_correct" in details[idx]:
                is_correct = bool(details[idx]["is_correct"])
            elif submitted is not None and "answer_idx" in q:
                is_correct = int(submitted) == int(q["answer_idx"])
            if is_correct is False and submitted is not None:
                opts = list(q.get("options") or [])
                try:
                    sub_idx = int(submitted)
                    chosen_opt = str(opts[sub_idx]).strip() if 0 <= sub_idx < len(opts) else str(submitted)
                except (TypeError, ValueError):
                    chosen_opt = str(submitted).strip()
                if chosen_opt:
                    concept_failures.setdefault(
                        concept,
                        (
                            tr(
                                lang,
                                f"Chọn nhầm phương án '{chosen_opt[:80]}' cho câu hỏi về {concept}",
                                f"Selected distractor '{chosen_opt[:80]}' on question about {concept}",
                            ),
                            chosen_opt,
                        ),
                    )
            elif is_correct is True:
                concept_passes.add(concept)

        for concept, (detail, ev_quote) in concept_failures.items():
            if not persist_verified_misconception(
                self.graph_store,
                concept,
                detail,
                user_id=request.user_id,
                evidence_quote=ev_quote,
                source="quiz",
            ) and hasattr(self.graph_store, "record_fsrs_review"):
                try:
                    self.graph_store.record_fsrs_review(request.user_id, concept, rating=1)
                except Exception:
                    pass

        if hasattr(self.graph_store, "record_fsrs_review"):
            for concept in sorted(concept_passes - set(concept_failures.keys())):
                try:
                    self.graph_store.record_fsrs_review(request.user_id, concept, rating=3)
                except Exception:
                    pass

        return GradingView(
            score=float(result.get("score", 0.0) or 0.0),
            correct=int(result.get("correct_count", 0) or 0),
            total=int(result.get("total_count", len(request.quiz)) or 0),
            details=details,
            weak_concepts=list(result.get("weak_concepts", []) or []),
            remediation_instruction=str(remediation.get("instruction", "")),
            feedback=str(result.get("feedback", "")),
        )

    def generate_briefing(self, file_name: str, language: str = "vi") -> SourceBriefingView:
        self._require_file_name(file_name)
        lang = normalize_lang(language)
        try:
            if lang != "vi":
                try:
                    raw, error = self.runtime_engine.get_source_briefing(file_name, language=lang)
                except TypeError:
                    raw, error = self.runtime_engine.get_source_briefing(file_name)
            else:
                raw, error = self.runtime_engine.get_source_briefing(file_name)
        except Exception as exc:
            raise OperationFailedError("The source briefing could not be generated.") from exc
        raw = raw or {}
        return SourceBriefingView(
            synopsis=str(raw.get("synopsis", "")),
            key_themes=list(raw.get("key_themes", []) or []),
            podcast_script=str(raw.get("podcast_script", "")),
            error=error,
        )

    def _resolve_course_scope(self, course_id: str = "", file_name: str = "") -> tuple[str, list[str]]:
        clean_cid = str(course_id or "").strip() or self._virtual_course_id(file_name)
        if clean_cid and hasattr(self.graph_store, "get_course_doc_ids"):
            return clean_cid, list(self.graph_store.get_course_doc_ids(clean_cid) or [])
        clean_file = str(file_name or "").strip()
        if clean_file and hasattr(self.graph_store, "find_course_by_doc"):
            parent = self.graph_store.find_course_by_doc(clean_file)
            if isinstance(parent, dict) and parent.get("course_id"):
                pid = str(parent["course_id"])
                return pid, list(self.graph_store.get_course_doc_ids(pid) or [])
        return "", []

    def ensure_legacy_courses_synced(self) -> None:
        if not hasattr(self.graph_store, "find_course_by_doc"):
            return
        try:
            live_sources = list(self.vector_store.list_sources() or [])
        except Exception:
            live_sources = []
        for doc_id in live_sources:
            clean = str(doc_id or "").strip()
            if not clean or clean.startswith("course::"):
                continue
            if self.graph_store.find_course_by_doc(clean) is None:
                self._finalize_course_attachment(
                    IngestDocumentRequest(file_name=clean, content="", user_id="local_user")
                )

    def _aggregate_course_stack_state(
        self,
        user_id: str,
        doc_ids: list[str],
        course_id: str = "",
    ) -> dict[str, list[dict[str, Any]]]:
        handovers: list[dict[str, Any]] = []
        parked_sessions: list[dict[str, Any]] = []
        target_files: list[str] = []
        if str(course_id or "").strip():
            target_files.append(f"course::{str(course_id).strip()}")
        for did in doc_ids:
            if did not in target_files:
                target_files.append(did)
        for did in target_files:
            try:
                stack = self.list_course_stack_state(user_id, did)
            except Exception:
                continue
            for h in stack.get("handovers") or []:
                item = dict(h)
                item.setdefault("file_name", did)
                handovers.append(item)
            for s in stack.get("parked_sessions") or []:
                item = dict(s)
                item.setdefault("file_name", did)
                parked_sessions.append(item)
        return {"handovers": handovers, "parked_sessions": parked_sessions}

    def _resolve_course_mode_dict(
        self,
        course_id: str,
        course: dict[str, Any] | None = None,
        *,
        language: str = "vi",
    ) -> dict[str, Any]:
        raw_ms = (
            self.graph_store.get_course_mode_state(course_id)
            if hasattr(self.graph_store, "get_course_mode_state")
            else None
        )
        if not isinstance(raw_ms, dict) and isinstance(course, dict) and isinstance(course.get("mode_state"), dict):
            raw_ms = dict(course["mode_state"])
        base = CourseModeState.model_validate(
            {**(raw_ms or {}), "course_id": course_id}
        ).model_dump()

        reason_code = str(base.get("recommend_no_project_reason_code") or "").strip()
        raw_reason = str(base.get("recommend_no_project_reason") or "").strip()
        if not reason_code and raw_reason:
            reason_code = infer_no_project_reason_code(raw_reason)
        base["recommend_no_project_reason_code"] = reason_code
        if reason_code or raw_reason:
            base["recommend_no_project_reason"] = localize_no_project_reason(
                reason_code,
                language,
                fallback_reason=raw_reason,
            )

        if base.get("discipline_profile") is None and hasattr(self, "discipline_profiler") and self.discipline_profiler is not None:
            auto_prof = None
            raw_auto = (
                self.graph_store.get_course_auto_discipline_profile(course_id)
                if hasattr(self.graph_store, "get_course_auto_discipline_profile")
                else None
            )
            if isinstance(raw_auto, dict):
                try:
                    auto_prof = DisciplineProfile.model_validate(raw_auto)
                except Exception:
                    auto_prof = None
            if auto_prof is None:
                c_meta = course if isinstance(course, dict) else None
                if c_meta is None and hasattr(self.graph_store, "get_course"):
                    try:
                        c_meta = self.graph_store.get_course(course_id)
                    except Exception:
                        c_meta = None
                c_meta = c_meta if isinstance(c_meta, dict) else {}
                try:
                    syl = (
                        self.graph_store.get_course_syllabus(course_id)
                        if hasattr(self.graph_store, "get_course_syllabus")
                        else None
                    )
                except Exception:
                    syl = None
                toc = (syl or {}).get("table_of_contents") if isinstance(syl, dict) else None
                title = str(c_meta.get("title") or "").strip()
                desc = str(c_meta.get("description") or title or "").strip()
                auto_prof = self.discipline_profiler.profile_document(
                    desc,
                    toc,
                    title=title,
                    use_llm=False,
                )
            override_cat = base.get("discipline_override")
            if isinstance(override_cat, str) and override_cat.strip() in DISCIPLINE_CATEGORIES:
                eff_prof = self.discipline_profiler.apply_discipline_override(
                    auto_prof,
                    override_cat.strip(),  # type: ignore[arg-type]
                    auto_profile=auto_prof,
                )
            else:
                eff_prof = auto_prof
            base["discipline_profile"] = eff_prof.model_dump()

        # Reconcile live background extraction status if docs are actively enriching or persisted incomplete
        try:
            agg = self.get_ingestion_status(f"course::{course_id}")
            agg_status = str(agg.get("status") or "").strip().lower() if isinstance(agg, dict) else ""
            agg_total = int(agg.get("total", 0) or 0) if isinstance(agg, dict) else 0
            agg_pct = float(agg.get("percent", 0.0) or 0.0) if isinstance(agg, dict) else 0.0
            if agg_status in {"processing", "active", "pending", "queued"}:
                base["bg_extraction_status"] = (
                    "processing" if agg_status in {"processing", "active"} else "pending"
                )
                base["bg_extraction_progress"] = agg_pct
                base["deep_ready"] = False
            elif agg_status in {"error", "cancelled"}:
                base["bg_extraction_status"] = "idle"
                base["bg_extraction_progress"] = agg_pct
                base["deep_ready"] = False
            elif agg_status == "completed":
                base["bg_extraction_status"] = "completed"
                base["bg_extraction_progress"] = 100.0
                base["deep_ready"] = True
            elif agg_status == "idle":
                has_docs = bool(
                    (course.get("documents") if isinstance(course, dict) else None)
                    or (
                        self.graph_store.get_course_doc_ids(course_id)
                        if hasattr(self.graph_store, "get_course_doc_ids")
                        else []
                    )
                )
                if agg_total > 0 or (has_docs and not base.get("deep_ready", False)):
                    base["bg_extraction_status"] = "idle"
                    base["bg_extraction_progress"] = (
                        max(0.0, min(99.9, agg_pct)) if agg_total > 0 else 0.0
                    )
                    base["deep_ready"] = False
        except Exception:
            pass
        return base

    def get_course_mode_state(
        self,
        course_id: str,
        user_id: str = "guest_01",
        *,
        language: str = "",
    ) -> dict[str, Any]:
        course = self._require_course_exists(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        return self._resolve_course_mode_dict(
            str(course.get("course_id") or course_id),
            course,
            language=lang,
        )

    def get_course_mode_overview(
        self,
        course_id: str,
        user_id: str = "guest_01",
        *,
        language: str = "",
    ) -> dict[str, Any]:
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        mode_state = self.get_course_mode_state(course_id, user_id=clean_uid, language=lang)
        project_state = self.get_course_project_state(course_id, user_id=clean_uid, language=lang)
        return {"mode_state": mode_state, "project_state": project_state}

    def switch_course_depth_mode(
        self,
        *,
        course_id: str,
        user_id: str = "guest_01",
        to_mode: str,
        document_name: str = "",
        section_name: str = "",
        language: str = "",
    ) -> dict[str, Any]:
        course = self._require_course_exists(course_id)
        clean_cid = str(course.get("course_id") or course_id).strip()
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        clean_to = str(to_mode or "").strip().lower()
        if clean_to not in {"deep", "express"}:
            raise ValidationError(f"Unsupported depth mode: {to_mode}")
        with self._get_course_mode_lock():
            cur_mode = self._resolve_course_mode_dict(clean_cid, course, language=lang)
            from_mode = "express" if str(cur_mode.get("depth_mode") or "").lower() == "express" else "deep"
            req = LosslessModeSwitchRequest(
                user_id=clean_uid,
                course_id=clean_cid,
                document_name=document_name or f"course::{clean_cid}",
                section_name=section_name,
                from_mode=from_mode,  # type: ignore[arg-type]
                to_mode=clean_to,  # type: ignore[arg-type]
            )
            res = self.mode_switch_service.switch_course_depth_mode(req)
            updated_mode = self.get_course_mode_state(clean_cid, user_id=clean_uid, language=lang)
        return {
            "switch_result": res.model_dump(),
            "mode_state": updated_mode,
        }

    def set_course_discipline(
        self,
        *,
        course_id: str,
        category: str | None,
        user_id: str = "guest_01",
        language: str = "",
    ) -> dict[str, Any]:
        course = self._require_course_exists(course_id)
        clean_cid = str(course.get("course_id") or course_id).strip()
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        clean_cat: str | None = str(category).strip().lower() if category is not None and str(category).strip() else None
        if clean_cat is not None and clean_cat not in DISCIPLINE_CATEGORIES:
            raise ValidationError(f"Unsupported discipline category: {category}")

        with self._get_course_mode_lock():
            cur_mode = self._resolve_course_mode_dict(clean_cid, course, language=lang)
            existing_prof = None
            if isinstance(cur_mode.get("discipline_profile"), dict):
                try:
                    existing_prof = DisciplineProfile.model_validate(cur_mode["discipline_profile"])
                except Exception:
                    existing_prof = None

            auto_prof = None
            if clean_cat is None:
                raw_auto = (
                    self.graph_store.get_course_auto_discipline_profile(clean_cid)
                    if hasattr(self.graph_store, "get_course_auto_discipline_profile")
                    else None
                )
                if isinstance(raw_auto, dict):
                    try:
                        auto_prof = DisciplineProfile.model_validate(raw_auto)
                    except Exception:
                        auto_prof = None
                if auto_prof is None:
                    # Fallback: re-derive baseline auto-detected profile from course syllabus/title/description
                    syl = self.graph_store.get_course_syllabus(clean_cid) if hasattr(self.graph_store, "get_course_syllabus") else None
                    toc = (syl or {}).get("table_of_contents") if isinstance(syl, dict) else None
                    auto_prof = self.discipline_profiler.profile_document(
                        str(course.get("description") or course.get("title") or ""),
                        toc,
                        title=str(course.get("title") or ""),
                    )

            updated_prof = self.discipline_profiler.apply_discipline_override(
                existing_prof,
                clean_cat,  # type: ignore[arg-type]
                auto_profile=auto_prof,
            )
            new_mode_payload = CourseModeState.model_validate(
                {
                    **cur_mode,
                    "course_id": clean_cid,
                    "discipline_override": clean_cat,
                    "discipline_profile": updated_prof.model_dump(),
                    "updated_at_ms": int(time.time() * 1000),
                }
            ).model_dump()
            if hasattr(self.graph_store, "save_course_mode_state"):
                saved = self.graph_store.save_course_mode_state(clean_cid, new_mode_payload)
                if isinstance(saved, dict):
                    new_mode_payload = saved

        # Propagate Tier-1 discipline update to ProjectStudioService
        with self._get_project_sync_lock():
            ps = self.project_studio_service.get_project_state(clean_uid, clean_cid, language=lang)
            if ps.suggestions:
                ps = self.project_studio_service.generate_suggestions(clean_uid, clean_cid, refresh=True, language=lang)
            if ps.workspace is not None:
                ps = self.project_studio_service.sync_milestones_with_syllabus(clean_uid, clean_cid, language=lang)

        return {
            "mode_state": new_mode_payload,
            "project_state": ps.model_dump(),
        }

    def get_course_project_state(
        self,
        course_id: str,
        user_id: str = "guest_01",
        *,
        language: str = "",
    ) -> dict[str, Any]:
        self._require_course_exists(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        with self._get_project_sync_lock():
            ps = self.project_studio_service.get_project_state(
                clean_uid,
                course_id.strip(),
                language=lang,
            )
        return ps.model_dump()

    def generate_project_suggestions(
        self,
        course_id: str,
        user_id: str = "guest_01",
        *,
        refresh: bool = False,
        language: str = "",
    ) -> dict[str, Any]:
        self._require_course_exists(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        with self._get_project_sync_lock():
            ps = self.project_studio_service.generate_suggestions(
                clean_uid,
                course_id.strip(),
                refresh=refresh,
                language=lang,
            )
        ps_dict = ps.model_dump()
        return {
            "suggestions": ps_dict["suggestions"],
            "recommend_no_project": ps_dict["recommend_no_project"],
            "recommend_no_project_reason": ps_dict["recommend_no_project_reason"],
            "recommend_no_project_reason_code": ps_dict.get("recommend_no_project_reason_code", ""),
            "project_state": ps_dict,
        }

    def select_course_project(
        self,
        course_id: str,
        user_id: str = "guest_01",
        *,
        selection_mode: str,
        suggestion_id: str = "",
        custom_title: str = "",
        custom_summary: str = "",
        language: str = "",
    ) -> dict[str, Any]:
        self._require_course_exists(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        with self._get_project_sync_lock():
            ps = self.project_studio_service.select_project(
                clean_uid,
                course_id.strip(),
                selection_mode=selection_mode,  # type: ignore[arg-type]
                suggestion_id=suggestion_id or "",
                custom_title=custom_title or "",
                custom_summary=custom_summary or "",
                language=lang,
            )
        return ps.model_dump()

    def toggle_course_project(
        self,
        course_id: str,
        user_id: str = "guest_01",
        *,
        enabled: bool,
        language: str = "",
    ) -> dict[str, Any]:
        self._require_course_exists(course_id)
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        with self._get_project_sync_lock():
            ps = self.project_studio_service.toggle_project(
                clean_uid,
                course_id.strip(),
                enabled=bool(enabled),
                language=lang,
            )
        return ps.model_dump()

    # ------------------------------------------------------------------
    # Stage 3 Project Studio Facade Methods
    # ------------------------------------------------------------------

    def get_project_studio_workspace(
        self,
        user_id: str,
        course_id: str,
        *,
        language: str = "",
    ) -> dict[str, Any]:
        course = self._require_course_exists(course_id)
        clean_cid = str(course.get("course_id") or course_id).strip()
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        with self._get_project_sync_lock():
            ps = self.project_studio_service.get_project_state(clean_uid, clean_cid, language=lang)
        return {
            "course_id": clean_cid,
            "enabled": ps.enabled,
            "frozen": ps.frozen,
            "selection_mode": ps.selection_mode,
            "workspace": ps.workspace.model_dump() if ps.workspace is not None else None,
            "project_state": ps.model_dump(),
        }

    def sync_project_studio_workspace(
        self,
        user_id: str,
        course_id: str,
        *,
        chapters: list[str] | None = None,
        language: str = "",
    ) -> dict[str, Any]:
        course = self._require_course_exists(course_id)
        clean_cid = str(course.get("course_id") or course_id).strip()
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        with self._get_project_sync_lock():
            if chapters is not None:
                ws = self.project_studio_service.create_or_sync_workspace(
                    clean_uid,
                    clean_cid,
                    list(chapters),
                    language=lang,
                )
                ps = self.project_studio_service.get_project_state(clean_uid, clean_cid, language=lang)
            else:
                ps = self.project_studio_service.sync_milestones_with_syllabus(
                    clean_uid,
                    clean_cid,
                    language=lang,
                )
                ws = ps.workspace
        return {
            "course_id": clean_cid,
            "workspace": ws.model_dump() if ws is not None else None,
            "project_state": ps.model_dump(),
        }

    def save_project_deliverable_draft(
        self,
        user_id: str,
        course_id: str,
        milestone_id: str,
        deliverable_id: str,
        *,
        draft_content: str,
        citations: list[dict[str, Any]] | None = None,
        project_id: str = "",
        language: str = "",
    ) -> dict[str, Any]:
        course = self._require_course_exists(course_id)
        clean_cid = str(course.get("course_id") or course_id).strip()
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        with self._get_project_sync_lock():
            ws = self.project_studio_service.save_draft(
                clean_uid,
                clean_cid,
                milestone_id,
                deliverable_id,
                draft_content=draft_content,
                citations=citations,
                project_id=project_id,
                language=lang,
            )
            ps = self.project_studio_service.get_project_state(clean_uid, clean_cid, language=lang)
        return {
            "workspace": ws.model_dump(),
            "project_state": ps.model_dump(),
        }

    def submit_project_deliverable(
        self,
        user_id: str,
        course_id: str,
        project_id: str,
        milestone_id: str,
        deliverable: dict[str, Any] | ProjectDeliverable,
        *,
        language: str = "",
    ) -> dict[str, Any]:
        course = self._require_course_exists(course_id)
        clean_cid = str(course.get("course_id") or course_id).strip()
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        if isinstance(deliverable, ProjectDeliverable):
            deliv_obj = deliverable.model_copy(update={"is_verified": False, "feedback": ""})
        elif isinstance(deliverable, dict):
            payload = dict(deliverable)
            payload["is_verified"] = False
            payload["feedback"] = ""
            if isinstance(payload.get("citations"), list):
                norm_cits: list[Any] = []
                for idx, c in enumerate(payload["citations"]):
                    if isinstance(c, dict):
                        c_copy = dict(c)
                        c_copy["citation_id"] = str(c_copy.get("citation_id") or "").strip() or f"cit_{idx}_{uuid.uuid4().hex[:6]}"
                        norm_cits.append(c_copy)
                    else:
                        norm_cits.append(c)
                payload["citations"] = norm_cits
            deliv_obj = ProjectDeliverable.model_validate(payload)
        else:
            raise ValidationError("Invalid deliverable payload.")

        with self._get_project_sync_lock():
            ms = self.project_studio_service.submit_deliverable(
                clean_uid,
                project_id,
                milestone_id,
                deliv_obj,
                course_id=clean_cid,
                language=lang,
            )
            ps = self.project_studio_service.get_project_state(clean_uid, clean_cid, language=lang)
        return {
            "milestone": ms.model_dump(),
            "revision": ms.revisions[-1].model_dump() if ms.revisions else None,
            "workspace": ps.workspace.model_dump() if ps.workspace is not None else None,
            "project_state": ps.model_dump(),
        }

    def pin_project_building_block(
        self,
        user_id: str,
        course_id: str,
        block: dict[str, Any] | ProjectBuildingBlock,
        *,
        project_id: str = "",
        language: str = "",
    ) -> dict[str, Any]:
        course = self._require_course_exists(course_id)
        clean_cid = str(course.get("course_id") or course_id).strip()
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        with self._get_project_sync_lock():
            ws = self.project_studio_service.pin_building_block(
                clean_uid,
                clean_cid,
                block,
                project_id=project_id,
                language=lang,
            )
            ps = self.project_studio_service.get_project_state(clean_uid, clean_cid, language=lang)
        return {
            "workspace": ws.model_dump(),
            "project_state": ps.model_dump(),
        }

    def unpin_project_building_block(
        self,
        user_id: str,
        course_id: str,
        block_id: str,
        *,
        project_id: str = "",
        language: str = "",
    ) -> dict[str, Any]:
        course = self._require_course_exists(course_id)
        clean_cid = str(course.get("course_id") or course_id).strip()
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        with self._get_project_sync_lock():
            ws = self.project_studio_service.unpin_building_block(
                clean_uid,
                clean_cid,
                block_id,
                project_id=project_id,
                language=lang,
            )
            ps = self.project_studio_service.get_project_state(clean_uid, clean_cid, language=lang)
        return {
            "workspace": ws.model_dump(),
            "project_state": ps.model_dump(),
        }

    def export_project_portfolio_markdown(
        self,
        user_id: str,
        course_id: str,
        *,
        project_id: str = "",
        language: str = "",
    ) -> dict[str, Any]:
        course = self._require_course_exists(course_id)
        clean_cid = str(course.get("course_id") or course_id).strip()
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        with self._get_project_sync_lock():
            return self.project_studio_service.export_portfolio_markdown(
                clean_uid,
                clean_cid,
                project_id=project_id,
                language=lang,
            )

    def _build_course_view(
        self,
        course: dict[str, Any],
        user_id: str,
        live_sources: set[str],
        *,
        language: str = "",
    ) -> dict[str, Any]:
        lang = self.resolve_language(user_id, language)
        cid = str(course.get("course_id") or "")
        raw_docs = [d for d in (course.get("documents") or []) if isinstance(d, dict) and d.get("doc_id")]
        doc_ids = [str(d["doc_id"]) for d in raw_docs]

        enriched_docs: list[dict[str, Any]] = []
        for d in raw_docs:
            did = str(d["doc_id"])
            try:
                status_info = self.get_ingestion_status(did) if hasattr(self, "get_ingestion_status") else {}
            except Exception:
                status_info = {}
            enriched_docs.append({
                "doc_id": did,
                "display_name": str(d.get("display_name") or self._pretty_stem(did, lang)),
                "original_filename": str(d.get("original_filename") or did),
                "added_at": d.get("added_at"),
                "in_library": did in live_sources,
                "ingestion_status": str((status_info or {}).get("status") or ("completed" if did in live_sources else "idle")),
            })

        if doc_ids and hasattr(self.graph_store, "get_multi_file_learning_progress"):
            prog = self.graph_store.get_multi_file_learning_progress(user_id, doc_ids)
        elif doc_ids:
            prog = self.graph_store.get_file_learning_progress(user_id, doc_ids[0])
        else:
            prog = {"total": 0, "learned": 0, "percent": 0.0}

        due_count = len(self.get_due_reviews(user_id, course_id=cid, limit=200)) if doc_ids else 0
        stack = self._aggregate_course_stack_state(user_id, doc_ids, course_id=cid)
        active_parked = [
            s for s in stack["parked_sessions"]
            if str(s.get("status") or "").upper() != "COMPLETED"
        ]
        latest_parked = active_parked[0] if active_parked else (stack["parked_sessions"][0] if stack["parked_sessions"] else None)

        mode_state_dict: dict[str, Any] | None = None
        project_state_dict: dict[str, Any] | None = None
        try:
            mode_state_dict = self._resolve_course_mode_dict(cid, course, language=lang)
            if hasattr(self.graph_store, "get_course"):
                project_state_dict = self.project_studio_service.get_project_state(
                    user_id,
                    cid,
                    language=lang,
                ).model_dump()
        except Exception:
            mode_state_dict = None
            project_state_dict = None

        return {
            "course_id": cid,
            "title": str(course.get("title") or tr(lang, "Môn học mới", "New Course")),
            "description": str(course.get("description") or ""),
            "doc_count": len(enriched_docs),
            "documents": enriched_docs,
            "progress": {
                "total": int(prog.get("total", 0) or 0),
                "learned": int(prog.get("learned", 0) or 0),
                "percent": float(prog.get("percent", 0.0) or 0.0),
            },
            "due_count": due_count,
            "parked_sessions": stack["parked_sessions"],
            "active_parked": latest_parked,
            "mode_state": mode_state_dict,
            "project_state": project_state_dict,
            "created_at": course.get("created_at"),
            "updated_at": course.get("updated_at"),
        }

    def list_courses(self, user_id: str = "guest_01", *, language: str = "") -> list[dict[str, Any]]:
        clean_uid = user_id.strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        self.ensure_legacy_courses_synced()
        if not hasattr(self.graph_store, "list_courses"):
            return []
        try:
            live_sources = {str(s) for s in (self.vector_store.list_sources() or [])}
        except Exception:
            live_sources = set()
        return [
            self._build_course_view(c, clean_uid, live_sources, language=lang)
            for c in self.graph_store.list_courses()
        ]

    def get_course_details(
        self,
        course_id: str,
        user_id: str = "guest_01",
        *,
        language: str = "",
    ) -> dict[str, Any] | None:
        clean_cid = course_id.strip()
        if not clean_cid or not hasattr(self.graph_store, "get_course"):
            return None
        clean_uid = user_id.strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        self.ensure_legacy_courses_synced()
        course = self.graph_store.get_course(clean_cid)
        if course is None:
            return None
        try:
            live_sources = {str(s) for s in (self.vector_store.list_sources() or [])}
        except Exception:
            live_sources = set()
        return self._build_course_view(course, clean_uid, live_sources, language=lang)

    def create_course(self, title: str, description: str = "") -> dict[str, Any]:
        clean_title = title.strip()
        if not clean_title:
            raise ValidationError("Course title cannot be empty.")
        if not hasattr(self.graph_store, "create_course"):
            raise ValidationError("Course storage is not enabled.")
        return self.graph_store.create_course(title=clean_title, description=description.strip())

    def update_course(
        self,
        course_id: str,
        title: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any] | None:
        clean_cid = course_id.strip()
        if not clean_cid:
            raise ValidationError("Course ID is required.")
        if title is not None and not title.strip():
            raise ValidationError("Course title cannot be empty.")
        if not hasattr(self.graph_store, "update_course"):
            return None
        return self.graph_store.update_course(clean_cid, title=title, description=description)

    def delete_course(self, course_id: str) -> dict[str, Any]:
        clean_cid = course_id.strip()
        if not clean_cid:
            raise ValidationError("Course ID is required.")
        if not hasattr(self.graph_store, "get_course") or self.graph_store.get_course(clean_cid) is None:
            return {"deleted": False, "course_id": clean_cid, "deleted_docs": []}
        doc_ids = list(self.graph_store.delete_course(clean_cid) or [])
        for did in doc_ids:
            try:
                self.delete_document(did)
            except Exception:
                pass
        return {"deleted": True, "course_id": clean_cid, "deleted_docs": doc_ids}

    def get_course_syllabus_view(
        self,
        course_id: str,
        user_id: str = "guest_01",
        polish_with_llm: bool = False,
        *,
        language: str = "",
    ) -> dict[str, Any] | None:
        clean_cid = str(course_id or "").strip()
        if not clean_cid:
            raise ValidationError("Course ID is required.")
        clean_uid = user_id.strip() or "guest_01"
        lang = self.resolve_language(clean_uid, language)
        syllabus = self.refresh_course_syllabus(
            clean_cid,
            user_id=clean_uid,
            polish_with_llm=polish_with_llm,
        )
        if not isinstance(syllabus, dict):
            return None
        virtual_file = f"course::{clean_cid}"
        sections = self.get_section_details(user_id=clean_uid, file_name=virtual_file, section_name="")
        progress = self.get_progress(user_id=clean_uid, course_id=clean_cid)
        stack = self.list_course_stack_state(user_id=clean_uid, file_name=virtual_file)
        ingestion_status = self.get_ingestion_status(virtual_file)
        mode_state_dict: dict[str, Any] | None = None
        project_state_dict: dict[str, Any] | None = None
        try:
            course = self.graph_store.get_course(clean_cid) if hasattr(self.graph_store, "get_course") else None
            if isinstance(course, dict):
                mode_state_dict = self._resolve_course_mode_dict(clean_cid, course, language=lang)
                project_state_dict = self.project_studio_service.get_project_state(
                    clean_uid,
                    clean_cid,
                    language=lang,
                ).model_dump()
        except Exception:
            mode_state_dict = None
            project_state_dict = None
        return {
            "course_id": clean_cid,
            "virtual_file_name": virtual_file,
            "table_of_contents": dict(syllabus.get("table_of_contents") or {}),
            "units": list(syllabus.get("units") or []),
            "sections": sections,
            "progress": {
                "total": progress.total,
                "learned": progress.learned,
                "percent": progress.percent,
            },
            "handovers": stack.get("handovers", []),
            "parked_sessions": stack.get("parked_sessions", []),
            "ingestion_status": ingestion_status,
            "mode_state": mode_state_dict,
            "project_state": project_state_dict,
        }

    def list_documents(self) -> list[DocumentSummary]:
        return [DocumentSummary(file_name=name) for name in self.vector_store.list_sources()]

    def get_curriculum(self, file_name: str) -> CurriculumView:
        self._require_file_name(file_name)
        cid = self._virtual_course_id(file_name)
        if cid:
            syllabus = self.refresh_course_syllabus(cid, polish_with_llm=False) or {}
            return CurriculumView(
                file_name=file_name,
                table_of_contents=dict(syllabus.get("table_of_contents") or {}),
            )
        toc = self.graph_store.get_table_of_contents(file_name) or {}
        return CurriculumView(file_name=file_name, table_of_contents=toc)

    def get_progress(self, user_id: str, file_name: str = "", course_id: str = "") -> LearningProgress:
        clean_cid = course_id.strip() or self._virtual_course_id(file_name)
        if clean_cid:
            _, doc_ids = self._resolve_course_scope(clean_cid, file_name)
            if hasattr(self.graph_store, "get_multi_file_learning_progress"):
                return map_learning_progress(
                    self.graph_store.get_multi_file_learning_progress(user_id, doc_ids)
                )
            if doc_ids:
                return map_learning_progress(self.graph_store.get_file_learning_progress(user_id, doc_ids[0]))
            return map_learning_progress({"total": 0, "learned": 0, "percent": 0.0})
        self._require_file_name(file_name)
        return map_learning_progress(self.graph_store.get_file_learning_progress(user_id, file_name))

    def get_graph(
        self,
        user_id: str,
        file_name: str = "",
        chapter_name: str | None = None,
        course_id: str = "",
    ) -> KnowledgeGraphView:
        clean_cid = course_id.strip() or self._virtual_course_id(file_name)
        if chapter_name and file_name.strip() and not clean_cid:
            raw = self.graph_store.get_chapter_visual_graph(user_id, file_name, chapter_name)
            return map_knowledge_graph(raw)
        if clean_cid:
            _, doc_ids = self._resolve_course_scope(clean_cid, file_name)
            clean_file = file_name.strip()
            target_docs = [clean_file] if (clean_file and clean_file in doc_ids) else doc_ids
            clean_chap = str(chapter_name or "").strip()
            if hasattr(self.graph_store, "get_course_visual_graph"):
                try:
                    raw_course_graph = (
                        self.graph_store.get_course_visual_graph(user_id, target_docs, chapter_name=clean_chap)
                        if clean_chap
                        else self.graph_store.get_course_visual_graph(user_id, target_docs)
                    )
                except TypeError:
                    if clean_chap and target_docs and hasattr(self.graph_store, "get_chapter_visual_graph"):
                        merged_nodes: list[dict[str, Any]] = []
                        merged_edges: list[dict[str, Any]] = []
                        seen_n: set[str] = set()
                        seen_e: set[tuple[str, str, str]] = set()
                        for did in target_docs:
                            sub = self.graph_store.get_chapter_visual_graph(user_id, did, clean_chap) or {}
                            for n in sub.get("nodes") or []:
                                nid = str(n.get("id") or "")
                                if nid and nid not in seen_n:
                                    seen_n.add(nid)
                                    merged_nodes.append(n)
                            for e in sub.get("edges") or []:
                                ek = (str(e.get("source") or ""), str(e.get("target") or ""), str(e.get("label") or ""))
                                if ek not in seen_e:
                                    seen_e.add(ek)
                                    merged_edges.append(e)
                        raw_course_graph = {"nodes": merged_nodes, "edges": merged_edges}
                    else:
                        raw_course_graph = self.graph_store.get_course_visual_graph(user_id, target_docs)
                return map_knowledge_graph(raw_course_graph)
            if target_docs:
                raw_doc_graph = (
                    self.graph_store.get_chapter_visual_graph(user_id, target_docs[0], clean_chap)
                    if clean_chap
                    else self.graph_store.get_global_visual_graph(user_id, target_docs[0])
                )
                return map_knowledge_graph(raw_doc_graph)
            return map_knowledge_graph({"nodes": [], "links": []})
        self._require_file_name(file_name)
        raw = (
            self.graph_store.get_chapter_visual_graph(user_id, file_name, chapter_name)
            if chapter_name
            else self.graph_store.get_global_visual_graph(user_id, file_name)
        )
        return map_knowledge_graph(raw)

    def get_section_history(
        self,
        user_id: str,
        file_name: str,
        section_name: str,
        limit: int = 50,
    ) -> list[ChatTurnView]:
        self._require_file_name(file_name)
        if not section_name.strip():
            raise ValidationError("Section name is required.")
        return map_chat_history(
            self.graph_store.get_history_by_section(user_id, file_name, section_name, limit=limit)
        )

    def get_chat_history(
        self,
        user_id: str = "guest_01",
        file_name: str = "",
        section_name: str = "",
        limit: int = 50,
        course_id: str = "",
    ) -> list[ChatTurnView]:
        if not user_id or not user_id.strip():
            raise ValidationError("User ID is required.")
        safe_limit = max(1, min(int(limit or 50), 200))
        clean_user = user_id.strip()
        clean_file = file_name.strip()
        clean_sec = section_name.strip()
        clean_cid = course_id.strip()

        allowed_files: list[str] | None = None
        if clean_cid and not clean_sec:
            _, doc_ids = self._resolve_course_scope(clean_cid, clean_file)
            allowed_files = [f"course::{clean_cid}", *doc_ids]

        if hasattr(self.graph_store, "get_chat_history"):
            try:
                raw = self.graph_store.get_chat_history(
                    user_id=clean_user,
                    target_file="" if (allowed_files is not None and not clean_sec) else clean_file,
                    target_section=clean_sec,
                    limit=safe_limit,
                    allowed_files=allowed_files,
                )
            except TypeError:
                raw = self.graph_store.get_chat_history(
                    user_id=clean_user,
                    target_file=clean_file,
                    target_section=clean_sec,
                    limit=safe_limit,
                )
            return map_chat_history(raw)
        if clean_file and clean_sec and hasattr(self.graph_store, "get_history_by_section"):
            return map_chat_history(
                self.graph_store.get_history_by_section(clean_user, clean_file, clean_sec, limit=safe_limit)
            )
        if hasattr(self.graph_store, "get_raw_chat_turns_by_user"):
            raw_turns = list(self.graph_store.get_raw_chat_turns_by_user(clean_user) or [])
            return map_chat_history(raw_turns[-safe_limit:])
        return []

    def get_section_questions(self, parent_id: str) -> list[str]:
        if not parent_id.strip():
            raise ValidationError("Parent section ID is required.")
        return self.vector_store.get_section_questions(parent_id)

    def mark_concept_learned(self, user_id: str, concept_id: str) -> None:
        if not concept_id.strip():
            raise ValidationError("Concept ID is required.")
        self.graph_store.mark_concept_as_learned(concept_id, user_id)

    def mark_concepts_learned(self, user_id: str, concept_ids: list[str]) -> list[str]:
        if not user_id.strip():
            raise ValidationError("User ID is required.")
        cleaned = [str(cid).strip() for cid in concept_ids if str(cid).strip()]
        if not cleaned:
            raise ValidationError("At least one concept ID is required.")
        for cid in cleaned:
            self.graph_store.mark_concept_as_learned(cid, user_id)
        return cleaned

    def inspect_prerequisites(self, user_id: str, file_name: str, section_name: str) -> dict[str, Any]:
        self._require_file_name(file_name)
        if not section_name.strip():
            raise ValidationError("Section name is required.")
        return self.runtime_engine.inspect_section_prerequisites(user_id, file_name, section_name)

    def _get_virtual_course_section_details(
        self,
        *,
        course_id: str,
        user_id: str,
        section_name: str = "",
    ) -> list[dict[str, Any]]:
        syllabus = self.refresh_course_syllabus(
            course_id,
            user_id=user_id.strip() or "guest_01",
            polish_with_llm=False,
        ) or {}
        units = [u for u in (syllabus.get("units") or []) if isinstance(u, dict)]
        if not units:
            return []

        ordered_titles = [str(u.get("title") or "").strip() for u in units if str(u.get("title") or "").strip()]
        clean_filter = str(section_name or "").strip()
        if clean_filter:
            low_f = clean_filter.lower()
            target_units = [
                u for u in units
                if str(u.get("title") or "").strip().lower() == low_f
                or str(u.get("unit_id") or "").strip() == clean_filter
                or any(
                    str(sl.get("section") or "").strip().lower() == low_f
                    for sl in (u.get("source_slices") or [])
                    if isinstance(sl, dict)
                )
            ]
        else:
            target_units = units

        _, doc_ids = self._resolve_course_scope(course_id)
        raw_status_by_doc: dict[str, dict[str, Any]] = {}
        has_any_live_job = False
        for did in doc_ids:
            try:
                live_st = self.ingestion.get_ingestion_status(did) or {}
            except Exception:
                live_st = {}
            if str(live_st.get("status") or "idle").strip().lower() != "idle":
                has_any_live_job = True
            raw_status_by_doc[did] = self._resolve_doc_status_with_vector_fallback(did, pre_fetched=live_st)
        persisted_incomplete = (not has_any_live_job) and self._persisted_mode_is_incomplete(course_id)
        default_idle_st = "pending" if persisted_incomplete else "ready"

        virtual_file = f"course::{course_id}"
        stack_state = self.list_course_stack_state(user_id=user_id, file_name=virtual_file)
        handovers_by_sec = {
            str(h.get("from_section") or ""): h
            for h in stack_state.get("handovers", [])
            if h.get("from_section")
        }
        parked_by_sec = {
            str(s.get("section") or ""): s
            for s in stack_state.get("parked_sessions", [])
            if s.get("section")
        }

        builder = self._get_syllabus_builder()
        composed_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        all_concepts: list[str] = []
        for u in target_units:
            comp = builder.compose_unit_learning_material(course_id, u)
            composed_pairs.append((u, comp))
            all_concepts.extend(comp.get("main_entities") or comp.get("anchor_nodes") or [])

        batch_prereqs: dict[str, dict[str, list[str]]] | None = None
        if all_concepts and hasattr(self.graph_store, "get_batch_prerequisites"):
            try:
                batch_prereqs = self.graph_store.get_batch_prerequisites(list(dict.fromkeys(all_concepts)), user_id=user_id)
            except Exception:
                batch_prereqs = None

        details: list[dict[str, Any]] = []
        for idx, (u, comp) in enumerate(composed_pairs):
            unit_title = str(comp.get("title") or u.get("title") or "").strip()
            ents = list(comp.get("main_entities") or [])
            ancs = list(comp.get("anchor_nodes") or [])
            learned_prereqs: list[str] = []
            unlearned_prereqs: list[str] = []
            for concept in (ents or ancs):
                if batch_prereqs is not None:
                    entry = batch_prereqs.get(concept) or {}
                    learned_prereqs.extend(entry.get("learned") or [])
                    unlearned_prereqs.extend(entry.get("unlearned") or [])
                elif hasattr(self.graph_store, "get_learned_prerequisites"):
                    try:
                        learned_prereqs.extend(self.graph_store.get_learned_prerequisites(concept, user_id=user_id))
                        unlearned_prereqs.extend(self.graph_store.get_unlearned_prerequisites(concept, user_id=user_id))
                    except Exception:
                        pass

            next_section = ""
            if unit_title and unit_title in ordered_titles:
                pos = ordered_titles.index(unit_title)
                if pos + 1 < len(ordered_titles):
                    next_section = ordered_titles[pos + 1]

            bridge_note: dict[str, Any] | None = None
            if next_section and hasattr(self.graph_store, "get_anticipatory_bridge"):
                try:
                    raw_bridge = self.graph_store.get_anticipatory_bridge(user_id, virtual_file, next_section)
                    if isinstance(raw_bridge, dict) and raw_bridge.get("bridge_note"):
                        bridge_note = raw_bridge
                except Exception:
                    bridge_note = None

            source_slices = list(comp.get("source_slices") or [])
            unit_status = self._aggregate_virtual_slice_status(
                u,
                raw_status_by_doc,
                default_idle_status=default_idle_st,
            )
            learned_set = sorted(set(learned_prereqs))
            unlearned_set = sorted(set(unlearned_prereqs) - set(learned_set))
            details.append({
                "section": unit_title,
                "unit_id": u.get("unit_id"),
                "chapter": str(u.get("chapter") or ""),
                "parent_id": str(u.get("unit_id") or ""),
                "seq_id": u.get("seq_id", idx),
                "start_page": comp.get("start_page"),
                "end_page": comp.get("end_page"),
                "ingestion_status": unit_status,
                "subsections": list(comp.get("subsections") or []),
                "teaching_beats": list(comp.get("teaching_beats") or []),
                "page_content": str(comp.get("macro_context") or ""),
                "main_entities": ents,
                "anchor_nodes": ancs,
                "curriculum_steps": [
                    {
                        "step_title": unit_title,
                        "content_focus": ", ".join(
                            f"{sl.get('display_name') or sl.get('doc_id')} ({sl.get('role')})"
                            for sl in source_slices
                        ),
                        "required_agents": ["concept", "example"],
                    }
                ],
                "questions": list(comp.get("questions") or []),
                "figures": list(comp.get("figures") or []),
                "page_images": list(comp.get("page_images") or []),
                "learned_prerequisites": learned_set,
                "unlearned_prerequisites": unlearned_set,
                "next_section": next_section,
                "anticipatory_bridge": bridge_note,
                "handover": handovers_by_sec.get(unit_title),
                "parked_session": parked_by_sec.get(unit_title),
                "source_slices": source_slices,
                "has_new_supplement": bool(u.get("has_new_supplement")),
                "primary_doc_id": str(comp.get("primary_doc_id") or ""),
                "dedup_ratio": float(comp.get("dedup_ratio", 0.0) or 0.0),
            })
        return details

    def get_section_details(
        self,
        user_id: str,
        file_name: str,
        section_name: str = "",
    ) -> list[dict[str, Any]]:
        self._require_file_name(file_name)
        cid = self._virtual_course_id(file_name)
        if cid:
            return self._get_virtual_course_section_details(
                course_id=cid,
                user_id=user_id,
                section_name=section_name,
            )
        records = self.vector_store.get_section_exact(file_name, section_name) or []
        section_records = [
            rec for rec in records
            if (rec.get("metadata") or {}).get("type", "section_anchor") != "curriculum_group"
        ]
        section_records.sort(key=lambda r: (r.get("metadata") or {}).get("seq_id", 0))

        all_concepts: list[str] = []
        for rec in section_records:
            meta = rec.get("metadata") or {}
            ents = self._split_csv_or_list(meta.get("main_entities"))
            ancs = self._split_csv_or_list(meta.get("anchor_nodes"))
            all_concepts.extend(ents or ancs)

        batch_prereqs: dict[str, dict[str, list[str]]] | None = None
        if all_concepts and hasattr(self.graph_store, "get_batch_prerequisites"):
            try:
                batch_prereqs = self.graph_store.get_batch_prerequisites(all_concepts, user_id=user_id)
            except Exception:
                batch_prereqs = None

        ordered_toc_sections: list[str] = []
        if hasattr(self.graph_store, "get_table_of_contents"):
            try:
                toc_map = self.graph_store.get_table_of_contents(file_name) or {}
                if isinstance(toc_map, dict):
                    for chap_secs in toc_map.values():
                        if isinstance(chap_secs, list):
                            for cs in chap_secs:
                                clean_cs = str(cs or "").strip()
                                if clean_cs and clean_cs not in ordered_toc_sections:
                                    ordered_toc_sections.append(clean_cs)
            except Exception:
                ordered_toc_sections = []

        stack_state = self.list_course_stack_state(user_id=user_id, file_name=file_name)
        handovers_by_sec = {
            str(h.get("from_section") or ""): h
            for h in stack_state["handovers"]
            if h.get("from_section")
        }
        parked_by_sec = {
            str(s.get("section") or ""): s
            for s in stack_state["parked_sessions"]
            if s.get("section")
        }

        details: list[dict[str, Any]] = []
        for idx, rec in enumerate(section_records):
            meta = rec.get("metadata") or {}
            sec_title = str(meta.get("section", section_name or "")).strip()
            parent_id = str(meta.get("parent_id", "")).strip()

            main_entities = self._split_csv_or_list(meta.get("main_entities"))
            anchor_nodes = self._split_csv_or_list(meta.get("anchor_nodes"))

            curriculum_steps = []
            if sec_title and hasattr(self.vector_store, "get_curriculum_groups"):
                try:
                    curriculum_steps = self.vector_store.get_curriculum_groups(file_name, sec_title)
                except Exception:
                    curriculum_steps = []

            questions: list[str] = []
            if parent_id and hasattr(self.vector_store, "get_section_questions"):
                try:
                    questions = self.vector_store.get_section_questions(parent_id)
                except Exception:
                    questions = []

            learned_prereqs: list[str] = []
            unlearned_prereqs: list[str] = []
            for concept in (main_entities or anchor_nodes):
                if batch_prereqs is not None:
                    entry = batch_prereqs.get(concept) or {}
                    learned_prereqs.extend(entry.get("learned") or [])
                    unlearned_prereqs.extend(entry.get("unlearned") or [])
                else:
                    try:
                        learned_prereqs.extend(self.graph_store.get_learned_prerequisites(concept, user_id=user_id))
                        unlearned_prereqs.extend(self.graph_store.get_unlearned_prerequisites(concept, user_id=user_id))
                    except Exception:
                        pass

            next_section = ""
            if sec_title and sec_title in ordered_toc_sections:
                toc_pos = ordered_toc_sections.index(sec_title)
                if toc_pos + 1 < len(ordered_toc_sections):
                    next_section = ordered_toc_sections[toc_pos + 1]
            if not next_section and idx + 1 < len(section_records):
                next_section = str((section_records[idx + 1].get("metadata") or {}).get("section") or "").strip()

            bridge_note: dict[str, Any] | None = None
            if next_section and hasattr(self.graph_store, "get_anticipatory_bridge"):
                try:
                    raw_bridge = self.graph_store.get_anticipatory_bridge(user_id, file_name, next_section)
                    if isinstance(raw_bridge, dict) and raw_bridge.get("bridge_note"):
                        bridge_note = raw_bridge
                except Exception:
                    bridge_note = None

            page_content = str(rec.get("page_content") or "")
            subsections = parse_json_list(meta.get("subsections_json"))
            teaching_beats = parse_json_list(meta.get("teaching_beats_json"))
            if not teaching_beats and page_content:
                teaching_beats = fallback_slice_markdown_beats(
                    page_content,
                    start_page=meta.get("start_page"),
                    end_page=meta.get("end_page"),
                )

            learned_set = sorted(set(learned_prereqs))
            unlearned_set = sorted(set(unlearned_prereqs) - set(learned_set))
            details.append({
                "section": sec_title,
                "chapter": str(meta.get("Chapter") or meta.get("chapter") or ""),
                "parent_id": parent_id,
                "seq_id": meta.get("seq_id", 0),
                "start_page": meta.get("start_page"),
                "end_page": meta.get("end_page"),
                "ingestion_status": str(meta.get("ingestion_status") or "ready"),
                "subsections": subsections,
                "teaching_beats": teaching_beats,
                "page_content": page_content,
                "main_entities": main_entities,
                "anchor_nodes": anchor_nodes,
                "curriculum_steps": curriculum_steps,
                "questions": questions,
                "figures": parse_json_list(meta.get("visual_figures_json")),
                "page_images": parse_json_list(meta.get("page_images_json")),
                "learned_prerequisites": learned_set,
                "unlearned_prerequisites": unlearned_set,
                "next_section": next_section,
                "anticipatory_bridge": bridge_note,
                "handover": handovers_by_sec.get(sec_title),
                "parked_session": parked_by_sec.get(sec_title),
            })

        return details

    def generate_simulation(
        self,
        user_id: str,
        file_name: str,
        section_name: str,
        focus: str = "",
        language: str = "",
    ) -> dict[str, Any]:
        self._require_file_name(file_name)
        if not section_name.strip():
            raise ValidationError("Section name is required.")
        lang = self.resolve_language(user_id, language)
        try:
            clean_focus = focus.strip()
            sim_kwargs: dict[str, Any] = {"user_id": user_id}
            if clean_focus:
                sim_kwargs["focus"] = clean_focus
            if lang != "vi":
                sim_kwargs["language"] = lang
            try:
                sim, error = self.runtime_engine.get_section_simulation(
                    file_name,
                    section_name,
                    **sim_kwargs,
                )
            except TypeError:
                sim_kwargs.pop("language", None)
                sim, error = self.runtime_engine.get_section_simulation(
                    file_name,
                    section_name,
                    **sim_kwargs,
                )
        except Exception as exc:
            raise OperationFailedError("The simulation could not be generated.") from exc
        if error or not sim:
            raise OperationFailedError(error or "No simulation returned.")
        return sim

    @staticmethod
    def _split_csv_or_list(raw: Any) -> list[str]:
        if not raw:
            return []
        items = raw if isinstance(raw, (list, tuple, set)) else str(raw).split(",")
        return list(dict.fromkeys(str(item).strip() for item in items if str(item).strip()))

    def _sync_course_after_doc_removal(self, course_id: str) -> None:
        clean_cid = str(course_id or "").strip()
        if not clean_cid:
            return
        syllabus = None
        try:
            syllabus = self.refresh_course_syllabus(clean_cid, polish_with_llm=False)
        except Exception:
            syllabus = None
        if hasattr(self.graph_store, "get_course_mode_state") and hasattr(self.graph_store, "save_course_mode_state"):
            try:
                with self._get_course_mode_lock():
                    existing = self.graph_store.get_course_mode_state(clean_cid)
                    if isinstance(existing, dict):
                        agg = self.get_ingestion_status(f"course::{clean_cid}")
                        agg_status = str(agg.get("status") or "idle").strip().lower()
                        agg_pct = float(agg.get("percent", 0.0) or 0.0)
                        updated = dict(existing)
                        if agg_status in {"processing", "active"}:
                            updated["bg_extraction_status"] = "processing"
                            updated["bg_extraction_progress"] = agg_pct
                            updated["deep_ready"] = False
                        elif agg_status in {"pending", "queued"}:
                            updated["bg_extraction_status"] = "pending"
                            updated["bg_extraction_progress"] = agg_pct
                            updated["deep_ready"] = False
                        elif agg_status == "completed":
                            updated["bg_extraction_status"] = "completed"
                            updated["bg_extraction_progress"] = 100.0
                            updated["deep_ready"] = True
                        else:
                            updated["bg_extraction_status"] = "idle"
                            updated["bg_extraction_progress"] = max(0.0, min(99.9, agg_pct)) if int(agg.get("total", 0) or 0) > 0 else 0.0
                            updated["deep_ready"] = False
                        updated["updated_at_ms"] = int(time.time() * 1000)
                        validated = CourseModeState.model_validate({**updated, "course_id": clean_cid}).model_dump()
                        self.graph_store.save_course_mode_state(clean_cid, validated)
            except Exception:
                pass
        self._sync_milestones_for_all_course_users(
            clean_cid,
            syllabus=syllabus,
        )

    def delete_document(self, file_name: str) -> None:
        self._require_file_name(file_name)
        if hasattr(self.ingestion, "cancel_job"):
            try:
                self.ingestion.cancel_job(file_name, remove=True)
            except TypeError:
                self.ingestion.cancel_job(file_name)
        self.vector_store.delete_source(file_name)
        self.graph_store.delete_source(file_name)
        self.graph_store.delete_table_of_contents(file_name)
        if hasattr(self.graph_store, "remove_document_from_course"):
            res = self.graph_store.remove_document_from_course(file_name)
            touched_cids: list[str] = []
            if isinstance(res, str) and res.strip():
                touched_cids = [res.strip()]
            elif isinstance(res, list):
                for ac in res:
                    if isinstance(ac, dict) and ac.get("course_id"):
                        touched_cids.append(str(ac["course_id"]).strip())
                    elif isinstance(ac, str) and ac.strip():
                        touched_cids.append(ac.strip())
            for tcid in touched_cids:
                self._sync_course_after_doc_removal(tcid)
        if self.asset_store is not None:
            self.asset_store.delete_document_assets(file_name)

    def remove_course_doc(self, doc_id: str, course_id: str = "") -> dict[str, Any]:
        clean_doc = str(doc_id or "").strip()
        self._require_file_name(clean_doc)
        touched: str | None = None
        if hasattr(self.graph_store, "remove_document_from_course"):
            res = self.graph_store.remove_document_from_course(clean_doc)
            if isinstance(res, str) and res.strip():
                touched = res.strip()
        cid_to_refresh = str(touched or course_id or "").strip()
        if cid_to_refresh:
            self._sync_course_after_doc_removal(cid_to_refresh)
        return {"removed": True, "doc_id": clean_doc, "course_id": cid_to_refresh}

    def delete_llm_key(self, provider: str, key_id: str) -> bool:
        clean_prov = str(provider or "").strip()
        clean_kid = str(key_id or "").strip()
        if not clean_prov or not clean_kid:
            raise ValidationError("Provider and key_id are required.")
        from orchestrator.key_pool import get_global_key_pool, normalize_provider

        return bool(get_global_key_pool().remove_key(normalize_provider(clean_prov), clean_kid))

    def _clear_user_runtime_state(self, user_id: str) -> None:
        clean_uid = user_id.strip()
        consolidator = getattr(self, "sleep_consolidator", None)
        if consolidator is not None and hasattr(consolidator, "cancel_user_timers"):
            consolidator.cancel_user_timers(clean_uid)
        if hasattr(self.runtime_engine, "clear_user_sessions"):
            self.runtime_engine.clear_user_sessions(clean_uid)

    def reset_user(self, user_id: str) -> None:
        if not user_id.strip():
            raise ValidationError("User ID is required.")
        self._clear_user_runtime_state(user_id)
        self.vector_store.delete_user_history(user_id)
        self.graph_store.reset_user_data(user_id)

    def list_users(self) -> list[dict[str, Any]]:
        if hasattr(self.graph_store, "list_users"):
            return list(self.graph_store.list_users() or [])
        return [
            {
                "user_id": "guest_01",
                "display_name": "Học viên mặc định",
                "goal": "",
                "preferred_language": "vi",
                "due_count": 0,
            }
        ]

    def upsert_user(
        self,
        user_id: str,
        display_name: str,
        goal: str = "",
        preferred_language: str = "",
    ) -> dict[str, Any]:
        clean_uid = user_id.strip()
        clean_name = display_name.strip()
        if not clean_uid or not clean_name:
            raise ValidationError("User ID and display name are required.")
        lang = normalize_lang(preferred_language or "vi") if preferred_language else ""
        if hasattr(self.graph_store, "upsert_user"):
            try:
                return self.graph_store.upsert_user(
                    clean_uid,
                    clean_name,
                    goal.strip(),
                    preferred_language=lang,
                )
            except TypeError:
                return self.graph_store.upsert_user(clean_uid, clean_name, goal.strip())
        return {
            "user_id": clean_uid,
            "display_name": clean_name,
            "goal": goal.strip(),
            "preferred_language": lang or "vi",
            "due_count": 0,
        }

    def set_user_language(self, user_id: str, language: str) -> dict[str, Any]:
        clean_uid = (user_id or "").strip() or "guest_01"
        lang = normalize_lang(language)
        if hasattr(self.graph_store, "set_user_language"):
            return self.graph_store.set_user_language(clean_uid, lang)
        return {
            "user_id": clean_uid,
            "display_name": clean_uid,
            "goal": "",
            "preferred_language": lang,
            "due_count": 0,
        }

    def delete_user(self, user_id: str) -> bool:
        clean_uid = user_id.strip()
        if not clean_uid:
            raise ValidationError("User ID is required.")
        self._clear_user_runtime_state(clean_uid)
        deleted = True
        if hasattr(self.graph_store, "delete_user"):
            deleted = bool(self.graph_store.delete_user(clean_uid))
        else:
            self.graph_store.reset_user_data(clean_uid)
        self.vector_store.delete_user_history(clean_uid)
        return deleted

    def clear_chat_history(
        self,
        user_id: str,
        file_name: str = "",
        section_name: str = "",
        course_id: str = "",
    ) -> int:
        clean_uid = user_id.strip() or "guest_01"
        clean_file = file_name.strip()
        clean_sec = section_name.strip()
        clean_cid = course_id.strip()
        allowed_files: list[str] | None = None
        if clean_cid and not clean_sec:
            _, doc_ids = self._resolve_course_scope(clean_cid, clean_file)
            allowed_files = [f"course::{clean_cid}", *doc_ids]

        deleted_ids: list[str] = []
        if hasattr(self.graph_store, "delete_chat_history"):
            try:
                deleted_ids = list(
                    self.graph_store.delete_chat_history(
                        user_id=clean_uid,
                        target_file="" if (allowed_files is not None and not clean_sec) else clean_file,
                        target_section=clean_sec,
                        allowed_files=allowed_files,
                    )
                    or []
                )
            except TypeError:
                deleted_ids = list(
                    self.graph_store.delete_chat_history(
                        user_id=clean_uid,
                        target_file=clean_file,
                        target_section=clean_sec,
                    )
                    or []
                )
        if deleted_ids and hasattr(self.vector_store, "delete_turns_by_ids"):
            self.vector_store.delete_turns_by_ids(clean_uid, deleted_ids)
        return len(deleted_ids)

    def get_due_reviews(
        self,
        user_id: str,
        file_name: str = "",
        limit: int = 30,
        course_id: str = "",
    ) -> list[dict[str, Any]]:
        clean_uid = user_id.strip() or "guest_01"
        clean_cid = course_id.strip()
        allowed_files: list[str] | None = None
        if clean_cid:
            _, allowed_files = self._resolve_course_scope(clean_cid, file_name)
        if hasattr(self.graph_store, "get_due_fsrs_cards"):
            try:
                return list(
                    self.graph_store.get_due_fsrs_cards(
                        user_id=clean_uid,
                        file_name="" if allowed_files is not None else file_name.strip(),
                        limit=limit,
                        allowed_files=allowed_files,
                    )
                    or []
                )
            except TypeError:
                return list(
                    self.graph_store.get_due_fsrs_cards(
                        user_id=clean_uid,
                        file_name=file_name.strip(),
                        limit=limit,
                    )
                    or []
                )
        return []

    def submit_fsrs_review(
        self,
        user_id: str,
        concept_id: str,
        rating: int,
        file_name: str = "",
        course_id: str = "",
    ) -> dict[str, Any]:
        clean_uid = user_id.strip() or "guest_01"
        clean_cid = concept_id.strip()
        if not clean_cid:
            raise ValidationError("Concept ID is required.")
        if int(rating) not in {1, 2, 3, 4}:
            raise ValidationError("FSRS rating must be between 1 and 4.")
        if not hasattr(self.graph_store, "record_fsrs_review"):
            return {"concept_id": clean_cid, "due_count": 0, "boosted_prerequisites": []}
        result = dict(self.graph_store.record_fsrs_review(clean_uid, clean_cid, int(rating)))
        remaining = self.get_due_reviews(clean_uid, file_name=file_name, limit=200, course_id=course_id)
        result["due_count"] = len(remaining)
        return result

    @staticmethod
    def _require_file_name(file_name: str) -> None:
        if not file_name.strip():
            raise ValidationError("File name is required.")
