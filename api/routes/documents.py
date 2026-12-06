"""Document library and ingestion routes."""

import asyncio
import json
from typing import Any, Dict, List, Optional, get_args
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from api.demo_guard import is_demo_active, upload_quota
from api.dependencies import get_learning_app
from api.routes.ws import manager as ws_manager
from application.contracts import (
    GradeQuizRequest,
    IngestDocumentRequest,
    QuizRequest,
)
from application.exceptions import OperationFailedError, ResourceNotFoundError, ValidationError
from application.facade import LearningApplication
from config.settings import settings
from core.extension_contracts import DisciplineCategory, ProjectSelectionMode
from core.schemas import DepthMode

router = APIRouter(prefix="/api", tags=["documents"])

MAX_INGEST_FILE_SIZE = 50 * 1024 * 1024  # 50 MB limit


class PrioritizeSectionPayload(BaseModel):
    section: str
    wait_seconds: float = Field(default=0.0, ge=0.0, le=60.0)


class LearnConceptsPayload(BaseModel):
    user_id: str = Field(default="guest_01")
    concept_ids: List[str] = Field(default_factory=list)


class QuizGeneratePayload(BaseModel):
    user_id: str = Field(default="guest_01")
    target_file: str
    target_section: str
    language: Optional[str] = Field(default="")


class QuizGradePayload(BaseModel):
    user_id: str = Field(default="guest_01")
    quiz: List[Dict[str, Any]]
    answers: Dict[str, int]
    language: Optional[str] = Field(default="")


class SimulationRequestPayload(BaseModel):
    user_id: str = Field(default="guest_01")
    section: str
    focus: str = Field(default="")
    language: Optional[str] = Field(default="")


class CourseCreatePayload(BaseModel):
    title: str = Field(..., description="Course Workspace title (duplicates allowed)")
    description: str = Field(default="", description="Optional course syllabus/notes")
    language: Optional[str] = Field(default="")


class CourseUpdatePayload(BaseModel):
    title: Optional[str] = Field(default=None, description="Updated course title")
    description: Optional[str] = Field(default=None, description="Updated description")
    language: Optional[str] = Field(default="")


class CourseModeSwitchPayload(BaseModel):
    user_id: str = Field(default="guest_01")
    to_mode: DepthMode
    document_name: str = Field(default="")
    section_name: str = Field(default="")
    language: Optional[str] = Field(default="")


class CourseDisciplinePayload(BaseModel):
    user_id: str = Field(default="guest_01")
    category: Optional[DisciplineCategory]
    language: Optional[str] = Field(default="")


class ProjectSuggestionsPayload(BaseModel):
    user_id: str = Field(default="guest_01")
    refresh: bool = Field(default=False)
    language: Optional[str] = Field(default="")


class ProjectSelectPayload(BaseModel):
    user_id: str = Field(default="guest_01")
    selection_mode: ProjectSelectionMode
    suggestion_id: Optional[str] = Field(default=None)
    custom_title: Optional[str] = Field(default=None)
    custom_summary: Optional[str] = Field(default=None)
    language: Optional[str] = Field(default="")


class ProjectTogglePayload(BaseModel):
    user_id: str = Field(default="guest_01")
    enabled: bool
    language: Optional[str] = Field(default="")


def _call_with_language(fn: Any, *args: Any, language: str = "", **kwargs: Any) -> Any:
    try:
        return fn(*args, language=language, **kwargs)
    except TypeError as exc:
        if "language" in str(exc):
            return fn(*args, **kwargs)
        raise


