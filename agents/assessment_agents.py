import json
import uuid
from typing import Any, Dict, List

from core.schemas import (
    AgentTask,
    BlackboardState,
    GradingResult,
    QuizPayload,
    QuizQuestion,
    RemediationPlan,
)
from agents.base import BaseAgent
from core.i18n import normalize_lang, tr
from core.visual_practice import resolve_visual_exercise_source
from runtime.protocols import parse_json_object


class QuizAgent(BaseAgent):
    """Assessment agent that generates concept-grounded multiple-choice quizzes."""

    name = "quiz"
    role = "Assessment Quiz Generator"
    goal = "Generate diagnostic questions for the current lesson concepts."

    def run(self, task: AgentTask, blackboard: BlackboardState):
        concepts = task.metadata.get("concepts") or blackboard.artifacts.get("target_concepts") or []
        question_count = int(task.metadata.get("question_count", 5))
        lang = normalize_lang(
            task.metadata.get("language") or getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi"
        )
        lang_rule = (
            "- Write title, every question, all 4 options, and explanation in clear Academic English."
            if lang == "en"
            else "- Viết title, từng question, cả 4 options, và explanation bằng Tiếng Việt học thuật tự nhiên (giữ thuật ngữ tiếng Anh chuẩn trong ngoặc đơn khi cần)."
        )

        visual_figures = list(blackboard.artifacts.get("visual_figures") or task.metadata.get("visual_figures") or [])
        page_images = list(blackboard.artifacts.get("page_images") or task.metadata.get("page_images") or [])
        visual_catalog_lines: List[str] = []
        for fig in visual_figures[:8]:
            if isinstance(fig, dict) and fig.get("figure_id"):
                visual_catalog_lines.append(
                    f"- figure_id={fig.get('figure_id')} | page={fig.get('page_number')} | title={fig.get('title', '')} | caption={str(fig.get('caption') or '')[:120]}"
                )
        for pg in page_images[:8]:
            if isinstance(pg, dict) and pg.get("page_number") is not None:
                visual_catalog_lines.append(f"- page_number={pg.get('page_number')} | image_url={pg.get('image_url', '')}")
        has_visuals = bool(visual_catalog_lines)
        visual_schema_line = (
            ',\n      "visual_source": {"figure_id": "optional_id", "page_number": 1, "box_2d": [100, 100, 500, 900], "reference_quote": "exact quote from lesson"}'
            if has_visuals
            else ""
        )
        visual_rule_line = (
            "\n- When visual assets are available and help frame a situational diagram/table question, optionally attach `visual_source` citing a literal `reference_quote` from the lesson (do not use `visual_source` on trivial text-only facts)."
            if has_visuals
            else ""
        )

        system_prompt = f"""
You are a rigorous assessment generator. Output strictly valid JSON only.
Schema:
{{
  "title": "Short quiz title",
  "questions": [
    {{
      "question": "Question text",
      "options": ["A", "B", "C", "D"],
      "answer_idx": 0,
      "explanation": "Why the answer is correct",
      "concept_id": "Concept name",
      "difficulty": "easy|medium|hard"{visual_schema_line}
    }}
  ]
}}
Rules:
- Generate exactly the requested number of questions.
- Each question must have exactly 4 options.
- answer_idx must be 0, 1, 2, or 3.
- Focus on conceptual understanding, formulas, and common misconceptions.
- Do not use raw LaTeX backslashes in JSON strings; write formulas in plain Unicode/text form when needed.{visual_rule_line}
{lang_rule}
"""
        lesson_ctx = str(blackboard.macro_context or blackboard.micro_context or "")
        visual_block = (
            "\n\n[AVAILABLE VISUAL FIGURES & PAGES]\n" + "\n".join(visual_catalog_lines)
            if visual_catalog_lines
            else ""
        )
        human_prompt = f"""
[LESSON GOAL]
{blackboard.lesson_goal}

[LESSON CONTEXT]
{lesson_ctx}{visual_block}

[TARGET CONCEPTS]
{concepts}

[QUESTION COUNT]
{question_count}
"""
        asset_store = self.tools.get("asset_store")
        try:
            raw = self._llm_invoke_text(system_prompt, human_prompt)
            parsed = parse_json_object(raw)
            questions: List[QuizQuestion] = []
            for q_idx, raw_q in enumerate(parsed.get("questions", []) or []):
                if not isinstance(raw_q, dict):
                    continue
                q_copy = dict(raw_q)
                raw_vis = q_copy.pop("visual_source", None)
                opts = list(q_copy.get("options") or [])
                try:
                    ans_i = int(q_copy.get("answer_idx", 0) or 0)
                except (TypeError, ValueError):
                    ans_i = 0
                expected_ans = str(opts[ans_i]).strip() if 0 <= ans_i < len(opts) else ""
                if isinstance(raw_vis, dict) and (visual_figures or page_images):
                    resolved_vis = resolve_visual_exercise_source(
                        asset_store=asset_store,
                        file_name=str(blackboard.target_file or ""),
                        visual_spec=raw_vis,
                        section_figures=visual_figures,
                        page_images=page_images,
                        section_markdown=lesson_ctx,
                        expected_answer=expected_ans,
                        crop_prefix=f"quiz_{q_idx + 1}",
                        mask_caption_leaks=True,
                    )
                    if resolved_vis:
                        q_copy["image_url"] = resolved_vis.get("image_url")
                        q_copy["figure_title"] = resolved_vis.get("title")
                        q_copy["page_number"] = resolved_vis.get("page_number")
                        q_copy["reference_quote"] = resolved_vis.get("reference_quote")
                        q_copy["answer_cues"] = resolved_vis.get("answer_cues")
                questions.append(QuizQuestion(**q_copy))
            quiz = QuizPayload(
                quiz_id=str(uuid.uuid4()),
                title=parsed.get("title", blackboard.lesson_goal or "Assessment"),
                questions=questions,
                target_concepts=list(concepts),
            )
            blackboard.artifacts["quiz"] = quiz.model_dump()
            return self._build_result(
                task,
                f"Generated quiz with {len(quiz.questions)} questions.",
                confidence=0.85,
                metadata={"quiz": quiz.model_dump()},
            )
        except Exception as exc:
            return self._build_result(task, f"QuizAgent failed: {exc}", success=False, error=str(exc))


