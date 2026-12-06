"""Stage 3 Project Studio REST routes."""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from api.dependencies import get_learning_app
from application.exceptions import ResourceNotFoundError, ValidationError
from application.facade import LearningApplication
from core.extension_contracts import (
    BuildingBlockSourceSurface,
    DeliverableCitation,
    ProjectBuildingBlockKind,
)

router = APIRouter(prefix="/api/project-studio", tags=["project-studio"])

_FORBIDDEN_TUTOR_ACTORS = frozenset({"tutor", "professor", "support", "agent", "assistant"})


class ProjectStudioSyncPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(default="guest_01")
    course_id: str
    chapters: Optional[List[str]] = None
    chapter_name: Optional[str] = None
    learned_concepts: Optional[List[str]] = None
    language: Optional[str] = ""
    actor: Optional[str] = None


class ProjectDraftSavePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(default="guest_01")
    course_id: str
    project_id: str = ""
    milestone_id: str
    deliverable_id: str
    draft_content: str = ""
    citations: List[DeliverableCitation] = Field(default_factory=list)
    language: Optional[str] = ""
    actor: Optional[str] = None


class ProjectDeliverableSubmitPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(default="guest_01")
    course_id: str
    project_id: str = ""
    milestone_id: str
    deliverable_id: str
    draft_content: str
    citations: List[DeliverableCitation] = Field(default_factory=list)
    submitted_uri: Optional[str] = None
    language: Optional[str] = ""
    actor: Optional[str] = None


class PinBuildingBlockPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(default="guest_01")
    course_id: str
    project_id: str = ""
    block_id: Optional[str] = None
    milestone_id: Optional[str] = None
    kind: ProjectBuildingBlockKind = "excerpt"
    title: str
    content: str = ""
    latex: str = ""
    diagram_spec: str = ""
    source_surface: BuildingBlockSourceSurface = "project"
    section_ref: str = ""
    page_number: Optional[int] = Field(default=None, ge=0)
    source_file: str = ""
    language: Optional[str] = ""


def _reject_tutor_actor(actor: Optional[str]) -> None:
    if actor and str(actor).strip().lower() in _FORBIDDEN_TUTOR_ACTORS:
        raise HTTPException(
            status_code=403,
            detail="Anti-Ghostwriting: tutor cannot modify learner drafts or force completion.",
        )


def _resolve_workspace_or_404(
    facade: LearningApplication,
    user_id: str,
    course_id: str,
    project_id: str = "",
    language: str = "",
) -> Dict[str, Any]:
    try:
        res = facade.get_project_studio_workspace(
            user_id=user_id,
            course_id=course_id,
            language=language,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))

    ws = res.get("workspace") if isinstance(res, dict) else None
    clean_pid = str(project_id or "").strip()
    if not isinstance(ws, dict) or (clean_pid and str(ws.get("project_id") or "").strip() != clean_pid):
        raise HTTPException(status_code=404, detail="Project workspace not found.")
    return ws