@router.get("/courses")
def list_courses(
    user_id: str = "guest_01",
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """List all Course Workspaces (multi-file study workspaces) with aggregated progress & FSRS due badges."""
    try:
        courses = _call_with_language(
            facade.list_courses,
            user_id=user_id.strip() or "guest_01",
            language=str(language or "").strip(),
        )
        return {"courses": courses}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to list courses: {str(exc)}")


@router.post("/courses")
def create_course(
    payload: CourseCreatePayload,
    user_id: str = "guest_01",
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Create a new (even empty) Course Workspace with an immutable course_id."""
    try:
        lang = str(payload.language or language or "").strip()
        created = facade.create_course(title=payload.title, description=payload.description)
        details = _call_with_language(
            facade.get_course_details,
            created["course_id"],
            user_id=user_id.strip() or "guest_01",
            language=lang,
        ) or created
        return {"status": "success", "course": details}
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to create course: {str(exc)}")


@router.get("/courses/{course_id}")
def get_course_details(
    course_id: str,
    user_id: str = "guest_01",
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return one Course Workspace, its constituent files, progress, and parked pops."""
    try:
        course = _call_with_language(
            facade.get_course_details,
            course_id=course_id,
            user_id=user_id.strip() or "guest_01",
            language=str(language or "").strip(),
        )
        if course is None:
            raise HTTPException(status_code=404, detail="Course not found.")
        return {"course": course}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load course details: {str(exc)}")


@router.patch("/courses/{course_id}")
def update_course(
    course_id: str,
    payload: CourseUpdatePayload,
    user_id: str = "guest_01",
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Rename a Course Workspace or update its description without touching document IDs."""
    try:
        lang = str(payload.language or language or "").strip()
        updated = facade.update_course(course_id=course_id, title=payload.title, description=payload.description)
        if updated is None:
            raise HTTPException(status_code=404, detail="Course not found.")
        details = _call_with_language(
            facade.get_course_details,
            course_id=course_id,
            user_id=user_id.strip() or "guest_01",
            language=lang,
        ) or updated
        return {"status": "success", "course": details}
    except HTTPException:
        raise
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to update course: {str(exc)}")


@router.delete("/courses/{course_id}")
def delete_course(
    course_id: str,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Delete a Course Workspace and all constituent uploaded documents cleanly."""
    try:
        res = facade.delete_course(course_id=course_id)
        if not res.get("deleted"):
            raise HTTPException(status_code=404, detail="Course not found.")
        return {"status": "success", **res}
    except HTTPException:
        raise
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to delete course: {str(exc)}")


@router.get("/courses/{course_id}/graph")
def get_course_graph(
    course_id: str,
    chapter: Optional[str] = None,
    file_name: str = "",
    user_id: str = "guest_01",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return unified Neo4j knowledge graph aggregated across all files inside a Course Workspace."""
    try:
        graph = facade.get_graph(
            user_id=user_id,
            file_name=file_name,
            chapter_name=chapter,
            course_id=course_id,
        )
        return {"course_id": course_id, "nodes": graph.nodes, "edges": graph.edges}
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load course knowledge graph: {str(exc)}")


@router.get("/courses/{course_id}/syllabus")
def get_course_syllabus(
    course_id: str,
    user_id: str = "guest_01",
    polish: bool = False,
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return merged Unified Course Syllabus view (sections, TOC, progress, call-stack) for a course."""
    try:
        view = _call_with_language(
            facade.get_course_syllabus_view,
            course_id=course_id,
            user_id=user_id.strip() or "guest_01",
            polish_with_llm=polish,
            language=str(language or "").strip(),
        )
        if view is None:
            raise HTTPException(status_code=404, detail="Course not found.")
        return view
    except HTTPException:
        raise
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to build unified course syllabus: {str(exc)}")


@router.get("/courses/{course_id}/mode")
def get_course_mode(
    course_id: str,
    user_id: str = "guest_01",
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return course-level depth mode, discipline profile, background extraction state, and project state."""
    try:
        clean_uid = user_id.strip() or "guest_01"
        lang = str(language or "").strip()
        mode_state = _call_with_language(facade.get_course_mode_state, course_id=course_id, user_id=clean_uid, language=lang)
        project_state = _call_with_language(facade.get_course_project_state, course_id=course_id, user_id=clean_uid, language=lang)
        return {"mode_state": mode_state, "project_state": project_state}
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load course mode: {str(exc)}")


@router.post("/courses/{course_id}/mode/switch")
def switch_course_mode(
    course_id: str,
    payload: CourseModeSwitchPayload,
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Switch a course between Express and Deep in 0s without losing progress, board sheets, or FSRS."""
    try:
        lang = str(payload.language or language or "").strip()
        return _call_with_language(
            facade.switch_course_depth_mode,
            course_id=course_id,
            user_id=payload.user_id.strip() or "guest_01",
            to_mode=payload.to_mode,
            document_name=payload.document_name,
            section_name=payload.section_name,
            language=lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to switch course mode: {str(exc)}")


@router.patch("/courses/{course_id}/discipline")
def update_course_discipline(
    course_id: str,
    payload: CourseDisciplinePayload,
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Apply or clear 1-tap manual discipline override at the course level."""
    try:
        lang = str(payload.language or language or "").strip()
        return _call_with_language(
            facade.set_course_discipline,
            course_id=course_id,
            category=payload.category,
            user_id=payload.user_id.strip() or "guest_01",
            language=lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to update course discipline: {str(exc)}")


@router.get("/courses/{course_id}/project")
def get_course_project(
    course_id: str,
    user_id: str = "guest_01",
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return course-level Project suggestions, chapter-aligned Milestones, and freeze state."""
    try:
        return _call_with_language(
            facade.get_course_project_state,
            course_id=course_id,
            user_id=user_id.strip() or "guest_01",
            language=str(language or "").strip(),
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load course project state: {str(exc)}")


@router.post("/courses/{course_id}/project/suggestions")
def generate_course_project_suggestions(
    course_id: str,
    payload: Optional[ProjectSuggestionsPayload] = None,
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Generate 3 discipline-tailored Project suggestions for a course."""
    try:
        uid = (payload.user_id if payload else "guest_01").strip() or "guest_01"
        refresh = bool(payload.refresh) if payload else False
        lang = str((payload.language if payload else "") or language or "").strip()
        return _call_with_language(
            facade.generate_project_suggestions,
            course_id=course_id,
            user_id=uid,
            refresh=refresh,
            language=lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to generate project suggestions: {str(exc)}")


@router.post("/courses/{course_id}/project/select")
def select_course_project(
    course_id: str,
    payload: ProjectSelectPayload,
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Select a suggested project, custom topic, or No Project, and auto-tick completed chapters."""
    try:
        lang = str(payload.language or language or "").strip()
        return _call_with_language(
            facade.select_course_project,
            course_id=course_id,
            user_id=payload.user_id.strip() or "guest_01",
            selection_mode=payload.selection_mode,
            suggestion_id=payload.suggestion_id or "",
            custom_title=payload.custom_title or "",
            custom_summary=payload.custom_summary or "",
            language=lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to select course project: {str(exc)}")


@router.post("/courses/{course_id}/project/toggle")
def toggle_course_project(
    course_id: str,
    payload: ProjectTogglePayload,
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Enable (unfreeze + auto-tick) or disable (lossless freeze) a course project."""
    try:
        lang = str(payload.language or language or "").strip()
        return _call_with_language(
            facade.toggle_course_project,
            course_id=course_id,
            user_id=payload.user_id.strip() or "guest_01",
            enabled=payload.enabled,
            language=lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to toggle course project: {str(exc)}")


@router.get("/documents")
def list_documents(
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return all available documents and their curriculum structure."""
    try:
        if hasattr(facade, "ensure_legacy_courses_synced"):
            try:
                facade.ensure_legacy_courses_synced()
            except Exception:
                pass
        raw_docs = facade.list_documents()
        documents: List[Dict[str, Any]] = []
        graph_store = getattr(facade, "graph_store", None)

        for doc in raw_docs:
            toc = {}
            try:
                curriculum = facade.get_curriculum(doc.file_name)
                toc = curriculum.table_of_contents
            except Exception:
                toc = {}

            course_info = (
                graph_store.find_course_by_doc(doc.file_name)
                if graph_store is not None and hasattr(graph_store, "find_course_by_doc")
                else None
            )
            c_id = str((course_info or {}).get("course_id") or "")
            c_title = str((course_info or {}).get("title") or "")
            disp_name = ""
            if isinstance(course_info, dict):
                matched_doc = next(
                    (
                        d
                        for d in (course_info.get("documents") or [])
                        if isinstance(d, dict) and str(d.get("doc_id") or "") == doc.file_name
                    ),
                    None,
                )
                if matched_doc:
                    disp_name = str(matched_doc.get("display_name") or "")

            documents.append({
                "file_name": doc.file_name,
                "display_name": disp_name or doc.file_name,
                "course_id": c_id,
                "course_title": c_title,
                "table_of_contents": toc,
            })

        return {"documents": documents}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to list documents: {str(exc)}")


@router.get("/documents/{file_name}")
def get_document_details(
    file_name: str,
    user_id: str = "guest_01",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return curriculum and progress details for a specific document."""
    if not file_name or not file_name.strip():
        raise HTTPException(status_code=400, detail="File name cannot be empty.")
    try:
        curriculum = facade.get_curriculum(file_name)
        progress = facade.get_progress(user_id=user_id, file_name=file_name)
        stack_state = (
            facade.list_course_stack_state(user_id=user_id, file_name=file_name)
            if hasattr(facade, "list_course_stack_state")
            else {"handovers": [], "parked_sessions": []}
        )
        return {
            "file_name": file_name,
            "table_of_contents": curriculum.table_of_contents,
            "progress": {
                "total": progress.total,
                "learned": progress.learned,
                "percent": progress.percent,
            },
            "handovers": stack_state.get("handovers", []),
            "parked_sessions": stack_state.get("parked_sessions", []),
        }
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Document not found or error loading: {str(exc)}")


_VALID_DEPTH_CHOICES = set(get_args(DepthMode))
_VALID_DISCIPLINES = set(get_args(DisciplineCategory))


def _resolve_course_stage2_payload(
    facade: LearningApplication,
    course_id: str,
    user_id: str,
    language: str = "",
) -> tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    if not course_id:
        return None, None
    clean_lang = str(language or "").strip()
    mode_state: Optional[Dict[str, Any]] = None
    project_state: Optional[Dict[str, Any]] = None
    try:
        if hasattr(facade, "get_course_mode_state"):
            ms = _call_with_language(facade.get_course_mode_state, course_id, user_id=user_id, language=clean_lang)
            if isinstance(ms, dict):
                mode_state = ms
    except Exception:
        mode_state = None
    try:
        if hasattr(facade, "get_course_project_state"):
            ps = _call_with_language(facade.get_course_project_state, course_id, user_id=user_id, language=clean_lang)
            if isinstance(ps, dict):
                project_state = ps
    except Exception:
        project_state = None
    return mode_state, project_state


@router.post("/ingest")
async def ingest_document(
    request: Request,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Ingest a learning document (via file upload or JSON payload)."""
    content_type = request.headers.get("content-type", "")
    target_name = ""
    target_content = ""
    async_raw: Any = request.query_params.get("async_mode")
    target_user_id = str(request.query_params.get("user_id") or "local_user").strip() or "local_user"
    target_course_id = str(request.query_params.get("course_id") or "").strip()
    target_course_title = str(request.query_params.get("course_title") or "").strip()
    target_display_name = str(request.query_params.get("display_name") or "").strip()
    target_language = str(request.query_params.get("language") or "").strip()
    raw_depth_choice: Any = request.query_params.get("depth_choice")
    raw_discipline_override: Any = request.query_params.get("discipline_override")
    raw_ingestion_config: Any = request.query_params.get("ingestion_config")

    raw_file_bytes: bytes | None = None
    if "multipart/form-data" in content_type:
        form = await request.form()
        if async_raw is None:
            async_raw = form.get("async_mode")
        if form.get("user_id"):
            target_user_id = str(form.get("user_id") or "").strip() or target_user_id
        if form.get("course_id"):
            target_course_id = str(form.get("course_id") or "").strip()
        if form.get("course_title"):
            target_course_title = str(form.get("course_title") or "").strip()
        if form.get("display_name"):
            target_display_name = str(form.get("display_name") or "").strip()
        if not target_language and form.get("language"):
            target_language = str(form.get("language") or "").strip()
        if raw_depth_choice is None and form.get("depth_choice") is not None:
            raw_depth_choice = form.get("depth_choice")
        if raw_discipline_override is None and form.get("discipline_override") is not None:
            raw_discipline_override = form.get("discipline_override")
        if raw_ingestion_config is None and form.get("ingestion_config") is not None:
            raw_ingestion_config = form.get("ingestion_config")
        uploaded_file = form.get("file")
        if uploaded_file and hasattr(uploaded_file, "read"):
            target_name = getattr(uploaded_file, "filename", "uploaded_doc.md")
            raw_bytes = await uploaded_file.read()
            if len(raw_bytes) > MAX_INGEST_FILE_SIZE:
                raise HTTPException(status_code=413, detail="Document exceeds maximum allowed size of 50MB.")
            raw_file_bytes = raw_bytes
            clean_lower_name = target_name.strip().lower()
            if any(clean_lower_name.endswith(ext) for ext in (".pdf", ".pptx", ".ppt", ".docx")):
                target_content = f"[binary:{target_name}]" if raw_bytes else ""
            else:
                target_content = raw_bytes.decode("utf-8", errors="replace")
        else:
            target_name = str(form.get("file_name", ""))
            target_content = str(form.get("content", ""))
    else:
        try:
            body = await request.json()
            target_name = body.get("file_name", "")
            target_content = body.get("content", "")
            if async_raw is None:
                async_raw = body.get("async_mode")
            if body.get("user_id"):
                target_user_id = str(body.get("user_id") or "").strip() or target_user_id
            if body.get("course_id"):
                target_course_id = str(body.get("course_id") or "").strip()
            if body.get("course_title"):
                target_course_title = str(body.get("course_title") or "").strip()
            if body.get("display_name"):
                target_display_name = str(body.get("display_name") or "").strip()
            if not target_language and body.get("language"):
                target_language = str(body.get("language") or "").strip()
            if raw_depth_choice is None and "depth_choice" in body:
                raw_depth_choice = body.get("depth_choice")
            if raw_discipline_override is None and "discipline_override" in body:
                raw_discipline_override = body.get("discipline_override")
            if raw_ingestion_config is None and "ingestion_config" in body:
                raw_ingestion_config = body.get("ingestion_config")
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON or form payload.")

    if not target_name.strip():
        raise HTTPException(status_code=400, detail="File name cannot be empty.")
    if not target_content.strip():
        raise HTTPException(status_code=400, detail="Document content cannot be empty.")

    # Validate file extension if filename provided
    clean_lower_name = target_name.strip().lower()
    supported_extensions = (".md", ".txt", ".pdf", ".pptx", ".ppt", ".docx")
    if clean_lower_name and not any(clean_lower_name.endswith(ext) for ext in supported_extensions):
        raise HTTPException(
            status_code=400,
            detail="Only Markdown (.md) or text (.txt), PDF (.pdf), PowerPoint (.pptx/.ppt), or Word (.docx) files are supported.",
        )

    if len(target_content.encode("utf-8")) > MAX_INGEST_FILE_SIZE:
        raise HTTPException(status_code=413, detail="Document exceeds maximum allowed size of 50MB.")

    if is_demo_active(request.headers):
        upload_quota.check_and_count(
            target_user_id,
            target_name,
            raw_file_bytes if raw_file_bytes is not None else target_content.encode("utf-8"),
        )

    parsed_ingestion_config: Optional[Dict[str, Any]] = None
    if raw_ingestion_config is not None and raw_ingestion_config != "":
        if isinstance(raw_ingestion_config, dict):
            parsed_ingestion_config = dict(raw_ingestion_config)
        elif isinstance(raw_ingestion_config, str):
            try:
                loaded_cfg = json.loads(raw_ingestion_config)
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON in ingestion_config.")
            if not isinstance(loaded_cfg, dict):
                raise HTTPException(status_code=400, detail="ingestion_config must be a JSON object.")
            parsed_ingestion_config = loaded_cfg
        else:
            raise HTTPException(status_code=400, detail="ingestion_config must be a JSON object.")

    norm_depth_choice: Optional[str] = None
    if raw_depth_choice is not None and str(raw_depth_choice).strip() != "":
        norm_depth_choice = str(raw_depth_choice).strip().lower()
        if norm_depth_choice not in _VALID_DEPTH_CHOICES:
            raise HTTPException(status_code=400, detail=f"Invalid depth_choice: {raw_depth_choice}")
    elif parsed_ingestion_config and parsed_ingestion_config.get("depth_choice") is not None:
        cfg_depth = str(parsed_ingestion_config.get("depth_choice") or "").strip().lower()
        if cfg_depth and cfg_depth not in _VALID_DEPTH_CHOICES:
            raise HTTPException(status_code=400, detail=f"Invalid depth_choice in ingestion_config: {cfg_depth}")
        norm_depth_choice = cfg_depth or None

    norm_discipline_override: Optional[str] = None
    if raw_discipline_override is not None and str(raw_discipline_override).strip() != "":
        norm_discipline_override = str(raw_discipline_override).strip().lower()
        if norm_discipline_override not in _VALID_DISCIPLINES:
            raise HTTPException(status_code=400, detail=f"Invalid discipline_override: {raw_discipline_override}")
    elif parsed_ingestion_config and parsed_ingestion_config.get("discipline_override") is not None:
        cfg_disc = str(parsed_ingestion_config.get("discipline_override") or "").strip().lower()
        if cfg_disc and cfg_disc not in _VALID_DISCIPLINES:
            raise HTTPException(status_code=400, detail=f"Invalid discipline_override in ingestion_config: {cfg_disc}")
        norm_discipline_override = cfg_disc or None

    has_stage2_ingest_opts = (norm_depth_choice is not None) or (parsed_ingestion_config is not None)
    if parsed_ingestion_config is None and (norm_depth_choice is not None or norm_discipline_override is not None):
        parsed_ingestion_config = {}
    if parsed_ingestion_config is not None:
        if norm_depth_choice is not None:
            parsed_ingestion_config["depth_choice"] = norm_depth_choice
        if norm_discipline_override is not None:
            parsed_ingestion_config["discipline_override"] = norm_discipline_override
        parsed_ingestion_config["extract_visual_figures"] = True
        parsed_ingestion_config["build_full_dag"] = True

    if isinstance(async_raw, bool):
        is_async_mode = async_raw
    else:
        async_str = ("" if async_raw is None else str(async_raw)).strip().lower()
        if async_str in {"0", "false", "no"}:
            is_async_mode = False
        elif async_str in {"1", "true", "yes"}:
            is_async_mode = True
        else:
            is_async_mode = has_stage2_ingest_opts

    try:
        ingest_req: Optional[IngestDocumentRequest] = None
        _course_meta: Dict[str, str] = {
            "course_id": target_course_id,
            "course_title": target_course_title,
            "display_name": target_display_name or target_name,
        }
        if hasattr(facade, "prepare_ingest_request"):
            try:
                prep_res = _call_with_language(
                    facade.prepare_ingest_request,
                    raw_name=target_name,
                    content=target_content,
                    file_bytes=raw_file_bytes,
                    user_id=target_user_id,
                    course_id=target_course_id,
                    course_title=target_course_title,
                    display_name=target_display_name,
                    depth_choice=norm_depth_choice,
                    discipline_override=norm_discipline_override,
                    ingestion_config=parsed_ingestion_config,
                    language=target_language,
                )
            except TypeError:
                prep_res = facade.prepare_ingest_request(
                    raw_name=target_name,
                    content=target_content,
                    file_bytes=raw_file_bytes,
                    user_id=target_user_id,
                    course_id=target_course_id,
                    course_title=target_course_title,
                    display_name=target_display_name,
                )
            if isinstance(prep_res, tuple) and len(prep_res) == 2:
                ingest_req, _course_meta = prep_res
        if ingest_req is None:
            ingest_req = IngestDocumentRequest(
                file_name=target_name,
                content=target_content,
                file_bytes=raw_file_bytes,
                user_id=target_user_id,
                course_id=target_course_id,
                course_title=target_course_title,
                display_name=target_display_name,
                ingestion_config=parsed_ingestion_config,
                depth_choice=norm_depth_choice,
                discipline_override=norm_discipline_override,
                language=target_language,
            )

        resolved_cid = str(_course_meta.get("course_id") or getattr(ingest_req, "course_id", "") or "").strip()

        if is_async_mode and hasattr(facade, "ingest_fast_start"):
            ws_manager.bind_loop(asyncio.get_running_loop())
            ingestion_svc = getattr(facade, "ingestion", None)
            if ingestion_svc is not None and getattr(ingestion_svc, "progress_callback", None) is None:
                try:
                    ingestion_svc.progress_callback = ws_manager.broadcast_from_thread
                except Exception:
                    pass
            job_info = _call_with_language(facade.ingest_fast_start, ingest_req, language=target_language)
            course_mode, project_state = _resolve_course_stage2_payload(
                facade,
                resolved_cid,
                target_user_id,
                language=target_language,
            )
            resp: Dict[str, Any] = {
                "status": "processing",
                "file_name": ingest_req.file_name,
                "doc_id": ingest_req.file_name,
                "course_id": resolved_cid,
                "course_title": _course_meta.get("course_title", ""),
                "display_name": _course_meta.get("display_name", target_name),
                "ingestion": job_info,
                "message": f"Instant-start ready for {target_name}",
            }
            if course_mode is not None:
                resp["course_mode"] = course_mode
            if project_state is not None:
                resp["project_state"] = project_state
            return resp

        events = list(_call_with_language(facade.ingest, ingest_req, language=target_language))
        errors = [e.message for e in events if e.kind.value == "error"]
        if errors:
            raise HTTPException(status_code=500, detail=f"Ingestion error: {'; '.join(errors)}")

        course_mode, project_state = _resolve_course_stage2_payload(
            facade,
            resolved_cid,
            target_user_id,
            language=target_language,
        )
        resp_sync: Dict[str, Any] = {
            "status": "success",
            "file_name": ingest_req.file_name,
            "doc_id": ingest_req.file_name,
            "course_id": resolved_cid,
            "course_title": _course_meta.get("course_title", ""),
            "display_name": _course_meta.get("display_name", target_name),
            "events_count": len(events),
            "message": f"Successfully ingested {target_name}",
        }
        if course_mode is not None:
            resp_sync["course_mode"] = course_mode
        if project_state is not None:
            resp_sync["project_state"] = project_state
        return resp_sync
    except HTTPException:
        raise
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to ingest document: {str(exc)}")


@router.get("/documents/{file_name}/ingestion-status")
def get_document_ingestion_status(
    file_name: str,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return progressive background ingestion status for a document."""
    try:
        return facade.get_ingestion_status(file_name)
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to check ingestion status: {str(exc)}")


@router.post("/documents/{file_name}/prioritize")
def prioritize_document_section(
    file_name: str,
    payload: PrioritizeSectionPayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Bump a target section to the front of the background ingestion queue."""
    try:
        return facade.prioritize_section(
            file_name=file_name,
            section_name=payload.section,
            wait_seconds=payload.wait_seconds,
        )
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to prioritize section: {str(exc)}")


@router.delete("/documents/{file_name}")
def delete_document(
    file_name: str,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Delete a document from vector and graph stores."""
    if not file_name or not file_name.strip():
        raise HTTPException(status_code=400, detail="File name cannot be empty.")
    try:
        facade.delete_document(file_name)
        return {"status": "success", "file_name": file_name, "message": f"Deleted {file_name}"}
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to delete document: {str(exc)}")


@router.get("/documents/{file_name}/sections")
def get_document_sections(
    file_name: str,
    section: str = "",
    user_id: str = "guest_01",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return real section content, curriculum roadmap, entities, and prerequisites."""
    try:
        sections = facade.get_section_details(user_id=user_id, file_name=file_name, section_name=section)
        return {"file_name": file_name, "sections": sections}
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load sections: {str(exc)}")


@router.post("/documents/{file_name}/simulation")
def generate_section_simulation(
    file_name: str,
    payload: SimulationRequestPayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Generate an interactive HTML5/Canvas parameter sandbox for a section."""
    try:
        clean_focus = payload.focus.strip()
        sim_kwargs: Dict[str, Any] = {
            "user_id": payload.user_id,
            "file_name": file_name,
            "section_name": payload.section,
        }
        if clean_focus:
            sim_kwargs["focus"] = clean_focus
        if payload.language and payload.language.strip():
            sim_kwargs["language"] = payload.language.strip()
        simulation = facade.generate_simulation(**sim_kwargs)
        return {"file_name": file_name, "section": payload.section, "simulation": simulation}
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except OperationFailedError as op_err:
        raise HTTPException(status_code=500, detail=str(op_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to generate simulation: {str(exc)}")


@router.get("/documents/{file_name}/graph")
def get_document_graph(
    file_name: str,
    chapter: Optional[str] = None,
    user_id: str = "guest_01",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return Neo4j knowledge graph nodes and edges with user mastery status."""
    try:
        graph = facade.get_graph(user_id=user_id, file_name=file_name, chapter_name=chapter)
        return {"file_name": file_name, "nodes": graph.nodes, "edges": graph.edges}
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load knowledge graph: {str(exc)}")


@router.post("/documents/{file_name}/concepts/learn")
def mark_document_concepts_learned(
    file_name: str,
    payload: LearnConceptsPayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Mark concepts (e.g. learned externally by the student) as learned in Neo4j."""
    try:
        marked = facade.mark_concepts_learned(payload.user_id, payload.concept_ids)
        progress = facade.get_progress(user_id=payload.user_id, file_name=file_name)
        return {
            "status": "success",
            "marked_concepts": marked,
            "progress": {
                "total": progress.total,
                "learned": progress.learned,
                "percent": progress.percent,
            },
        }
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to update concept mastery: {str(exc)}")


@router.get("/documents/{file_name}/session")
def get_active_lesson_session(
    file_name: str,
    section: str = "",
    user_id: str = "guest_01",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return an active paused Graph-Native Socratic lesson session for resumption."""
    if not file_name or not file_name.strip():
        raise HTTPException(status_code=400, detail="File name cannot be empty.")
    if not section.strip():
        return {"file_name": file_name, "section": "", "active_session": None}
    try:
        raw = facade.get_active_session(user_id=user_id, file_name=file_name, section_name=section)
        active = raw if isinstance(raw, dict) else None
        return {"file_name": file_name, "section": section, "active_session": active}
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load active session: {str(exc)}")


@router.delete("/documents/{file_name}/session")
def clear_active_lesson_session(
    file_name: str,
    section: str,
    user_id: str = "guest_01",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Clear an active paused Graph-Native Socratic lesson session."""
    if not file_name or not file_name.strip():
        raise HTTPException(status_code=400, detail="File name cannot be empty.")
    try:
        facade.clear_active_session(user_id=user_id, file_name=file_name, section_name=section)
        return {"status": "success", "file_name": file_name, "section": section}
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to clear active session: {str(exc)}")


@router.get("/documents/{file_name}/briefing")
def get_document_briefing(
    file_name: str,
    user_id: str = "guest_01",
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Generate a high-level synopsis, key themes, and audio script for a document."""
    try:
        resolved_lang = str(language or "").strip()
        if not resolved_lang and hasattr(facade, "get_user_language"):
            resolved_lang = facade.get_user_language(user_id)
        try:
            briefing = facade.generate_briefing(file_name, language=resolved_lang or "vi")
        except TypeError:
            briefing = facade.generate_briefing(file_name)
        return {
            "file_name": file_name,
            "synopsis": briefing.synopsis,
            "key_themes": briefing.key_themes,
            "podcast_script": briefing.podcast_script,
            "error": briefing.error,
        }
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except OperationFailedError as op_err:
        raise HTTPException(status_code=500, detail=str(op_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to generate briefing: {str(exc)}")


@router.post("/quiz/generate")
def generate_lesson_quiz(
    payload: QuizGeneratePayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Generate diagnostic MCQs for a target document section."""
    try:
        quiz = facade.generate_quiz(
            QuizRequest(
                user_id=payload.user_id,
                target_file=payload.target_file,
                target_section=payload.target_section,
                language=str(payload.language or "").strip(),
            )
        )
        return {"questions": quiz.questions, "error": quiz.error}
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except OperationFailedError as op_err:
        raise HTTPException(status_code=500, detail=str(op_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to generate quiz: {str(exc)}")


@router.post("/quiz/grade")
def grade_lesson_quiz(
    payload: QuizGradePayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Grade submitted quiz answers and return weak concepts + remediation guidance."""
    try:
        grading = facade.grade_quiz(
            GradeQuizRequest(
                user_id=payload.user_id,
                quiz=payload.quiz,
                answers=payload.answers,
                language=str(payload.language or "").strip(),
            )
        )
        return {
            "score": grading.score,
            "correct": grading.correct,
            "total": grading.total,
            "details": grading.details,
            "weak_concepts": grading.weak_concepts,
            "remediation_instruction": grading.remediation_instruction,
            "feedback": grading.feedback,
        }
    except ValidationError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except OperationFailedError as op_err:
        raise HTTPException(status_code=500, detail=str(op_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to grade quiz: {str(exc)}")
