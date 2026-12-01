"""Unified application facade for Your Learning."""

from collections.abc import Callable, Iterable, Mapping
import hashlib
import json
import os
import re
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
from application.events import ApplicationEvent, EventKind
from application.exceptions import InvalidModeError, OperationFailedError, ValidationError
from application.ingestion_service import IngestionService
from application.syllabus_merger import CourseSyllabusBuilder
from core.evidence_guard import persist_verified_misconception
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
    ):
        self.ingestion = ingestion
        self.runtime_engine = runtime_engine
        self.vector_store = vector_store
        self.graph_store = graph_store
        self.asset_store = asset_store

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

        def _invoke_stream():
            try:
                return self.runtime_engine.stream_qa_action(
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
            except TypeError:
                fallback_kw = {k: v for k, v in stream_kwargs.items() if k not in {"course_id", "playhead_commit"}}
                return self.runtime_engine.stream_qa_action(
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

    def ingest(self, request: IngestDocumentRequest) -> Iterable[ApplicationEvent]:
        meta = self._finalize_course_attachment(request)
        cid = str(getattr(request, "course_id", "") or meta.get("course_id") or "").strip()

        def _stream_and_sync() -> Iterable[ApplicationEvent]:
            synced = False
            for ev in self.ingestion.ingest(request):
                if ev.kind == EventKind.FINAL and cid and not synced:
                    synced = True
                    try:
                        self.refresh_course_syllabus(
                            cid,
                            user_id=getattr(request, "user_id", "guest_01") or "guest_01",
                            polish_with_llm=False,
                        )
                    except Exception:
                        pass
                yield ev

        return _stream_and_sync()

    def ingest_fast_start(self, request: IngestDocumentRequest) -> dict[str, Any]:
        if not request.file_name or not request.file_name.strip():
            raise ValidationError("Document file_name is required.")
        if not request.content or not request.content.strip():
            raise ValidationError("Document content cannot be empty.")
        meta = self._finalize_course_attachment(request)
        result = self.ingestion.ingest_fast_start(request)
        cid = str(getattr(request, "course_id", "") or meta.get("course_id") or "").strip()
        if cid:
            try:
                self.refresh_course_syllabus(
                    cid,
                    user_id=getattr(request, "user_id", "guest_01") or "guest_01",
                    polish_with_llm=False,
                )
            except Exception:
                pass
        return result

    @staticmethod
    def _pretty_stem(raw_name: str) -> str:
        clean = re.sub(r"^doc_[0-9a-f]{8}__", "", os.path.basename(str(raw_name or "").strip()))
        stem = os.path.splitext(clean)[0].strip()
        return stem or clean or "Môn học mới"

    def _finalize_course_attachment(self, request: IngestDocumentRequest) -> dict[str, str]:
        doc_id = str(request.file_name or "").strip()
        if not doc_id or not hasattr(self.graph_store, "attach_document_to_course"):
            return {"course_id": "", "course_title": "", "display_name": self._pretty_stem(doc_id)}
        cid = str(getattr(request, "course_id", "") or "").strip()
        c_title = str(getattr(request, "course_title", "") or "").strip()
        disp = str(getattr(request, "display_name", "") or "").strip() or self._pretty_stem(doc_id)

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
    ) -> tuple[IngestDocumentRequest, dict[str, str]]:
        clean_raw = str(raw_name or "").strip() or "uploaded_doc.md"
        clean_cid = str(course_id or "").strip()
        clean_ctitle = str(course_title or "").strip()
        clean_disp = str(display_name or "").strip()

        has_workspace_params = bool(clean_cid or clean_ctitle or clean_disp)
        if not has_workspace_params:
            req = IngestDocumentRequest(
                file_name=clean_raw,
                content=content,
                file_bytes=file_bytes,
                user_id=user_id,
            )
            meta = self._finalize_course_attachment(req)
            return req, meta

        safe_base = re.sub(r"[^a-zA-Z0-9._-]+", "_", os.path.basename(clean_raw)).strip("_") or "document.md"
        doc_id = f"doc_{uuid.uuid4().hex[:8]}__{safe_base}"
        final_disp = clean_disp or self._pretty_stem(clean_raw)
        if not clean_cid:
            clean_cid = f"course_{uuid.uuid4().hex[:8]}"
            if hasattr(self.graph_store, "create_course"):
                self.graph_store.create_course(title=clean_ctitle or final_disp, course_id=clean_cid)
        elif hasattr(self.graph_store, "get_course") and self.graph_store.get_course(clean_cid) is None:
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
        )
        return req, {
            "doc_id": doc_id,
            "course_id": clean_cid,
            "course_title": course_title_resolved,
            "display_name": final_disp,
        }

    def _aggregate_virtual_slice_status(
        self,
        unit: dict[str, Any],
        raw_status_by_doc: dict[str, dict[str, Any]],
    ) -> str:
        states: list[str] = []
        for sl in (unit.get("source_slices") or []):
            if not isinstance(sl, dict):
                continue
            did = str(sl.get("doc_id") or "").strip()
            sec = str(sl.get("section") or "").strip()
            st_map = (raw_status_by_doc.get(did) or {}).get("sections") or {}
            st = str(st_map.get(sec) or "ready").strip().lower()
            states.append(st)
        if any(s in {"processing", "active"} for s in states):
            return "processing"
        if any(s in {"pending", "queued"} for s in states):
            return "pending"
        return "ready"

    def get_ingestion_status(self, file_name: str) -> dict[str, Any]:
        self._require_file_name(file_name)
        cid = self._virtual_course_id(file_name)
        if not cid:
            return self.ingestion.get_ingestion_status(file_name)
        _, doc_ids = self._resolve_course_scope(cid)
        raw_by_doc: dict[str, dict[str, Any]] = {}
        total = 0
        completed = 0
        overall_states: list[str] = []
        for did in doc_ids:
            try:
                st = self.ingestion.get_ingestion_status(did) or {}
            except Exception:
                st = {}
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

        unit_sections: dict[str, str] = {}
        for u in (syllabus.get("units") or []):
            if isinstance(u, dict) and u.get("title"):
                unit_sections[str(u["title"])] = self._aggregate_virtual_slice_status(u, raw_by_doc)

        if total <= 0 and unit_sections:
            total = len(unit_sections)
            completed = sum(1 for v in unit_sections.values() if v == "ready")

        pct = round((completed / total) * 100.0, 1) if total > 0 else 100.0
        agg_status = (
            "processing"
            if any(s in {"processing", "queued", "active"} for s in overall_states)
            else ("completed" if doc_ids else "idle")
        )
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
        lang = self.resolve_language(request.user_id, getattr(request, "language", ""))
        if lang != "vi":
            extra_lesson_kwargs["language"] = lang

        return self._iter_runtime_events(
            lambda: self.runtime_engine.process_action(
                action_mode="LEARNING",
                target_file=request.target_file,
                target_section=request.target_section,
                step_data=request.step_data,
                user_id=request.user_id,
                **extra_lesson_kwargs,
            ),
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
        lang = self.resolve_language(request.user_id, getattr(request, "language", ""))
        if lang != "vi":
            resume_kwargs["language"] = lang

        return self._iter_runtime_events(
            lambda: self.runtime_engine.resume_lesson(
                user_id=request.user_id,
                target_file=request.target_file,
                target_section=request.target_section,
                student_reply=request.student_reply,
                action=action,
                **resume_kwargs,
            ),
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

    def _build_course_view(
        self,
        course: dict[str, Any],
        user_id: str,
        live_sources: set[str],
    ) -> dict[str, Any]:
        cid = str(course.get("course_id") or "")
        raw_docs = [d for d in (course.get("documents") or []) if isinstance(d, dict) and d.get("doc_id")]
        doc_ids = [str(d["doc_id"]) for d in raw_docs]

        enriched_docs: list[dict[str, Any]] = []
        for d in raw_docs:
            did = str(d["doc_id"])
            try:
                status_info = self.ingestion.get_ingestion_status(did) if hasattr(self.ingestion, "get_ingestion_status") else {}
            except Exception:
                status_info = {}
            enriched_docs.append({
                "doc_id": did,
                "display_name": str(d.get("display_name") or self._pretty_stem(did)),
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

        return {
            "course_id": cid,
            "title": str(course.get("title") or "Môn học mới"),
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
            "created_at": course.get("created_at"),
            "updated_at": course.get("updated_at"),
        }

    def list_courses(self, user_id: str = "guest_01") -> list[dict[str, Any]]:
        clean_uid = user_id.strip() or "guest_01"
        self.ensure_legacy_courses_synced()
        if not hasattr(self.graph_store, "list_courses"):
            return []
        try:
            live_sources = {str(s) for s in (self.vector_store.list_sources() or [])}
        except Exception:
            live_sources = set()
        return [
            self._build_course_view(c, clean_uid, live_sources)
            for c in self.graph_store.list_courses()
        ]

    def get_course_details(self, course_id: str, user_id: str = "guest_01") -> dict[str, Any] | None:
        clean_cid = course_id.strip()
        if not clean_cid or not hasattr(self.graph_store, "get_course"):
            return None
        clean_uid = user_id.strip() or "guest_01"
        self.ensure_legacy_courses_synced()
        course = self.graph_store.get_course(clean_cid)
        if course is None:
            return None
        try:
            live_sources = {str(s) for s in (self.vector_store.list_sources() or [])}
        except Exception:
            live_sources = set()
        return self._build_course_view(course, clean_uid, live_sources)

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
    ) -> dict[str, Any] | None:
        clean_cid = str(course_id or "").strip()
        if not clean_cid:
            raise ValidationError("Course ID is required.")
        clean_uid = user_id.strip() or "guest_01"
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
            if hasattr(self.graph_store, "get_course_visual_graph"):
                return map_knowledge_graph(self.graph_store.get_course_visual_graph(user_id, doc_ids))
            if doc_ids:
                return map_knowledge_graph(self.graph_store.get_global_visual_graph(user_id, doc_ids[0]))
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
        for did in doc_ids:
            try:
                raw_status_by_doc[did] = self.ingestion.get_ingestion_status(did) or {}
            except Exception:
                raw_status_by_doc[did] = {}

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
            unit_status = self._aggregate_virtual_slice_status(u, raw_status_by_doc)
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

    def delete_document(self, file_name: str) -> None:
        self._require_file_name(file_name)
        if hasattr(self.ingestion, "cancel_job"):
            self.ingestion.cancel_job(file_name)
        self.vector_store.delete_source(file_name)
        self.graph_store.delete_source(file_name)
        self.graph_store.delete_table_of_contents(file_name)
        if hasattr(self.graph_store, "remove_document_from_course"):
            affected_courses = self.graph_store.remove_document_from_course(file_name) or []
            for ac in affected_courses:
                if isinstance(ac, dict) and ac.get("course_id") and ac.get("documents"):
                    try:
                        self.refresh_course_syllabus(str(ac["course_id"]), polish_with_llm=False)
                    except Exception:
                        pass
        if self.asset_store is not None:
            self.asset_store.delete_document_assets(file_name)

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
