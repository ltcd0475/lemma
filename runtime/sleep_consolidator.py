"""In-process Sleep-Time Compute Worker for Omni-Tutor v2.0.

Runs debounced background memory consolidation inside FastAPI without Redis/Celery:
1. Updates LearnerCognitiveProfile on (:User) in Neo4j.
2. Pre-computes personalized AnticipatoryBridgeNote for the next sequential TOC section (0ms next load).
3. Prunes self-loops and 2-cycles on Neo4j PREREQUISITE_OF edges.
"""

from collections import OrderedDict
import json
import threading
from typing import Any, Dict, List, Optional, Tuple

from core.evidence_guard import sanitize_profile_update
from runtime.protocols import clean_think_tags, coerce_text_content, parse_json_object


class SleepTimeConsolidator:
    """Lightweight debounced background consolidator triggered on completion, disconnect, or >=90s idle."""

    def __init__(
        self,
        *,
        graph_db: Any = None,
        vector_db: Any = None,
        llm_service: Any = None,
        debounce_seconds: float = 1.5,
    ) -> None:
        self.graph_db = graph_db
        self.vector_db = vector_db
        self.llm_service = llm_service
        self.debounce_seconds = max(0.05, float(debounce_seconds))
        self._lock = threading.Lock()
        self._timers: Dict[Tuple[str, str], threading.Timer] = {}
        self.completed_runs: List[Dict[str, Any]] = []

    def schedule(
        self,
        *,
        user_id: str,
        target_file: str,
        current_section: str = "",
        reason: str = "idle",
    ) -> None:
        """Schedule debounced sleep-time consolidation for (user_id, target_file)."""
        if not user_id or not target_file:
            return
        key = (user_id, target_file)

        def _run() -> None:
            with self._lock:
                self._timers.pop(key, None)
            try:
                self.consolidate_now(
                    user_id=user_id,
                    target_file=target_file,
                    current_section=current_section,
                    reason=reason,
                )
            except Exception as exc:
                print(f"[SleepTimeConsolidator] Background error ({reason}): {exc}")

        with self._lock:
            existing = self._timers.pop(key, None)
            if existing is not None:
                existing.cancel()
            timer = threading.Timer(self.debounce_seconds, _run)
            timer.daemon = True
            self._timers[key] = timer
            timer.start()

    def cancel_pending(self) -> None:
        with self._lock:
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()

    def cancel_user_timers(self, user_id: str) -> None:
        """Cancel and drop any queued sleep-time consolidation timers for a single user."""
        clean_uid = str(user_id or "").strip()
        if not clean_uid:
            return
        with self._lock:
            for key in [k for k in list(self._timers.keys()) if k[0] == clean_uid]:
                timer = self._timers.pop(key, None)
                if timer is not None:
                    timer.cancel()

    def _get_ordered_sections(self, target_file: str) -> List[str]:
        sections: List[str] = []
        if self.graph_db is not None and hasattr(self.graph_db, "get_table_of_contents"):
            try:
                toc = self.graph_db.get_table_of_contents(target_file) or {}
                if isinstance(toc, dict):
                    for sec_list in toc.values():
                        if isinstance(sec_list, list):
                            sections.extend(str(s).strip() for s in sec_list if str(s).strip())
            except Exception:
                pass
        if not sections and self.vector_db is not None and hasattr(self.vector_db, "get_section_exact"):
            try:
                rows = self.vector_db.get_section_exact(target_file, "") or []
                anchors = [
                    r for r in rows
                    if isinstance(r, dict) and (r.get("metadata") or {}).get("type", "section_anchor") != "curriculum_group"
                ]
                anchors.sort(key=lambda r: int((r.get("metadata") or {}).get("seq_id", 0) or 0))
                sections = [
                    str((r.get("metadata") or {}).get("section") or "").strip()
                    for r in anchors
                    if str((r.get("metadata") or {}).get("section") or "").strip()
                ]
            except Exception:
                pass
        return list(OrderedDict.fromkeys(sections))

    def _resolve_next_section(self, target_file: str, current_section: str) -> str:
        ordered = self._get_ordered_sections(target_file)
        if not ordered:
            return ""
        if current_section and current_section in ordered:
            idx = ordered.index(current_section)
            if idx + 1 < len(ordered):
                return ordered[idx + 1]
            return ""
        return ordered[0] if ordered[0] != current_section else (ordered[1] if len(ordered) > 1 else "")

    def _update_learner_profile(self, *, user_id: str, target_file: str, reason: str) -> Dict[str, Any]:
        history: List[Dict[str, Any]] = []
        recall: Dict[str, Any] = {"misconceptions": []}
        prev_profile: Dict[str, Any] = {}

        if self.graph_db is not None:
            try:
                history = list(self.graph_db.get_recent_history(user_id, limit=8) or [])
            except Exception:
                history = []
            if hasattr(self.graph_db, "get_cross_chapter_recall"):
                try:
                    recall = self.graph_db.get_cross_chapter_recall(user_id, [], file_name=target_file) or {}
                except Exception:
                    recall = {"misconceptions": []}
            if hasattr(self.graph_db, "get_learner_profile"):
                try:
                    prev_profile = self.graph_db.get_learner_profile(user_id) or {}
                except Exception:
                    prev_profile = {}

        misconceptions = [
            f"{m.get('concept', '')}: {m.get('detail', '')}".strip(": ")
            for m in (recall.get("misconceptions") or [])
            if isinstance(m, dict) and (m.get("concept") or m.get("detail"))
        ]

        profile_lang = "vi"
        if self.graph_db is not None and hasattr(self.graph_db, "get_user_language"):
            try:
                profile_lang = str(self.graph_db.get_user_language(user_id) or "vi").strip().lower()
            except Exception:
                profile_lang = "vi"
        is_en = profile_lang.startswith("en")

        learner_queries = [str(t.get("query") or "") for t in history if str(t.get("query") or "").strip()]
        chat_llm = getattr(self.llm_service, "chat_llm", None) if self.llm_service is not None else None
        if chat_llm is not None and callable(getattr(chat_llm, "invoke", None)) and (history or misconceptions):
            try:
                summary_spec = "1 concise English sentence" if is_en else "1 concise Vietnamese sentence"
                prompt = (
                    "Update LearnerCognitiveProfile from study telemetry.\n"
                    f"Previous profile: {json.dumps(prev_profile, ensure_ascii=False)[:400]}\n"
                    f"Recent turns: {json.dumps(history[-5:], ensure_ascii=False)[:1000]}\n"
                    f"Active misconceptions: {json.dumps(misconceptions, ensure_ascii=False)[:500]}\n"
                    'Return strictly valid JSON: {"learning_style":"intuitive|formal|balanced","style_evidence_quote":"exact verbatim quote from a learner query justifying any learning_style change, or empty string","recurring_misconceptions":[{"detail":"...","evidence_quote":"exact verbatim quote or active misconception match"}],"strengths":["..."],"summary":"' + summary_spec + '"}'
                )
                raw = chat_llm.invoke(prompt)
                parsed = parse_json_object(clean_think_tags(coerce_text_content(raw)))
                sanitized = sanitize_profile_update(
                    parsed=parsed,
                    prev_profile=prev_profile,
                    learner_queries=learner_queries,
                    active_misconceptions=misconceptions,
                )
                profile = {
                    **sanitized,
                    "updated_reason": reason,
                }
                if self.graph_db is not None and hasattr(self.graph_db, "save_learner_profile"):
                    self.graph_db.save_learner_profile(user_id, profile)
                return profile
            except Exception:
                pass

        # Deterministic offline profile update
        style = prev_profile.get("learning_style") or "balanced"
        joined_q = " ".join(str(t.get("query") or "") for t in history).lower()
        if any(k in joined_q for k in ("ví dụ", "trực quan", "example", "visual")):
            style = "intuitive_visual"
        elif any(k in joined_q for k in ("chứng minh", "đạo hàm", "proof", "rigor")):
            style = "formal_mathematical"

        summary_text = (
            (
                f"Preferred style: {style}. "
                + (
                    f"Focus to reinforce: {', '.join(misconceptions[:2])}."
                    if misconceptions
                    else "Steady learning progression."
                )
            )
            if is_en
            else (
                f"Phong cách ưa chuộng: {style}. "
                + (
                    f"Điểm cần củng cố: {', '.join(misconceptions[:2])}."
                    if misconceptions
                    else "Tiến độ tiếp thu ổn định."
                )
            )
        )
        profile = {
            "learning_style": style,
            "recurring_misconceptions": misconceptions[:5],
            "strengths": list(prev_profile.get("strengths") or []),
            "summary": summary_text,
            "updated_reason": reason,
        }
        if self.graph_db is not None and hasattr(self.graph_db, "save_learner_profile"):
            self.graph_db.save_learner_profile(user_id, profile)
        return profile

    def _precompute_next_bridge(
        self,
        *,
        user_id: str,
        target_file: str,
        current_section: str,
        profile: Dict[str, Any],
        reason: str,
    ) -> Optional[Dict[str, Any]]:
        next_section = self._resolve_next_section(target_file, current_section)
        if not next_section:
            return None

        handover: Optional[Dict[str, Any]] = None
        if self.graph_db is not None and hasattr(self.graph_db, "get_latest_section_handover"):
            try:
                handover = self.graph_db.get_latest_section_handover(
                    user_id, target_file, exclude_section=next_section
                )
            except Exception:
                handover = None

        next_snippet = ""
        if self.vector_db is not None and hasattr(self.vector_db, "get_section_exact"):
            try:
                recs = self.vector_db.get_section_exact(target_file, next_section) or []
                anchor = next(
                    (
                        r for r in recs
                        if isinstance(r, dict) and (r.get("metadata") or {}).get("type", "section_anchor") != "curriculum_group"
                    ),
                    None,
                )
                if anchor:
                    next_snippet = str(anchor.get("page_content") or "")[:900]
            except Exception:
                pass

        profile_lang = "vi"
        if self.graph_db is not None and hasattr(self.graph_db, "get_user_language"):
            try:
                profile_lang = str(self.graph_db.get_user_language(user_id) or "vi").strip().lower()
            except Exception:
                profile_lang = "vi"
        is_en = profile_lang.startswith("en")

        note_text = ""
        chat_llm = getattr(self.llm_service, "chat_llm", None) if self.llm_service is not None else None
        if chat_llm is not None and callable(getattr(chat_llm, "invoke", None)):
            try:
                target_lang = "English" if is_en else "Vietnamese"
                prompt = (
                    f"Write ONE 2-sentence {target_lang} anticipatory bridge opener preparing the student for the next lesson section.\n"
                    f"Completed section: {current_section or 'previous section'}\n"
                    f"Next section: {next_section}\n"
                    f"Learner profile: {json.dumps(profile, ensure_ascii=False)[:400]}\n"
                    f"Latest handover: {json.dumps(handover or {}, ensure_ascii=False)[:500]}\n"
                    f"Next section preview: {next_snippet[:600]}\n"
                    f"Output plain {target_lang} text (no JSON)."
                )
                raw = chat_llm.invoke(prompt)
                note_text = clean_think_tags(coerce_text_content(raw)).strip()
            except Exception:
                note_text = ""

        if not note_text:
            weak_pts = profile.get("recurring_misconceptions") or []
            if is_en:
                weak_clause = f" Note: reinforce ({weak_pts[0]}) before diving deeper." if weak_pts else ""
                from_clause = f'from "{current_section}" ' if current_section else ""
                note_text = (
                    f'Bridging {from_clause}to "{next_section}": directly connect the core takeaway you just mastered to the next topic.{weak_clause}'
                )
            else:
                weak_clause = f" Lưu ý củng cố lại điểm dễ nhầm ({weak_pts[0]}) trước khi đi sâu." if weak_pts else ""
                from_clause = f'từ "{current_section}" ' if current_section else ""
                note_text = (
                    f'Bắc cầu {from_clause}sang "{next_section}": kết nối trực tiếp ý cốt lõi vừa học vào chủ đề mới.{weak_clause}'
                )

        bridge_payload = {
            "from_section": current_section,
            "target_section": next_section,
            "bridge_note": note_text[:600],
            "reason": reason,
        }
        if self.graph_db is not None and hasattr(self.graph_db, "save_anticipatory_bridge"):
            self.graph_db.save_anticipatory_bridge(user_id, target_file, next_section, bridge_payload)
        return bridge_payload

    def consolidate_now(
        self,
        *,
        user_id: str,
        target_file: str,
        current_section: str = "",
        reason: str = "manual",
    ) -> Dict[str, Any]:
        """Synchronously run all 3 sleep-time consolidation jobs and return summary telemetry."""
        profile = self._update_learner_profile(user_id=user_id, target_file=target_file, reason=reason)
        bridge = self._precompute_next_bridge(
            user_id=user_id,
            target_file=target_file,
            current_section=current_section,
            profile=profile,
            reason=reason,
        )
        pruned_cycles = 0
        if self.graph_db is not None and hasattr(self.graph_db, "prune_prerequisite_cycles"):
            try:
                pruned_cycles = int(self.graph_db.prune_prerequisite_cycles(target_file) or 0)
            except Exception as exc:
                print(f"[SleepTimeConsolidator] Cycle pruning error: {exc}")

        result = {
            "user_id": user_id,
            "target_file": target_file,
            "current_section": current_section,
            "reason": reason,
            "profile": profile,
            "anticipatory_bridge": bridge,
            "pruned_cycles": pruned_cycles,
        }
        self.completed_runs.append(result)
        return result