@router.get("/workspaces")
def get_project_studio_workspaces(
    course_id: str = "",
    user_id: str = "guest_01",
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return Project Studio workspace and course project state for a course."""
    clean_cid = str(course_id or "").strip()
    if not clean_cid:
        raise HTTPException(status_code=400, detail="course_id is required.")
    clean_uid = str(user_id or "guest_01").strip() or "guest_01"
    clean_lang = str(language or "").strip()
    try:
        return facade.get_project_studio_workspace(
            user_id=clean_uid,
            course_id=clean_cid,
            language=clean_lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load project studio workspace: {str(exc)}")


@router.post("/sync")
def sync_project_studio_workspace(
    payload: ProjectStudioSyncPayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Sync Project Studio milestones with course chapters or chapter progress."""
    _reject_tutor_actor(payload.actor)
    clean_cid = str(payload.course_id or "").strip()
    if not clean_cid:
        raise HTTPException(status_code=400, detail="course_id is required.")
    clean_uid = str(payload.user_id or "guest_01").strip() or "guest_01"
    clean_lang = str(payload.language or "").strip()

    try:
        if payload.chapters is not None:
            return facade.sync_project_studio_workspace(
                clean_uid,
                clean_cid,
                chapters=payload.chapters,
                language=clean_lang,
            )
        if (
            payload.chapter_name
            and payload.chapter_name.strip()
            and payload.learned_concepts is not None
            and hasattr(facade, "project_studio_service")
        ):
            facade.get_project_studio_workspace(clean_uid, clean_cid, language=clean_lang)
            eff_lang = (
                facade.resolve_language(clean_uid, clean_lang)
                if hasattr(facade, "resolve_language")
                else clean_lang
            )
            lock_ctx = facade._get_project_sync_lock() if hasattr(facade, "_get_project_sync_lock") else None
            if lock_ctx is not None:
                with lock_ctx:
                    facade.project_studio_service.sync_chapter_progress(
                        clean_uid,
                        clean_cid,
                        payload.chapter_name.strip(),
                        list(payload.learned_concepts),
                        language=eff_lang,
                    )
            else:
                facade.project_studio_service.sync_chapter_progress(
                    clean_uid,
                    clean_cid,
                    payload.chapter_name.strip(),
                    list(payload.learned_concepts),
                    language=eff_lang,
                )
            return facade.get_project_studio_workspace(clean_uid, clean_cid, language=clean_lang)
        return facade.sync_project_studio_workspace(
            clean_uid,
            clean_cid,
            language=clean_lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to sync project studio workspace: {str(exc)}")


@router.put("/draft")
def save_project_studio_draft(
    payload: ProjectDraftSavePayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Autosave learner deliverable draft and citations without forcing completion."""
    _reject_tutor_actor(payload.actor)
    clean_cid = str(payload.course_id or "").strip()
    clean_mid = str(payload.milestone_id or "").strip()
    clean_did = str(payload.deliverable_id or "").strip()
    if not clean_cid or not clean_mid or not clean_did:
        raise HTTPException(
            status_code=400,
            detail="course_id, milestone_id, and deliverable_id are required.",
        )
    clean_uid = str(payload.user_id or "guest_01").strip() or "guest_01"
    clean_pid = str(payload.project_id or "").strip()
    clean_lang = str(payload.language or "").strip()

    try:
        res = facade.save_project_deliverable_draft(
            clean_uid,
            clean_cid,
            clean_mid,
            clean_did,
            draft_content=payload.draft_content,
            citations=[c.model_dump() for c in payload.citations],
            project_id=clean_pid,
            language=clean_lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to save deliverable draft: {str(exc)}")

    ws = res.get("workspace") if isinstance(res, dict) else None
    matched_deliv: Optional[Dict[str, Any]] = None
    if isinstance(ws, dict):
        for ms in ws.get("milestones") or []:
            if isinstance(ms, dict) and str(ms.get("milestone_id") or "").strip() == clean_mid:
                for deliv in ms.get("deliverables") or []:
                    if isinstance(deliv, dict) and str(deliv.get("deliverable_id") or "").strip() == clean_did:
                        matched_deliv = deliv
                        break
                break

    return {
        "status": "success",
        "workspace": ws,
        "project_state": res.get("project_state") if isinstance(res, dict) else None,
        "deliverable": matched_deliv,
        "updated_at_ms": int((matched_deliv or {}).get("updated_at_ms") or 0),
    }


@router.post("/deliverables")
def submit_project_deliverable(
    payload: ProjectDeliverableSubmitPayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Submit a deliverable for 2-stage grounded critique and immutable revision creation."""
    _reject_tutor_actor(payload.actor)
    clean_cid = str(payload.course_id or "").strip()
    clean_mid = str(payload.milestone_id or "").strip()
    clean_did = str(payload.deliverable_id or "").strip()
    if not clean_cid or not clean_mid or not clean_did:
        raise HTTPException(
            status_code=400,
            detail="course_id, milestone_id, and deliverable_id are required.",
        )
    if not str(payload.draft_content or "").strip():
        raise HTTPException(status_code=400, detail="Deliverable draft_content cannot be empty.")

    clean_uid = str(payload.user_id or "guest_01").strip() or "guest_01"
    clean_pid = str(payload.project_id or "").strip()
    clean_lang = str(payload.language or "").strip()

    ws = _resolve_workspace_or_404(
        facade,
        clean_uid,
        clean_cid,
        project_id=clean_pid,
        language=clean_lang,
    )
    matched_ms = next(
        (
            m
            for m in (ws.get("milestones") or [])
            if isinstance(m, dict) and str(m.get("milestone_id") or "").strip() == clean_mid
        ),
        None,
    )
    if matched_ms is None:
        raise HTTPException(status_code=404, detail=f"Milestone not found: {clean_mid}")

    matched_deliv = next(
        (
            d
            for d in (matched_ms.get("deliverables") or [])
            if isinstance(d, dict) and str(d.get("deliverable_id") or "").strip() == clean_did
        ),
        None,
    )
    if matched_deliv is None:
        raise HTTPException(status_code=404, detail=f"Deliverable not found: {clean_did}")

    resolved_pid = str(ws.get("project_id") or clean_pid).strip()
    try:
        res = facade.submit_project_deliverable(
            clean_uid,
            clean_cid,
            resolved_pid,
            clean_mid,
            {
                "deliverable_id": clean_did,
                "title": str(matched_deliv.get("title") or "Deliverable"),
                "draft_content": payload.draft_content,
                "citations": [c.model_dump() for c in payload.citations],
                "submitted_uri": payload.submitted_uri,
            },
            language=clean_lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to submit project deliverable: {str(exc)}")

    return {"status": "success", **(res if isinstance(res, dict) else {})}


@router.post("/building-blocks")
def pin_project_building_block(
    payload: PinBuildingBlockPayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Pin a formula, diagram, excerpt, note, or figure into the Unlocked Building Blocks Tray."""
    clean_cid = str(payload.course_id or "").strip()
    if not clean_cid:
        raise HTTPException(status_code=400, detail="course_id is required.")
    if not str(payload.title or "").strip():
        raise HTTPException(status_code=400, detail="Building block title cannot be empty.")
    if (
        not str(payload.content or "").strip()
        and not str(payload.latex or "").strip()
        and not str(payload.diagram_spec or "").strip()
    ):
        raise HTTPException(status_code=400, detail="Building block content cannot be empty.")

    clean_uid = str(payload.user_id or "guest_01").strip() or "guest_01"
    clean_pid = str(payload.project_id or "").strip()
    clean_lang = str(payload.language or "").strip()

    ws = _resolve_workspace_or_404(
        facade,
        clean_uid,
        clean_cid,
        project_id=clean_pid,
        language=clean_lang,
    )
    clean_mid: Optional[str] = None
    if payload.milestone_id is not None:
        clean_mid = str(payload.milestone_id).strip()
        if not clean_mid:
            raise HTTPException(status_code=400, detail="milestone_id cannot be empty.")
        if not any(
            isinstance(m, dict) and str(m.get("milestone_id") or "").strip() == clean_mid
            for m in (ws.get("milestones") or [])
        ):
            raise HTTPException(status_code=404, detail=f"Milestone not found: {clean_mid}")

    gen_id = str(payload.block_id or "").strip() or f"blk_{uuid.uuid4().hex[:8]}"
    block_payload: Dict[str, Any] = {
        "block_id": gen_id,
        "milestone_id": clean_mid,
        "kind": payload.kind,
        "title": payload.title.strip(),
        "content": payload.content,
        "latex": payload.latex,
        "diagram_spec": payload.diagram_spec,
        "source_surface": payload.source_surface,
        "section_ref": payload.section_ref,
        "page_number": payload.page_number,
        "source_file": payload.source_file,
    }
    try:
        res = facade.pin_project_building_block(
            clean_uid,
            clean_cid,
            block_payload,
            project_id=clean_pid,
            language=clean_lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to pin project building block: {str(exc)}")

    out_ws = res.get("workspace") if isinstance(res, dict) else None
    blocks = (out_ws.get("building_blocks") or []) if isinstance(out_ws, dict) else []
    matched_block = next(
        (b for b in blocks if isinstance(b, dict) and str(b.get("block_id") or "").strip() == gen_id),
        None,
    )
    if matched_block is None:
        low_title = payload.title.strip().lower()
        clean_content = payload.content.strip()
        clean_latex = payload.latex.strip()
        matched_block = next(
            (
                b
                for b in blocks
                if isinstance(b, dict)
                and b.get("kind") == payload.kind
                and str(b.get("title") or "").strip().lower() == low_title
                and str(b.get("content") or "").strip() == clean_content
                and str(b.get("latex") or "").strip() == clean_latex
            ),
            blocks[-1] if blocks else None,
        )

    return {
        "status": "success",
        "block": matched_block,
        "workspace": out_ws,
        "project_state": res.get("project_state") if isinstance(res, dict) else None,
    }


@router.delete("/building-blocks/{block_id}")
def delete_project_building_block(
    block_id: str,
    course_id: str = "",
    user_id: str = "guest_01",
    project_id: str = "",
    language: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Remove a pinned building block from the Project Studio tray."""
    clean_cid = str(course_id or "").strip()
    clean_bid = str(block_id or "").strip()
    if not clean_cid or not clean_bid:
        raise HTTPException(status_code=400, detail="course_id and block_id are required.")

    clean_uid = str(user_id or "guest_01").strip() or "guest_01"
    clean_pid = str(project_id or "").strip()
    clean_lang = str(language or "").strip()

    ws = _resolve_workspace_or_404(
        facade,
        clean_uid,
        clean_cid,
        project_id=clean_pid,
        language=clean_lang,
    )
    if not any(
        isinstance(b, dict) and str(b.get("block_id") or "").strip() == clean_bid
        for b in (ws.get("building_blocks") or [])
    ):
        raise HTTPException(status_code=404, detail=f"Building block not found: {clean_bid}")

    try:
        res = facade.unpin_project_building_block(
            clean_uid,
            clean_cid,
            clean_bid,
            project_id=clean_pid,
            language=clean_lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to delete project building block: {str(exc)}")

    return {
        "status": "success",
        "deleted_block_id": clean_bid,
        "workspace": res.get("workspace") if isinstance(res, dict) else None,
        "project_state": res.get("project_state") if isinstance(res, dict) else None,
    }


@router.get("/export")
def export_project_portfolio(
    course_id: str = "",
    project_id: str = "",
    user_id: str = "guest_01",
    language: str = "",
    format: str = "json",
    facade: LearningApplication = Depends(get_learning_app),
) -> Any:
    """Export the Project Studio workspace as a clean academic Markdown portfolio."""
    clean_cid = str(course_id or "").strip()
    if not clean_cid:
        raise HTTPException(status_code=400, detail="course_id is required.")

    clean_uid = str(user_id or "guest_01").strip() or "guest_01"
    clean_pid = str(project_id or "").strip()
    clean_lang = str(language or "").strip()
    try:
        res = facade.export_project_portfolio_markdown(
            clean_uid,
            clean_cid,
            project_id=clean_pid,
            language=clean_lang,
        )
    except ResourceNotFoundError as not_found:
        raise HTTPException(status_code=404, detail=str(not_found))
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to export project portfolio: {str(exc)}")

    if str(format or "").strip().lower() in {"md", "markdown"}:
        filename = str((res or {}).get("filename") or "project_portfolio.md")
        markdown = str((res or {}).get("markdown") or "")
        return Response(
            content=markdown,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return {"status": "success", **(res if isinstance(res, dict) else {})}
