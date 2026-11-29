"""Document library and ingestion routes."""

import asyncio
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from api.dependencies import get_learning_app
from api.routes.ws import manager as ws_manager
from application.contracts import (
    GradeQuizRequest,
    IngestDocumentRequest,
    QuizRequest,
)
from application.exceptions import OperationFailedError, ResourceNotFoundError, ValidationError
from application.facade import LearningApplication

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


@router.get("/documents")
def list_documents(
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return all available documents and their curriculum structure."""
    try:
        raw_docs = facade.list_documents()
        documents: List[Dict[str, Any]] = []

        for doc in raw_docs:
            toc = {}
            try:
                curriculum = facade.get_curriculum(doc.file_name)
                toc = curriculum.table_of_contents
            except Exception:
                toc = {}

            documents.append({
                "file_name": doc.file_name,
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

    raw_file_bytes: bytes | None = None
    if "multipart/form-data" in content_type:
        form = await request.form()
        if async_raw is None:
            async_raw = form.get("async_mode")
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

    is_async_mode = str(async_raw or "").strip().lower() in {"1", "true", "yes"}
    try:
        ingest_req = IngestDocumentRequest(file_name=target_name, content=target_content, file_bytes=raw_file_bytes)
        if is_async_mode and hasattr(facade, "ingest_fast_start"):
            ws_manager.bind_loop(asyncio.get_running_loop())
            ingestion_svc = getattr(facade, "ingestion", None)
            if ingestion_svc is not None and getattr(ingestion_svc, "progress_callback", None) is None:
                try:
                    ingestion_svc.progress_callback = ws_manager.broadcast_from_thread
                except Exception:
                    pass
            job_info = facade.ingest_fast_start(ingest_req)
            return {
                "status": "processing",
                "file_name": target_name,
                "ingestion": job_info,
                "message": f"Instant-start ready for {target_name}",
            }

        events = list(facade.ingest(ingest_req))
        errors = [e.message for e in events if e.kind.value == "error"]
        if errors:
            raise HTTPException(status_code=500, detail=f"Ingestion error: {'; '.join(errors)}")

        return {
            "status": "success",
            "file_name": target_name,
            "events_count": len(events),
            "message": f"Successfully ingested {target_name}",
        }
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
