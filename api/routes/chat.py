"""Chat and Socratic Q&A route."""

from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.dependencies import get_learning_app
from application.contracts import QuestionRequest
from application.exceptions import InvalidModeError, ValidationError
from application.facade import LearningApplication

router = APIRouter(prefix="/api", tags=["chat"])


class ChatPayload(BaseModel):
    query: str = Field(..., description="The user's question or prompt")
    user_id: str = Field(default="guest_01", description="User or session identifier")
    mode: str = Field(default="AUTO_QA", description="QA mode: AUTO_QA, GLOBAL_QA, LOCAL_QA, or LEARNING")
    target_file: Optional[str] = Field(default="", description="Target source document if relevant")
    target_section: Optional[str] = Field(default="", description="Target curriculum section if relevant")
    course_id: Optional[str] = Field(default="", description="Optional Course Workspace identifier")
    annotated_image_b64: Optional[str] = Field(default="", description="Optional annotated figure snapshot PNG/data URL")
    figure_id: Optional[str] = Field(default="", description="Optional active figure ID referenced by the learner")
    widget_state: Dict[str, Any] = Field(default_factory=dict, description="Optional live simulation parameter values")
    board_context: Dict[str, Any] = Field(default_factory=dict, description="Optional live chalkboard scratchpad JSON state")
    focused_element_id: Optional[str] = Field(default="", description="Optional board element ID clicked by learner")
    language: Optional[str] = Field(default="", description="Optional UI/tutor language ('vi' | 'en')")
    playhead_commit: Dict[str, Any] = Field(default_factory=dict, description="Optional client playhead prefix commit on mid-step barge-in")
    workspace_telemetry: Optional[Dict[str, Any]] = Field(default=None, description="Optional live UI workspace telemetry snapshot")


@router.post("/chat")
def chat(
    payload: ChatPayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Process user prompt and return Socratic answer with grounding metadata."""
    if not payload.query or not payload.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty.")

    try:
        request = QuestionRequest(
            user_id=payload.user_id,
            query=payload.query.strip(),
            mode=payload.mode,
            target_file=payload.target_file or "",
            target_section=payload.target_section or "",
            course_id=str(payload.course_id or "").strip(),
            annotated_image_b64=payload.annotated_image_b64 or "",
            figure_id=payload.figure_id or "",
            widget_state=dict(payload.widget_state or {}),
            board_context=dict(payload.board_context or {}),
            focused_element_id=payload.focused_element_id or "",
            language=str(payload.language or "").strip(),
            playhead_commit=dict(payload.playhead_commit or {}),
            workspace_telemetry=dict(payload.workspace_telemetry or {}),
        )
        answer = facade.ask(request)

        return {
            "content": answer.content,
            "metadata": answer.metadata,
        }
    except (ValueError, ValidationError, InvalidModeError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"QA failed: {str(exc)}")


@router.get("/chat/history")
def get_chat_history(
    user_id: str = "guest_01",
    target_file: str = "",
    target_section: str = "",
    course_id: str = "",
    limit: int = 50,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return persisted cross-day chat and lecture turns scoped by document/course/section."""
    try:
        safe_limit = max(1, min(int(limit), 200))
        turns = facade.get_chat_history(
            user_id=user_id.strip() or "guest_01",
            file_name=target_file.strip(),
            section_name=target_section.strip(),
            course_id=course_id.strip(),
            limit=safe_limit,
        )
        return {
            "turns": [
                {
                    "id": t.id,
                    "query": t.query,
                    "answer": t.answer,
                    "summary": t.summary,
                    "file": t.file,
                    "section": t.section,
                    "timestamp": t.timestamp,
                    "is_lecture": t.is_lecture,
                }
                for t in turns
            ]
        }
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load chat history: {str(exc)}")


@router.delete("/chat/history")
def delete_chat_history(
    user_id: str = "guest_01",
    target_file: str = "",
    target_section: str = "",
    course_id: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Delete chat turns for a section/course/document from Neo4j + Qdrant while keeping mastery, FSRS, and whiteboard."""
    clean_uid = user_id.strip() or "guest_01"
    clean_file = target_file.strip()
    clean_sec = target_section.strip()
    clean_cid = course_id.strip()
    try:
        deleted_turns = facade.clear_chat_history(
            user_id=clean_uid,
            file_name=clean_file,
            section_name=clean_sec,
            course_id=clean_cid,
        )
        try:
            from api.routes.ws import _PROACTIVE_CACHE
            scoped_files = {clean_file}
            if clean_cid and hasattr(facade, "graph_store") and hasattr(facade.graph_store, "get_course_doc_ids"):
                scoped_files.update(facade.graph_store.get_course_doc_ids(clean_cid) or [])
                scoped_files.add(f"course::{clean_cid}")
            for key in [
                k for k in list(_PROACTIVE_CACHE.keys())
                if k[0] == clean_uid and (k[1] in scoped_files or (not clean_file and not clean_cid and k[1] == "")) and (not clean_sec or k[2] == clean_sec)
            ]:
                _PROACTIVE_CACHE.pop(key, None)
        except Exception:
            pass
        return {"status": "success", "deleted_turns": deleted_turns}
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to clear chat history: {str(exc)}")