class GraderAgent(BaseAgent):
    """Assessment agent that grades quiz submissions and plans remediation."""

    name = "grader"
    role = "Assessment Grader"
    goal = "Grade quiz answers, identify weak concepts, and propose remediation."

    def run(self, task: AgentTask, blackboard: BlackboardState):
        quiz_data = task.metadata.get("quiz") or blackboard.artifacts.get("quiz") or {}
        answers: Dict[str, Any] = task.metadata.get("answers", {})
        quiz = QuizPayload(**quiz_data)

        total = len(quiz.questions)
        correct = 0
        weak_concepts: List[str] = []

        for idx, question in enumerate(quiz.questions):
            submitted = answers.get(str(idx), answers.get(idx))
            if submitted == question.answer_idx:
                correct += 1
            else:
                weak_concepts.append(question.concept_id or f"Question {idx + 1}")

        lang = normalize_lang(
            task.metadata.get("language") or getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi"
        )
        score = correct / total if total else 0.0
        weak_concepts = sorted(set(weak_concepts))
        result = GradingResult(
            score=score,
            correct_count=correct,
            total_count=total,
            weak_concepts=weak_concepts,
            remediation_required=score < float(task.metadata.get("pass_threshold", 0.75)),
            feedback=(
                tr(lang, f"Điểm số: {correct}/{total}.", f"Score: {correct}/{total}.")
                if total
                else tr(lang, "Chưa có câu hỏi để chấm điểm.", "No questions were available to grade.")
            ),
        )

        remediation = RemediationPlan(
            weak_concepts=weak_concepts,
            recommended_agents=["concept", "example"] if weak_concepts else [],
            instruction=(
                tr(
                    lang,
                    "Ôn lại các khái niệm chưa vững theo trực giác trước kèm ví dụ minh họa: " + ", ".join(weak_concepts),
                    "Review the weak concepts with intuition-first explanation and worked examples: " + ", ".join(weak_concepts),
                )
                if weak_concepts
                else tr(lang, "Không cần giảng bù thêm.", "No remediation required.")
            ),
        )

        blackboard.artifacts["grading_result"] = result.model_dump()
        blackboard.artifacts["remediation_plan"] = remediation.model_dump()
        return self._build_result(
            task,
            result.feedback,
            confidence=0.95,
            metadata={
                "grading_result": result.model_dump(),
                "remediation_plan": remediation.model_dump(),
            },
        )
