from typing import Any, Dict, List

from agents.base import BaseAgent
from core.schemas import AgentTask, BlackboardState, CriticReport
from runtime.protocols import (
    parse_json_object,
    summarize_board_state_for_prompt,
    validate_and_repair_katex,
    wrap_bare_latex_in_prose,
)


class CriticAgent(BaseAgent):
    """3-mode verifier agent for KaTeX/board repair, grounding, prerequisite bridging, and failure recovery."""

    name = "critic"
    role = "Critic and Verifier"
    goal = "Verify agent outputs against context, graph constraints, and pedagogical quality."

    @staticmethod
    def _repair_board_state_in_place(blackboard: BlackboardState) -> List[str]:
        bs = blackboard.artifacts.get("board_state")
        if not isinstance(bs, dict):
            return []
        repairs: List[str] = []
        for sh in bs.get("sheets") or []:
            if not isinstance(sh, dict):
                continue
            for it in sh.get("items") or []:
                if not isinstance(it, dict):
                    continue
                for tex_key in ("latex", "prompt_latex"):
                    val = str(it.get(tex_key) or "")
                    if val:
                        fixed, issues = validate_and_repair_katex(val)
                        if fixed != val:
                            it[tex_key] = fixed
                            repairs.append(f"{it.get('id', '?')}.{tex_key}: {', '.join(issues) or 'healed'}")
                for prose_key in ("narration", "text", "markdown", "note", "reason"):
                    pval = str(it.get(prose_key) or "")
                    if pval:
                        fixed_p = wrap_bare_latex_in_prose(pval)
                        if fixed_p != pval:
                            it[prose_key] = fixed_p
                            repairs.append(f"{it.get('id', '?')}.{prose_key}: healed bare LaTeX")
        return repairs

    def run(self, task: AgentTask, blackboard: BlackboardState):
        self._repair_board_state_in_place(blackboard)
        latest = blackboard.agent_messages[-1] if blackboard.agent_messages else None

        if latest is None:
            report = CriticReport(
                status="fail",
                action="retry",
                issues=["No agent message available for review."],
                revised_instruction="Retry generating the specialist lesson clearly.",
                confidence=1.0,
            )
        elif not latest.content.strip():
            report = CriticReport(
                status="fail",
                action="retry",
                reviewed_agent=latest.agent_name,
                issues=["Reviewed output is empty."],
                revised_instruction="Retry generating the response with concrete instructional content.",
                confidence=1.0,
            )
        elif (
            ("failed" in latest.content.lower() and ("agent" in latest.content.lower() or "persistence" in latest.content.lower()))
            or latest.metadata.get("error")
            or latest.metadata.get("success") is False
        ):
            error_desc = latest.metadata.get("error") or latest.content
            report = CriticReport(
                status="fail",
                action="retry",
                reviewed_agent=latest.agent_name,
                issues=[f"Agent execution failed: {error_desc}"],
                revised_instruction=f"Re-run task after execution failure: {error_desc}",
                confidence=1.0,
            )
        elif latest.needs_revision:
            is_replace = (
                latest.metadata.get("hallucination") is True
                or latest.metadata.get("revision_action") == "replace"
            )
            action = "replace" if is_replace else "supplement"
            default_inst = (
                "Rewrite the explanation strictly grounded in MACRO CONTEXT without unsupported claims."
                if is_replace
                else "Write a concise 3-5 sentence '💡 Bổ trợ & Bắc cầu kiến thức' block addressing the missing point."
            )
            report = CriticReport(
                status="needs_revision",
                action=action,
                reviewed_agent=latest.agent_name,
                issues=list(latest.metadata.get("issues") or ["Specialist output flagged for revision."]),
                revised_instruction=latest.metadata.get("revised_instruction") or default_inst,
                confidence=0.9,
            )
        else:
            report = self._check_prerequisites_and_grounding(latest, blackboard)

        blackboard.critic_reports.append(report)
        return self._build_result(
            task,
            f"Critic status for {report.reviewed_agent or 'unknown'}: {report.status} ({report.action})",
            confidence=report.confidence,
            needs_revision=report.status != "pass",
            metadata={"critic_report": report.model_dump()},
        )

    def _check_prerequisites_and_grounding(
        self,
        latest: Any,
        blackboard: BlackboardState,
    ) -> CriticReport:
        prereq_mode = blackboard.artifacts.get("prerequisite_mode", "auto")
        unlearned = (blackboard.graph_context or {}).get("unlearned", [])

        if latest.agent_name in {"professor", "concept"} and prereq_mode != "skip" and unlearned:
            lower_text = latest.content.lower()
            missing = [str(c) for c in unlearned if str(c).lower() not in lower_text]
            if missing:
                target_label = blackboard.target_section or blackboard.lesson_goal
                missing_str = ", ".join(missing)
                return CriticReport(
                    status="needs_revision",
                    action="supplement",
                    reviewed_agent=latest.agent_name,
                    issues=[f"Missing prerequisite bridge for: {missing_str}"],
                    revised_instruction=(
                        f"Open with a concise 3-5 sentence conceptual bridge explaining {missing_str} and connecting it to {target_label}. "
                        "Whenever an equation, tensor shape, step transformation, or visual intuition "
                        "(write_eq, transform_eq, plot_math, vector_space, diagram_flow, matrix_op, trace_step) clarifies these prerequisites, "
                        'emit ONE [[BOARD_START:{"title":"..."}]] ... [[BOARD_END:{"takeaway":"..."}]] envelope with 1-2 [[STEP:{...}]] items '
                        '(using fresh "id":"supp_..." identifiers) and 1-2 concise spoken sentences directly beneath each step.'
                    ),
                    confidence=0.85,
                )

        if (
            self.llm_service is not None
            and blackboard.macro_context
            and latest.agent_name in {"professor", "concept", "math", "formula", "algorithm", "example"}
        ):
            llm_report = self._llm_verify(latest, blackboard)
            if llm_report is not None:
                return llm_report

        return CriticReport(
            status="pass",
            action="none",
            reviewed_agent=latest.agent_name,
            issues=[],
            confidence=0.85,
        )

    def _llm_verify(self, latest: Any, blackboard: BlackboardState) -> CriticReport | None:
        board_summary = summarize_board_state_for_prompt(blackboard.artifacts.get("board_state"))[:1800]
        board_block = f"\n[CURRENT CHALKBOARD STEPS]:\n{board_summary}\n" if board_summary else ""
        system_prompt = (
            "You are a strict pedagogical verifier. Compare both the specialist draft and current chalkboard formulas against [MACRO CONTEXT]. "
            "Output ONLY valid JSON: "
            '{"status": "pass|needs_revision", "action": "none|supplement|replace", "issues": [], "revised_instruction": ""}\n'
            "Rules:\n"
            "- Use status='pass', action='none' if accurate and helpful.\n"
            "- Use status='needs_revision', action='supplement' ONLY if [SPECIALIST DRAFT] + [CURRENT CHALKBOARD STEPS] omit an important formula, intermediate derivation step, symbol/dimension breakdown, concrete micro-example, or prerequisite bridge from [MACRO CONTEXT]. "
            "When choosing 'supplement', write an explicit revised_instruction naming the exact missing formula/derivation/visual step to draw on the Chalkboard "
            "(write_eq, transform_eq, plot_math, vector_space, diagram_flow, matrix_op, trace_step) alongside the concise conceptual bridge.\n"
            "- Use status='needs_revision', action='replace' ONLY if the draft or chalkboard formula contains a clear factual/mathematical error contradicting MACRO CONTEXT."
        )
        human_prompt = (
            f"[TARGET SECTION]: {blackboard.target_section}\n"
            f"[UNLEARNED PREREQUISITES]: {(blackboard.graph_context or {}).get('unlearned', [])}\n"
            f"[MACRO CONTEXT]:\n{blackboard.macro_context[:2500]}\n"
            f"{board_block}\n"
            f"[SPECIALIST DRAFT ({latest.agent_name})]:\n{latest.content[:2500]}"
        )
        try:
            raw = self._llm_invoke_text(system_prompt, human_prompt)
            data: Dict[str, Any] = parse_json_object(raw)
            status = data.get("status", "pass")
            if status not in {"pass", "needs_revision"}:
                return None
            action = data.get("action", "none")
            if status == "pass":
                action = "none"
            elif action not in {"supplement", "replace"}:
                action = "supplement"
            return CriticReport(
                status=status,
                action=action,
                reviewed_agent=latest.agent_name,
                issues=[str(i) for i in (data.get("issues") or [])],
                revised_instruction=data.get("revised_instruction") or None,
                confidence=0.85,
            )
        except Exception:
            return None
