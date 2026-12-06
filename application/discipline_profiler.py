"""Automatic academic discipline profiling and 2-tier pedagogy adaptation."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple, get_args

from core.extension_contracts import (
    DisciplineCategory,
    DisciplineProfile,
    IngestDepthChoice,
)
from core.i18n import normalize_lang

DISCIPLINE_CATEGORIES: Tuple[str, ...] = get_args(DisciplineCategory)

NO_PROJECT_REASON_CODES: Tuple[str, str, str] = (
    "reference_document",
    "reference_toc",
    "short_document",
)

_NO_PROJECT_REASON_MESSAGES: Dict[str, Dict[str, str]] = {
    "reference_document": {
        "vi": "Tài liệu dạng bảng tra cứu / thuật ngữ / cheat-sheet — khuyến nghị học nhanh Không cần Project.",
        "en": "Reference / glossary / cheat-sheet material — quick study without a Project is recommended.",
    },
    "reference_toc": {
        "vi": "Cấu trúc tài liệu thiên về mục lục tra cứu / phụ lục — khuyến nghị Không cần Project.",
        "en": "Document structure is mostly reference indices / appendices — No Project is recommended.",
    },
    "short_document": {
        "vi": "Tài liệu ngắn gọn (< 450 từ hoặc ≤ 3 trang) — khuyến nghị học trực tiếp Không cần Project.",
        "en": "Concise material (< 450 words or ≤ 3 pages) — direct study without a Project is recommended.",
    },
}


def infer_no_project_reason_code(reason: str) -> str:
    """Infer canonical NO_PROJECT_REASON_CODES value from legacy localized strings."""
    clean = str(reason or "").strip().lower()
    if not clean:
        return ""
    if any(tok in clean for tok in ("bảng tra cứu", "thuật ngữ", "cheat-sheet", "glossary", "reference / glossary")):
        return "reference_document"
    if any(tok in clean for tok in ("mục lục tra cứu", "phụ lục", "reference indices", "appendices")):
        return "reference_toc"
    if any(tok in clean for tok in ("tài liệu ngắn gọn", "450", "≤ 3 trang", "concise material")):
        return "short_document"
    return ""


def localize_no_project_reason(
    reason_code: str,
    language: str = "vi",
    fallback_reason: str = "",
) -> str:
    """Return accurate VI/EN recommendation message for a no-project reason code."""
    clean_code = str(reason_code or "").strip()
    if not clean_code and fallback_reason:
        clean_code = infer_no_project_reason_code(fallback_reason)
    if clean_code in _NO_PROJECT_REASON_MESSAGES:
        lang = normalize_lang(language)
        return _NO_PROJECT_REASON_MESSAGES[clean_code][lang]
    return str(fallback_reason or "").strip()

STEM_GROUP = frozenset({
    "stem_theoretical",
    "computer_science",
    "engineering_applied",
    "natural_sciences",
    "medicine_biology",
})

HUMANITIES_SOCIAL_ECON_GROUP = frozenset({
    "humanities_law",
    "social_sciences",
    "economics_finance",
})

_SUB_DISCIPLINE_LABELS: Dict[str, str] = {
    "stem_theoretical": "Mathematics & Theoretical STEM",
    "computer_science": "Computer Science & AI",
    "engineering_applied": "Applied Engineering & Systems",
    "natural_sciences": "Natural & Physical Sciences",
    "medicine_biology": "Medicine & Life Sciences",
    "economics_finance": "Economics & Finance",
    "social_sciences": "Social & Behavioral Sciences",
    "humanities_law": "Humanities, Law & Jurisprudence",
    "general": "General Interdisciplinary",
}

_LEXICONS: Dict[str, List[str]] = {
    "computer_science": [
        r"\balgorithm\b", r"\bdata\s+structure", r"\bcomplexity\b", r"\bcompiler\b",
        r"\bdatabase\b", r"\bneural\s+network", r"\btransformer\b", r"\bbackpropagation\b",
        r"\battention\b", r"\bmachine\s+learning\b", r"\bdeep\s+learning\b",
        r"\bpython\b", r"\bjavascript\b", r"\btypescript\b", r"\bapi\b", r"\bsql\b",
        r"\brecursion\b", r"\bbinary\s+tree\b", r"\bhash\s+table\b", r"\bgraph\s+traversal\b",
        r"thuật\s+toán", r"cấu\s+trúc\s+dữ\s+liệu", r"lập\s+trình", r"học\s+máy",
        r"mạng\s+nơ-?ron", r"hệ\s+điều\s+hành", r"cơ\s+sở\s+dữ\s+liệu", r"độ\s+phức\s+tạp",
    ],
    "stem_theoretical": [
        r"\btheorem\b", r"\blemma\b", r"\bcorollary\b", r"\bproof\b", r"\beigenvalue",
        r"\bmatrix\b", r"\bvector\s+space\b", r"\bderivative\b", r"\bintegral\b",
        r"\bmanifold\b", r"\btopology\b", r"\bcalculus\b", r"\blinear\s+algebra\b",
        r"\bprobability\b", r"\bstochastic\b", r"\bquantum\b", r"\bhamiltonian\b",
        r"\blagrangian\b", r"\bgradient\b", r"\bconvergence\b",
        r"định\s+lý", r"chứng\s+minh", r"bổ\s+đề", r"giải\s+tích", r"đại\s+số\s+tuyến\s+tính",
        r"trị\s+riêng", r"đạo\s+hàm", r"tích\s+phân", r"xác\s+suất", r"không\s+gian\s+vector",
    ],
    "engineering_applied": [
        r"\bcircuit\b", r"\bvoltage\b", r"\bcurrent\b", r"\bimpedance\b", r"\bcontrol\s+system",
        r"\bpid\b", r"\bthermodynamics\b", r"\bsignal\s+processing\b", r"\bfourier\b",
        r"\bkinematics\b", r"\brobotics\b", r"\bcad\b", r"\bfinite\s+element\b",
        r"\btransfer\s+function\b", r"\bactuator\b", r"\bsensor\b",
        r"mạch\s+điện", r"điều\s+khiển\s+tự\s+động", r"xử\s+lý\s+tín\s+hiệu",
        r"nhiệt\s+động\s+lực", r"kết\s+cấu", r"động\s+học", r"cảm\s+biến",
    ],
    "natural_sciences": [
        r"\bchemistry\b", r"\bmolecule\b", r"\borganic\s+reaction\b", r"\bcatalyst\b",
        r"\bthermochemical\b", r"\boxidation\b", r"\breduction\b", r"\bacid\b", r"\bbase\b",
        r"\bgeology\b", r"\bastronomy\b", r"\becology\b", r"\bphotosynthesis\b",
        r"\boptics\b", r"\belectromagnetism\b",
        r"hóa\s+học", r"phản\s+ứng", r"phân\s+tử", r"nguyên\s+tử", r"xúc\s+tác",
        r"vật\s+lý", r"quang\s+học", r"sinh\s+thái", r"địa\s+chất",
    ],
    "medicine_biology": [
        r"\banatomy\b", r"\bphysiology\b", r"\bpathology\b", r"\bpharmacology\b",
        r"\bclinical\b", r"\bdiagnosis\b", r"\bcell\s+biology\b", r"\bgenetics\b",
        r"\bdna\b", r"\brna\b", r"\bprotein\b", r"\benzyme\b", r"\bneuron\b",
        r"\bimmune\b", r"\bpatient\b", r"\btherapy\b", r"\bmetabolism\b",
        r"giải\s+phẫu", r"sinh\s+lý", r"bệnh\s+lý", r"dược\s+lý", r"tế\s+bào",
        r"di\s+truyền", r"lâm\s+sàng", r"chẩn\s+đoán", r"miễn\s+dịch", r"sinh\s+học",
    ],
    "economics_finance": [
        r"\beconomics\b", r"\bmacroeconomics\b", r"\bmicroeconomics\b", r"\binflation\b",
        r"\bgdp\b", r"\bfiscal\b", r"\bmonetary\b", r"\bequilibrium\b", r"\belasticity\b",
        r"\bportfolio\b", r"\bcapm\b", r"\bvaluation\b", r"\bdiscount\s+rate\b",
        r"\beconometrics\b", r"\binterest\s+rate\b", r"\bcentral\s+bank\b",
        r"kinh\s+tế\s+học", r"kinh\s+tế\s+vĩ\s+mô", r"kinh\s+tế\s+vi\s+mô",
        r"lạm\s+phát", r"cung\s+cầu", r"tài\s+chính", r"chính\s+sách\s+tiền\s+tệ",
        r"tài\s+khóa", r"danh\s+mục\s+đầu\s+tư", r"kinh\s+tế\s+lượng", r"lãi\s+suất",
    ],
    "social_sciences": [
        r"\bsociology\b", r"\bpsychology\b", r"\banthropology\b", r"\bpolitical\s+science\b",
        r"\bpublic\s+policy\b", r"\bcognitive\s+bias\b", r"\bethnography\b", r"\bsurvey\b",
        r"\bsocial\s+structure\b", r"\bbehavioral\b", r"\binstitution\b", r"\bgovernance\b",
        r"xã\s+hội\s+học", r"tâm\s+lý\s+học", r"chính\s+trị\s+học", r"nhân\s+học",
        r"chính\s+sách\s+công", r"hành\s+vi\s+xã\s+hội", r"khảo\s+sát", r"định\s+tính",
    ],
    "humanities_law": [
        r"\bjurisprudence\b", r"\bstatute\b", r"\bconstitution\b", r"\bprecedent\b",
        r"\bcontract\s+law\b", r"\btort\b", r"\blegal\s+reasoning\b", r"\bplaintiff\b",
        r"\bdefendant\b", r"\bphilosophy\b", r"\bethics\b", r"\bhermeneutics\b",
        r"\bhistoriography\b", r"\brhetoric\b", r"\bliterature\b", r"\bdoctrine\b",
        r"luật\s+học", r"hiến\s+pháp", r"bộ\s+luật", r"hợp\s+đồng", r"án\s+lệ",
        r"lập\s+luận\s+pháp\s+lý", r"nguyên\s+đơn", r"bị\s+đơn", r"chế\s+tài",
        r"triết\s+học", r"đạo\s+đức\s+học", r"lịch\s+sử", r"văn\s+học", r"phản\s+biện",
    ],
}

_REFERENCE_PATTERNS = re.compile(
    r"(cheat\s*sheet|cheatsheet|glossary|thuật\s*ngữ|từ\s*điển|bảng\s*tra\s*cứu|"
    r"quick\s*reference|reference\s*guide|reference\s*manual|handbook|appendix|"
    r"phụ\s*lục|bibliography|tài\s*liệu\s*tham\s*khảo|formula\s*sheet|"
    r"công\s*thức\s*tổng\s*hợp|\bfaq\b|câu\s*hỏi\s*thường\s*gặp|chỉ\s*mục\s*tra\s*cứu)",
    re.IGNORECASE,
)


def _extract_category(discipline_profile: Any) -> DisciplineCategory:
    if isinstance(discipline_profile, DisciplineProfile):
        return discipline_profile.category
    if isinstance(discipline_profile, dict):
        raw = str(discipline_profile.get("category") or "general").strip().lower()
        if raw in DISCIPLINE_CATEGORIES:
            return raw  # type: ignore[return-value]
    return "general"


def build_pedagogy_adapter_for_category(category: DisciplineCategory) -> Dict[str, Any]:
    """Return Tier-1 project types and Tier-2 whiteboard adapter settings for a discipline."""
    if category == "computer_science":
        return {
            "recommended_depth": "deep",
            "recommended_board_ops": [
                "diagram_flow", "trace_step", "write_eq", "transform_eq",
                "matrix_op", "add_node", "connect", "fill_blank", "pin_simulation",
            ],
            "supports_code_workbench": True,
            "supports_symbolic_math": True,
            "pedagogical_notes": (
                "Emphasize algorithm trace tables, complexity bounds, data/tensor flow diagrams, "
                "code/pseudocode walkthroughs, and interactive simulation checks."
            ),
            "project_types": ["Software Prototype", "Algorithmic Benchmark", "Interactive ML/Systems Lab"],
            "deliverable_types": ["code", "notebook", "diagram"],
        }
    if category == "stem_theoretical":
        return {
            "recommended_depth": "deep",
            "recommended_board_ops": [
                "write_eq", "transform_eq", "plot_math", "vector_space",
                "matrix_op", "trace_step", "fill_blank", "pin_simulation",
            ],
            "supports_code_workbench": False,
            "supports_symbolic_math": True,
            "pedagogical_notes": (
                "Emphasize rigorous step-by-step symbolic derivations, geometric/vector intuition, "
                "curve plotting, numerical sanity checks, and SymPy-verified proofs."
            ),
            "project_types": ["Mathematical Modeling & Proof", "Interactive Visual Explorer", "Numerical Experiment"],
            "deliverable_types": ["simulation", "notebook", "report"],
        }
    if category == "engineering_applied":
        return {
            "recommended_depth": "deep",
            "recommended_board_ops": [
                "write_eq", "transform_eq", "plot_math", "diagram_flow",
                "trace_step", "fill_blank", "pin_simulation",
            ],
            "supports_code_workbench": True,
            "supports_symbolic_math": True,
            "pedagogical_notes": (
                "Emphasize system block diagrams, physical equations, parameter sensitivity plots, "
                "unit-checked calculations, and interactive hardware/control simulations."
            ),
            "project_types": ["System Design & Simulation", "Control/Signal Prototype", "Engineering Tradeoff Analysis"],
            "deliverable_types": ["simulation", "code", "diagram"],
        }
    if category in {"natural_sciences", "medicine_biology"}:
        return {
            "recommended_depth": "deep",
            "recommended_board_ops": [
                "diagram_flow", "add_node", "connect", "write_eq",
                "plot_math", "trace_step", "fill_blank", "pin_simulation",
            ],
            "supports_code_workbench": False,
            "supports_symbolic_math": category == "natural_sciences",
            "pedagogical_notes": (
                "Emphasize mechanistic pathway/process diagrams, cause-effect chains, quantitative "
                "curves/stoichiometry where relevant, and clinical or experimental case checks."
            ),
            "project_types": ["Experimental/Clinical Case Study", "Mechanism & Pathway Atlas", "Data Analysis Report"],
            "deliverable_types": ["report", "diagram", "dataset"],
        }
    if category == "economics_finance":
        return {
            "recommended_depth": "deep",
            "recommended_board_ops": [
                "diagram_flow", "add_node", "connect", "pin_excerpt",
                "plot_math", "trace_step", "note", "fill_blank",
            ],
            "supports_code_workbench": False,
            "supports_symbolic_math": True,
            "pedagogical_notes": (
                "Combine causal policy/market diagrams, comparative case citations, and counter-argument "
                "analysis with supply-demand or valuation plots/tables grounded in the source text."
            ),
            "project_types": ["Policy Impact Brief", "Empirical Market Case Study", "Comparative Valuation Model"],
            "deliverable_types": ["report", "dataset", "diagram"],
        }
    if category in {"humanities_law", "social_sciences"}:
        return {
            "recommended_depth": "deep",
            "recommended_board_ops": [
                "diagram_flow", "add_node", "connect", "pin_excerpt",
                "trace_step", "note", "emphasize", "fill_blank",
            ],
            "supports_code_workbench": False,
            "supports_symbolic_math": False,
            "pedagogical_notes": (
                "Present via argument maps (claim -> warrant -> evidence -> counter-argument), "
                "comparative primary-source/statute citations (`pin_excerpt`), structured precedent/criteria "
                "matrices (`trace_step`), and counter-argument case analysis (`note`). Do NOT force symbolic math."
            ),
            "project_types": ["Comparative Case & Precedent Memo", "Structured Argument Synthesis", "Policy/Textual Critique"],
            "deliverable_types": ["report", "diagram"],
        }
    return {
        "recommended_depth": "deep",
        "recommended_board_ops": [
            "diagram_flow", "add_node", "connect", "write_eq",
            "note", "trace_step", "fill_blank",
        ],
        "supports_code_workbench": False,
        "supports_symbolic_math": False,
        "pedagogical_notes": "Adapt presentation cleanly between conceptual diagrams, examples, and structured summaries.",
        "project_types": ["Applied Concept Synthesis", "Structured Case Brief", "Guided Mini-Capstone"],
        "deliverable_types": ["report", "diagram"],
    }


def format_discipline_pedagogy_block(discipline_profile: Any, lang: str = "vi") -> str:
    """Format Tier-2 pedagogy instructions injected into ProfessorAgent and SupportAgent prompts."""
    if not discipline_profile:
        return ""
    cat = _extract_category(discipline_profile)
    sub = ""
    notes = ""
    if isinstance(discipline_profile, DisciplineProfile):
        sub = discipline_profile.sub_discipline
        notes = discipline_profile.pedagogical_notes
    elif isinstance(discipline_profile, dict):
        sub = str(discipline_profile.get("sub_discipline") or "").strip()
        notes = str(discipline_profile.get("pedagogical_notes") or "").strip()

    adapter = build_pedagogy_adapter_for_category(cat)
    eff_notes = notes or adapter["pedagogical_notes"]
    clean_lang = normalize_lang(lang)

    if cat in STEM_GROUP:
        style_rules = (
            "- WHITEBOARD PRESENTATION (STEM / CODE / QUANTITATIVE): Prioritize formal formulas (`write_eq`, `transform_eq`), "
            "function plots (`plot_math`), vector/matrix layouts (`vector_space`, `matrix_op`), step-by-step algorithm or "
            "numerical dry-run tables (`trace_step`), system flowcharts (`diagram_flow`), and interactive parameter micro-labs "
            "(`[[SPAWN_SIMULATION:...]]` / `pin_simulation`). Verify non-trivial calculations with `verify_math`."
        )
    elif cat in HUMANITIES_SOCIAL_ECON_GROUP:
        econ_clause = (
            " Include quantitative equations or `plot_math` ONLY when explicitly grounded in the source economics/finance material."
            if cat == "economics_finance"
            else " NEVER force artificial algebraic derivations or calculus onto qualitative, legal, historical, or philosophical text."
        )
        if clean_lang == "vi":
            style_rules = (
                "- WHITEBOARD PRESENTATION (XÃ HỘI / LUẬT / KINH TẾ / NHÂN VĂN): "
                "Trình bày bảng nháp theo cấu trúc LẬP LUẬN & ĐỐI CHIẾU: "
                "(1) Vẽ sơ đồ lập luận / chuỗi nhân-quả / cấu trúc thể chế bằng `diagram_flow` hoặc `add_node` + `connect`; "
                "(2) Ghim trích dẫn đối chiếu điều luật, học thuyết hoặc sử liệu gốc bằng `pin_excerpt`; "
                "(3) Lập bảng tiêu chí so sánh / án lệ / quan điểm thuận-nghịch bằng `trace_step`; "
                "(4) Đưa tình huống phản biện và ngoại lệ quan trọng bằng `note` (`tone=\"warning\"|\"example\"`) và câu hỏi tình huống (`fill_blank`)."
                + econ_clause
            )
        else:
            style_rules = (
                "- WHITEBOARD PRESENTATION (HUMANITIES / LAW / SOCIAL SCIENCES / ECONOMICS): "
                "Structure the chalkboard around ARGUMENTATION & COMPARATIVE CITATIONS: "
                "(1) Render argument maps, causal chains, or institutional structures via `diagram_flow` or `add_node` + `connect`; "
                "(2) Pin comparative primary-source, statute, or precedent excerpts via `pin_excerpt`; "
                "(3) Build comparative criteria / precedent / pro-con matrices via `trace_step`; "
                "(4) Highlight counter-arguments and edge-case hypotheticals via `note` (`tone=\"warning\"|\"example\"`) and `fill_blank` case checks."
                + econ_clause
            )
    else:
        style_rules = (
            "- WHITEBOARD PRESENTATION (GENERAL): Balance conceptual flow diagrams (`diagram_flow`, `add_node`/`connect`), "
            "key takeaways (`note`), and concrete worked checks (`trace_step`, `fill_blank`) matching the source document."
        )

    header = f"Discipline={cat}" + (f" ({sub})" if sub else "")
    return (
        "\n[DISCIPLINE PEDAGOGY PROFILE — TIER 2 ADAPTATION]\n"
        f"- Active Profile: {header}\n"
        f"- Pedagogical Focus: {eff_notes}\n"
        f"{style_rules}\n"
    )


class DisciplineProfiler:
    """Deterministic-first academic discipline profiler with optional guarded LLM refinement."""

    def __init__(self, llm_service: Any = None):
        self.llm_service = llm_service

    @staticmethod
    def _flatten_toc_headings(toc: Optional[Dict[str, List[str]]]) -> List[str]:
        if not isinstance(toc, dict):
            return []
        headings: List[str] = []
        for chap, secs in toc.items():
            c = str(chap or "").strip()
            if c:
                headings.append(c)
            if isinstance(secs, list):
                for s in secs:
                    ss = str(s or "").strip()
                    if ss:
                        headings.append(ss)
        return headings

    @staticmethod
    def _compute_densities(text: str) -> Tuple[float, float, float]:
        clean = str(text or "")
        word_count = max(1, len(re.findall(r"\S+", clean)))

        # Math density
        latex_blocks = len(re.findall(r"\$\$[\s\S]+?\$\$|\$[^$\n]+?\$|\\frac|\\sum|\\int|\\partial|\\nabla", clean))
        math_syms = len(re.findall(r"[∑∫∂∇∀∃∈≤≥≠≈λθαβγσμ]", clean))
        math_words = len(re.findall(r"\b(?:theorem|proof|lemma|equation|derivative|integral|eigenvalue)\b|định\s+lý|chứng\s+minh|phương\s+trình", clean, re.IGNORECASE))
        math_score = min(1.0, (latex_blocks * 1.6 + math_syms * 0.8 + math_words * 0.9) / max(12.0, word_count * 0.08))

        # Code density
        code_fences = len(re.findall(r"```[\s\S]*?```", clean))
        code_tokens = len(re.findall(r"(?:\bdef\s+\w+|\bclass\s+\w+|\bfunction\s+\w+|\bimport\s+\w+|\bSELECT\s+.+?\bFROM\b|=>|\breturn\s+|O\([^)]+\))", clean))
        code_score = min(1.0, (code_fences * 3.0 + code_tokens * 1.1) / max(10.0, word_count * 0.06))

        # Diagram density
        diag_hits = len(re.findall(r"(?:\bfig(?:ure)?\.?\s*\d+|\bdiagram\b|\bflowchart\b|\barchitecture\b|\bchart\b|hình\s*\d+|sơ\s*đồ|đồ\s*thị|biểu\s*đồ)", clean, re.IGNORECASE))
        diagram_score = min(1.0, (diag_hits * 1.5) / max(8.0, word_count * 0.05))

        return round(math_score, 3), round(code_score, 3), round(diagram_score, 3)

    def classify_reference_or_short_doc(
        self,
        text: str = "",
        toc: Optional[Dict[str, List[str]]] = None,
        *,
        title: str = "",
        page_count: int = 0,
        section_count: int = 0,
        syllabus: Optional[Dict[str, Any]] = None,
        total_words: int = 0,
        total_pages: int = 0,
        language: str = "vi",
    ) -> Tuple[bool, str, str]:
        """Classify short notes or reference documents returning ``(is_ref, reason_code, localized_reason)``."""
        eff_toc: Optional[Dict[str, List[str]]] = toc
        if eff_toc is None and isinstance(syllabus, dict):
            raw_toc = syllabus.get("table_of_contents")
            if isinstance(raw_toc, dict):
                eff_toc = raw_toc
            elif isinstance(syllabus.get("units"), list):
                built_toc: Dict[str, List[str]] = {}
                for unit in syllabus["units"]:
                    if not isinstance(unit, dict):
                        continue
                    chap = str(unit.get("chapter") or "").strip()
                    sec = str(unit.get("title") or "").strip()
                    if chap:
                        bucket = built_toc.setdefault(chap, [])
                        if sec and sec not in bucket:
                            bucket.append(sec)
                eff_toc = built_toc or None

        clean_text = str(text or "").strip()
        words = re.findall(r"\S+", clean_text)
        word_count = int(total_words) if int(total_words or 0) > 0 else len(words)
        eff_pages = int(page_count or total_pages or 0)
        headings = self._flatten_toc_headings(eff_toc)
        sec_cnt = int(section_count or 0)
        if sec_cnt <= 0:
            if isinstance(eff_toc, dict):
                sec_cnt = sum(len(v) if isinstance(v, list) else 0 for v in eff_toc.values()) or len(eff_toc)
            elif isinstance(syllabus, dict) and isinstance(syllabus.get("units"), list):
                sec_cnt = len(syllabus["units"])

        # Check explicit reference / glossary / cheat-sheet / FAQ patterns
        head_sample = f"{title}\n{clean_text[:350]}"
        if _REFERENCE_PATTERNS.search(head_sample):
            code = "reference_document"
            return True, code, localize_no_project_reason(code, language)
        if headings:
            ref_headings = sum(1 for h in headings if _REFERENCE_PATTERNS.search(h))
            if ref_headings > 0 and (ref_headings / len(headings)) >= 0.4:
                code = "reference_toc"
                return True, code, localize_no_project_reason(code, language)

        if (word_count < 450 and sec_cnt <= 2) or (0 < eff_pages <= 3 and word_count < 700):
            code = "short_document"
            return True, code, localize_no_project_reason(code, language)

        return False, "", ""

    def is_reference_or_short_doc(
        self,
        text: str,
        toc: Optional[Dict[str, List[str]]] = None,
        *,
        title: str = "",
        page_count: int = 0,
        section_count: int = 0,
        language: str = "vi",
    ) -> Tuple[bool, str]:
        """Identify short notes or pure reference/glossary/cheatsheet documents that don't need a Project."""
        is_ref, _code, localized_reason = self.classify_reference_or_short_doc(
            text,
            toc,
            title=title,
            page_count=page_count,
            section_count=section_count,
            language=language,
        )
        return is_ref, localized_reason

    def _try_llm_refine(
        self,
        *,
        title: str,
        text_sample: str,
        headings: List[str],
    ) -> Optional[Tuple[DisciplineCategory, str, float]]:
        if self.llm_service is None:
            return None
        llm = (
            getattr(self.llm_service, "fast_llm", None)
            or getattr(self.llm_service, "chat_llm", None)
            or getattr(self.llm_service, "llm", None)
        )
        if llm is None or not callable(getattr(llm, "invoke", None)):
            return None
        prompt = (
            "Classify the academic discipline of this study material into EXACTLY ONE category from:\n"
            f"{', '.join(DISCIPLINE_CATEGORIES)}\n"
            'Return strictly JSON: {"category":"<category>","sub_discipline":"<short name>","confidence":0.85}\n\n'
            f"Title: {title}\nHeadings: {', '.join(headings[:15])}\nExcerpt: {text_sample[:1200]}"
        )
        try:
            resp = llm.invoke([("human", prompt)])
            raw = resp.content if hasattr(resp, "content") else resp
            if not isinstance(raw, str):
                return None
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
            parsed = json.loads(cleaned)
            if not isinstance(parsed, dict):
                return None
            cat = str(parsed.get("category") or "").strip().lower()
            if cat not in DISCIPLINE_CATEGORIES:
                return None
            sub = str(parsed.get("sub_discipline") or _SUB_DISCIPLINE_LABELS.get(cat, "")).strip()
            conf = float(parsed.get("confidence", 0.78) or 0.78)
            conf = max(0.0, min(1.0, conf))
            return cat, sub, conf  # type: ignore[return-value]
        except Exception:
            return None

    def profile_document(
        self,
        text: str,
        toc: Optional[Dict[str, List[str]]] = None,
        *,
        title: str = "",
        page_count: int = 0,
        use_llm: bool = False,
    ) -> DisciplineProfile:
        """Deterministically profile a document/course into one of the 9 DisciplineCategory values."""
        headings = self._flatten_toc_headings(toc)
        combined = f"{title}\n" + "\n".join(headings) + f"\n{str(text or '')[:12000]}"
        math_density, code_density, diagram_density = self._compute_densities(combined)

        scores: Dict[str, float] = {cat: 0.0 for cat in DISCIPLINE_CATEGORIES if cat != "general"}
        matched_keywords_by_cat: Dict[str, List[str]] = {cat: [] for cat in scores}

        for cat, patterns in _LEXICONS.items():
            for pat in patterns:
                hits = re.findall(pat, combined, flags=re.IGNORECASE)
                if hits:
                    # Title/heading hits carry extra weight
                    in_title = bool(re.search(pat, f"{title}\n" + "\n".join(headings), flags=re.IGNORECASE))
                    weight = min(len(hits), 5) * 1.0 + (1.5 if in_title else 0.0)
                    scores[cat] += weight
                    kw = re.sub(r"\\b|\\s\+|\\s\*|-?\?", " ", pat).strip()
                    kw_sample = str(hits[0]).strip()
                    label = kw_sample if kw_sample else kw
                    if label and label not in matched_keywords_by_cat[cat]:
                        matched_keywords_by_cat[cat].append(label)

        # Density priors
        if code_density >= 0.18:
            scores["computer_science"] += code_density * 6.0
        if math_density >= 0.22:
            if scores["computer_science"] > scores["stem_theoretical"] + 2.0:
                scores["computer_science"] += math_density * 1.5
            else:
                scores["stem_theoretical"] += math_density * 4.5
        if diagram_density >= 0.25 and scores["engineering_applied"] > 0:
            scores["engineering_applied"] += diagram_density * 2.0

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        top_cat, top_score = ranked[0]
        second_score = ranked[1][1] if len(ranked) > 1 else 0.0

        if top_score < 1.2:
            chosen_cat: DisciplineCategory = "general"
            confidence = 0.35
            keywords: List[str] = []
        else:
            chosen_cat = top_cat  # type: ignore[assignment]
            margin = max(0.0, top_score - second_score)
            confidence = round(min(0.98, 0.55 + (top_score / 18.0) * 0.25 + (margin / max(1.0, top_score)) * 0.18), 3)
            keywords = matched_keywords_by_cat[top_cat][:10]

        sub_discipline = _SUB_DISCIPLINE_LABELS.get(chosen_cat, "General")

        if use_llm and confidence < 0.72:
            refined = self._try_llm_refine(title=title, text_sample=combined, headings=headings)
            if refined is not None:
                chosen_cat, sub_discipline, confidence = refined

        adapter = build_pedagogy_adapter_for_category(chosen_cat)
        rec_depth: IngestDepthChoice = adapter["recommended_depth"]
        return DisciplineProfile(
            category=chosen_cat,
            sub_discipline=sub_discipline,
            confidence=confidence,
            math_density=math_density,
            code_density=code_density,
            diagram_density=diagram_density,
            detected_keywords=keywords,
            recommended_depth=rec_depth,
            recommended_board_ops=list(adapter["recommended_board_ops"]),
            supports_code_workbench=bool(adapter["supports_code_workbench"]),
            supports_symbolic_math=bool(adapter["supports_symbolic_math"]),
            pedagogical_notes=str(adapter["pedagogical_notes"]),
        )

    def apply_discipline_override(
        self,
        profile: Optional[DisciplineProfile],
        override_category: Optional[DisciplineCategory],
        *,
        auto_profile: Optional[DisciplineProfile] = None,
    ) -> DisciplineProfile:
        """Apply (or clear) a 1-tap manual discipline override and recompute Tier-1 & Tier-2 adapters."""
        if override_category is None:
            if auto_profile is not None:
                return auto_profile.model_copy(deep=True)
            base_cat: DisciplineCategory = profile.category if profile is not None else "general"
            adapter = build_pedagogy_adapter_for_category(base_cat)
            if profile is not None:
                return profile.model_copy(
                    update={
                        "recommended_depth": adapter["recommended_depth"],
                        "recommended_board_ops": list(adapter["recommended_board_ops"]),
                        "supports_code_workbench": bool(adapter["supports_code_workbench"]),
                        "supports_symbolic_math": bool(adapter["supports_symbolic_math"]),
                        "pedagogical_notes": str(adapter["pedagogical_notes"]),
                    },
                    deep=True,
                )
            return DisciplineProfile(
                category=base_cat,
                sub_discipline=_SUB_DISCIPLINE_LABELS.get(base_cat, "General"),
                confidence=0.35,
                recommended_depth=adapter["recommended_depth"],
                recommended_board_ops=list(adapter["recommended_board_ops"]),
                supports_code_workbench=bool(adapter["supports_code_workbench"]),
                supports_symbolic_math=bool(adapter["supports_symbolic_math"]),
                pedagogical_notes=str(adapter["pedagogical_notes"]),
            )

        if override_category not in DISCIPLINE_CATEGORIES:
            raise ValueError(f"Unsupported discipline category: {override_category}")

        adapter = build_pedagogy_adapter_for_category(override_category)
        base_dict = profile.model_dump() if profile is not None else {}
        base_dict.update({
            "category": override_category,
            "sub_discipline": _SUB_DISCIPLINE_LABELS.get(override_category, override_category),
            "confidence": max(float(base_dict.get("confidence", 0.0) or 0.0), 0.95),
            "recommended_depth": adapter["recommended_depth"],
            "recommended_board_ops": list(adapter["recommended_board_ops"]),
            "supports_code_workbench": bool(adapter["supports_code_workbench"]),
            "supports_symbolic_math": bool(adapter["supports_symbolic_math"]),
            "pedagogical_notes": str(adapter["pedagogical_notes"]),
        })
        return DisciplineProfile.model_validate(base_dict)
