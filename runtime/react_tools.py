"""Deterministic ReAct tools (SymPy/NumPy AST sandbox, math equivalence, and Neo4j gap diagnosis)."""

from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import math
import re
from fractions import Fraction
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

_MAX_EXPR_CHARS = 600
_MAX_AST_NODES = 120
_SANDBOX_TIMEOUT_SECONDS = 2.0

_TRANSFORMS = standard_transformations + (
    implicit_multiplication_application,
    convert_xor,
)

_FORBIDDEN_NAMES = frozenset({
    "__import__",
    "open",
    "eval",
    "exec",
    "compile",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "dir",
    "input",
    "breakpoint",
    "help",
    "exit",
    "quit",
    "type",
    "object",
    "classmethod",
    "staticmethod",
    "property",
    "super",
    "memoryview",
    "bytearray",
    "bytes",
})

_FORBIDDEN_AST_TYPES = (
    ast.Import,
    ast.ImportFrom,
    ast.Global,
    ast.Nonlocal,
    ast.Lambda,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncWith,
    ast.Raise,
    ast.Delete,
    ast.Yield,
    ast.YieldFrom,
    ast.Await,
)

_SAFE_MATH_NAMESPACE: Dict[str, Any] = {
    "Symbol": sp.Symbol,
    "symbols": sp.symbols,
    "Rational": sp.Rational,
    "Integer": sp.Integer,
    "Float": sp.Float,
    "Matrix": sp.Matrix,
    "eye": sp.eye,
    "zeros": sp.zeros,
    "ones": sp.ones,
    "diag": sp.diag,
    "det": lambda m: m.det() if hasattr(m, "det") else np.linalg.det(m),
    "simplify": sp.simplify,
    "expand": sp.expand,
    "factor": sp.factor,
    "diff": sp.diff,
    "integrate": sp.integrate,
    "limit": sp.limit,
    "solve": sp.solve,
    "Eq": sp.Eq,
    "sqrt": sp.sqrt,
    "sin": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "exp": sp.exp,
    "log": sp.log,
    "ln": sp.log,
    "pi": sp.pi,
    "E": sp.E,
    "e": sp.E,
    "oo": sp.oo,
    "sp": sp,
    "sympy": sp,
    "np": np,
    "numpy": np,
    "array": np.array,
    "dot": np.dot,
    "matmul": np.matmul,
    "transpose": np.transpose,
    "allclose": np.allclose,
    "math": math,
    "Fraction": Fraction,
    "abs": abs,
    "min": min,
    "max": max,
    "sum": sum,
    "len": len,
    "round": round,
    "range": lambda *a: range(*a[:2]) if len(a) <= 2 else range(a[0], a[1], a[2]),
    "list": list,
    "tuple": tuple,
    "dict": dict,
    "set": set,
    "float": float,
    "int": int,
    "str": str,
    "bool": bool,
    "True": True,
    "False": False,
    "None": None,
}


def _validate_safe_ast(tree: ast.AST) -> None:
    nodes = list(ast.walk(tree))
    if len(nodes) > _MAX_AST_NODES:
        raise ValueError(f"Expression AST exceeds {_MAX_AST_NODES} nodes.")

    for node in nodes:
        if isinstance(node, _FORBIDDEN_AST_TYPES):
            raise ValueError(f"Disallowed AST construct: {type(node).__name__}")
        if isinstance(node, ast.Name):
            if node.id.startswith("_") or node.id in _FORBIDDEN_NAMES:
                raise ValueError(f"Disallowed identifier: {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr in _FORBIDDEN_NAMES:
                raise ValueError(f"Disallowed attribute access: {node.attr}")
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if not isinstance(tgt, ast.Name) or tgt.id.startswith("_"):
                    raise ValueError("Only simple variable assignments are allowed.")
        elif isinstance(node, ast.AugAssign):
            if not isinstance(node.target, ast.Name) or node.target.id.startswith("_"):
                raise ValueError("Only simple variable updates are allowed.")
        elif isinstance(node, ast.For):
            if not isinstance(node.target, ast.Name) or node.target.id.startswith("_"):
                raise ValueError("Disallowed loop variable.")


def safe_eval_math(expr: str, timeout: float = _SANDBOX_TIMEOUT_SECONDS) -> Any:
    """Evaluate a pure mathematical SymPy/NumPy expression inside an AST-whitelisted sandbox."""
    code = str(expr or "").strip()
    if not code:
        raise ValueError("Empty math expression.")
    if len(code) > _MAX_EXPR_CHARS:
        raise ValueError(f"Expression exceeds {_MAX_EXPR_CHARS} characters.")

    tree = ast.parse(code, mode="exec")
    if not tree.body:
        raise ValueError("Empty AST body.")
    _validate_safe_ast(tree)

    def _run() -> Any:
        globals_ns: Dict[str, Any] = {"__builtins__": {}, **_SAFE_MATH_NAMESPACE}
        locals_ns: Dict[str, Any] = {}
        body = list(tree.body)
        last_expr: Optional[ast.expr] = None
        if isinstance(body[-1], ast.Expr):
            last_expr = body.pop().value
        if body:
            prefix_mod = ast.Module(body=body, type_ignores=[])
            ast.fix_missing_locations(prefix_mod)
            exec(compile(prefix_mod, "<react_math>", "exec"), globals_ns, locals_ns)
        if last_expr is not None:
            eval_mod = ast.Expression(body=last_expr)
            ast.fix_missing_locations(eval_mod)
            return eval(compile(eval_mod, "<react_math>", "eval"), globals_ns, locals_ns)
        if isinstance(tree.body[-1], ast.Assign) and isinstance(tree.body[-1].targets[0], ast.Name):
            return locals_ns.get(tree.body[-1].targets[0].id)
        return None

    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(_run)
        try:
            return fut.result(timeout=max(0.2, float(timeout)))
        except FuturesTimeoutError as exc:
            raise TimeoutError("Math sandbox execution timed out.") from exc


def _replace_latex_frac(text: str) -> str:
    out = text
    while "\\frac" in out:
        idx = out.find("\\frac")
        pos = idx + 5
        args: List[str] = []
        ok = True
        for _ in range(2):
            while pos < len(out) and out[pos].isspace():
                pos += 1
            if pos >= len(out) or out[pos] != "{":
                ok = False
                break
            depth = 0
            start = pos + 1
            end = -1
            i = pos
            while i < len(out):
                if out[i] == "{":
                    depth += 1
                elif out[i] == "}":
                    depth -= 1
                    if depth == 0:
                        end = i
                        break
                i += 1
            if end == -1:
                ok = False
                break
            args.append(out[start:end])
            pos = end + 1
        if not ok or len(args) != 2:
            break
        out = f"{out[:idx]}(({args[0]})/({args[1]})){out[pos:]}"
    return out


def _normalize_latex_to_sympy_str(raw: str) -> str:
    s = str(raw or "").strip()
    s = s.replace("$", "")
    s = re.sub(r"\\(?:left|right|quad|qquad|,|;|!)", "", s)
    s = re.sub(r"\\text\{([^}]*)\}", r"\1", s)
    s = _replace_latex_frac(s)
    s = s.replace("\\cdot", "*").replace("\\times", "*").replace("×", "*").replace("÷", "/")
    s = s.replace("\\sqrt{", "sqrt(")
    s = re.sub(r"sqrt\(([^)]*)\}", r"sqrt(\1)", s)
    s = s.replace("^", "**")
    s = re.sub(r"\\([a-zA-Z]+)", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _parse_symbolic(text: str) -> Optional[sp.Basic]:
    norm = _normalize_latex_to_sympy_str(text)
    if not norm:
        return None
    norm = norm.replace("{", "(").replace("}", ")")
    local_syms = {
        "lambda": sp.Symbol("lambda"),
        "sigma": sp.Symbol("sigma"),
        "theta": sp.Symbol("theta"),
        "alpha": sp.Symbol("alpha"),
        "beta": sp.Symbol("beta"),
        "gamma": sp.Symbol("gamma"),
        "pi": sp.pi,
        "e": sp.E,
        "sqrt": sp.sqrt,
        "sin": sp.sin,
        "cos": sp.cos,
        "tan": sp.tan,
        "exp": sp.exp,
        "log": sp.log,
        "ln": sp.log,
    }
    try:
        return parse_expr(norm, local_dict=local_syms, transformations=_TRANSFORMS)
    except Exception:
        return None


def _strip_leading_assignment(expr_str: str) -> str:
    if "=" in expr_str and "==" not in expr_str and "!=" not in expr_str:
        parts = expr_str.split("=")
        if len(parts) == 2 and parts[1].strip():
            return parts[1].strip()
    return expr_str.strip()


def check_math_equivalence(student_expr: str, expected_expr: str) -> bool:
    """Return True when student's mathematical/text answer is symbolically or numerically equivalent."""
    s_raw = str(student_expr or "").strip()
    e_raw = str(expected_expr or "").strip()
    if not s_raw or not e_raw:
        return False
    if s_raw.lower() == e_raw.lower():
        return True

    s_clean = _normalize_latex_to_sympy_str(s_raw)
    e_clean = _normalize_latex_to_sympy_str(e_raw)
    if s_clean.lower() == e_clean.lower():
        return True

    if "=" not in e_clean and "=" in s_clean:
        s_clean = _strip_leading_assignment(s_clean)
        if s_clean.lower() == e_clean.lower():
            return True

    # Handle unordered comma-separated solution lists (e.g., "2, 5" vs "\lambda_1=5, \lambda_2=2")
    if "," in s_clean and "," in e_clean:
        s_items = [_strip_leading_assignment(x) for x in s_clean.split(",") if x.strip()]
        e_items = [_strip_leading_assignment(x) for x in e_clean.split(",") if x.strip()]
        if len(s_items) == len(e_items) and s_items:
            unmatched = list(e_items)
            all_ok = True
            for si in s_items:
                found_idx = next((idx for idx, ei in enumerate(unmatched) if check_math_equivalence(si, ei)), -1)
                if found_idx == -1:
                    all_ok = False
                    break
                unmatched.pop(found_idx)
            if all_ok:
                return True

    s_sym = _parse_symbolic(s_clean)
    e_sym = _parse_symbolic(e_clean)
    if s_sym is None or e_sym is None:
        return False
    try:
        diff_expr = sp.simplify(s_sym - e_sym)
        if diff_expr == 0:
            return True
    except Exception:
        pass
    try:
        s_num = complex(s_sym.evalf())
        e_num = complex(e_sym.evalf())
        if abs(s_num - e_num) <= 1e-4:
            return True
    except Exception:
        pass
    return False


def _format_math_result(value: Any) -> str:
    if isinstance(value, dict):
        parts = [f"{k}: {v}" for k, v in value.items()]
        return "{" + ", ".join(parts) + "}"
    if isinstance(value, np.ndarray):
        return np.array2string(np.round(value, 4), separator=", ")
    if isinstance(value, sp.MatrixBase):
        return str(value.tolist())
    return str(value)


class ReActToolExecutor:
    """Executes deterministic verification, graph-gap diagnosis, section lookup, and read-only project inspection."""

    def __init__(
        self,
        *,
        graph_db: Any = None,
        vector_db: Any = None,
        lookup_fn: Optional[Callable[..., str]] = None,
        project_inspector_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    ) -> None:
        self.graph_db = graph_db
        self.vector_db = vector_db
        self.lookup_fn = lookup_fn
        self.project_inspector_fn = project_inspector_fn

    def execute(
        self,
        tool_name: str,
        args: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        clean_tool = str(tool_name or "").strip().lower()
        safe_args = args if isinstance(args, dict) else {}
        ctx = context if isinstance(context, dict) else {}

        if clean_tool == "verify_math":
            return self._run_verify_math(safe_args)
        if clean_tool == "diagnose_gap":
            return self._run_diagnose_gap(safe_args, ctx)
        if clean_tool == "lookup_section":
            return self._run_lookup_section(safe_args, ctx)
        if clean_tool == "inspect_project_studio":
            return self._run_inspect_project_studio(safe_args, ctx)
        return {
            "ok": False,
            "tool": clean_tool,
            "error": f"Unknown tool '{clean_tool}'. Supported: verify_math, diagnose_gap, lookup_section, inspect_project_studio.",
        }

    def _run_verify_math(self, args: Dict[str, Any]) -> Dict[str, Any]:
        lhs = args.get("lhs") or args.get("student")
        rhs = args.get("rhs") or args.get("expected")
        if lhs is not None and rhs is not None and "expr" not in args:
            try:
                equiv = check_math_equivalence(str(lhs), str(rhs))
                return {
                    "ok": True,
                    "tool": "verify_math",
                    "equivalent": equiv,
                    "result": f"{lhs} {'==' if equiv else '!='} {rhs}",
                }
            except Exception as exc:
                return {"ok": False, "tool": "verify_math", "error": str(exc)}

        expr = str(args.get("expr") or args.get("code") or "").strip()
        try:
            raw_val = safe_eval_math(expr)
            return {
                "ok": True,
                "tool": "verify_math",
                "expr": expr,
                "result": _format_math_result(raw_val),
            }
        except Exception as exc:
            return {"ok": False, "tool": "verify_math", "expr": expr, "error": str(exc)}

    @staticmethod
    def _normalize_retrievability(raw_value: Any, default: float = 1.0) -> float:
        """Normalize FSRS retrievability from [0..100] int percentage or [0.0..1.0] float ratio into [0.0, 1.0]."""
        if raw_value is None or isinstance(raw_value, bool):
            return default
        if isinstance(raw_value, int):
            return max(0.0, min(1.0, float(raw_value) / 100.0))
        if isinstance(raw_value, str):
            clean = raw_value.strip().rstrip("%")
            if not clean:
                return default
            try:
                if "." not in clean and "e" not in clean.lower():
                    return max(0.0, min(1.0, float(int(clean)) / 100.0))
                val = float(clean)
            except ValueError:
                return default
        else:
            try:
                val = float(raw_value)
            except (TypeError, ValueError):
                return default
        if val < 0.0:
            return 0.0
        if val > 1.0:
            return min(1.0, val / 100.0)
        return val

    def _run_diagnose_gap(self, args: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        concept = str(args.get("concept") or ctx.get("concept") or "").strip()
        concept_low = concept.lower()
        user_id = str(ctx.get("user_id") or "guest_01").strip() or "guest_01"
        target_file = str(ctx.get("target_file") or "").strip()
        anchor_nodes = [str(c).strip() for c in (ctx.get("anchor_nodes") or []) if str(c).strip()]
        targets = list(dict.fromkeys([*( [concept] if concept else [] ), *anchor_nodes]))

        unlearned_prereqs: List[str] = []
        learned_prereqs: List[str] = []
        misconceptions: List[Dict[str, Any]] = []
        low_r_map: Dict[str, float] = {}
        due_misc_prereqs: set[str] = set()

        if self.graph_db is not None and targets:
            if hasattr(self.graph_db, "get_batch_prerequisites"):
                try:
                    batch = self.graph_db.get_batch_prerequisites(targets, user_id=user_id) or {}
                    for cid in targets:
                        entry = batch.get(cid) or {}
                        unlearned_prereqs.extend(str(x).strip() for x in (entry.get("unlearned") or []) if str(x).strip())
                        learned_prereqs.extend(str(x).strip() for x in (entry.get("learned") or []) if str(x).strip())
                except Exception:
                    pass
            elif hasattr(self.graph_db, "get_unlearned_prerequisites"):
                for cid in targets:
                    try:
                        unlearned_prereqs.extend(
                            str(x).strip() for x in (self.graph_db.get_unlearned_prerequisites(cid, user_id=user_id) or []) if str(x).strip()
                        )
                    except Exception:
                        pass

            if hasattr(self.graph_db, "get_cross_chapter_recall"):
                try:
                    recall = self.graph_db.get_cross_chapter_recall(user_id, targets, file_name=target_file) or {}
                    for m in recall.get("misconceptions") or []:
                        if isinstance(m, dict) and (m.get("concept") or m.get("detail")):
                            misconceptions.append({
                                "concept": str(m.get("concept") or ""),
                                "detail": str(m.get("detail") or ""),
                            })
                except Exception:
                    pass

            if hasattr(self.graph_db, "get_due_fsrs_cards"):
                try:
                    due_cards = self.graph_db.get_due_fsrs_cards(user_id, target_file, limit=50) or []
                    prereq_low = {p.lower() for p in [*unlearned_prereqs, *learned_prereqs] if p.lower() != concept_low}
                    for card in due_cards:
                        if not isinstance(card, dict):
                            continue
                        c_id = str(card.get("concept_id") or "").strip()
                        if not c_id or c_id.lower() == concept_low:
                            continue
                        is_prereq = c_id.lower() in prereq_low
                        has_misc = bool(card.get("has_misconception"))
                        if not (is_prereq or has_misc):
                            continue
                        retr = self._normalize_retrievability(card.get("retrievability"), default=1.0)
                        if has_misc:
                            due_misc_prereqs.add(c_id)
                        if retr < 0.70 or has_misc:
                            prev_r = low_r_map.get(c_id)
                            if prev_r is None or retr < prev_r:
                                low_r_map[c_id] = retr
                except Exception:
                    pass

        unique_unlearned = [c for c in dict.fromkeys(unlearned_prereqs) if c.lower() != concept_low]
        prereq_mis = [
            str(m["concept"]).strip()
            for m in misconceptions
            if str(m.get("concept") or "").strip() and str(m.get("concept") or "").strip().lower() != concept_low
        ]
        skipped_prereqs = [
            str(x).strip()
            for x in (ctx.get("skipped_prerequisites") or [])
            if str(x).strip() and str(x).strip().lower() != concept_low
        ]

        unlearned_set = set(unique_unlearned)
        skipped_set = set(skipped_prereqs)
        misc_set = set(prereq_mis) | due_misc_prereqs

        all_candidates = list(
            dict.fromkeys([*prereq_mis, *sorted(due_misc_prereqs), *unique_unlearned, *skipped_prereqs, *low_r_map.keys()])
        )

        def _severity_key(idx_and_cid: tuple[int, str]) -> tuple[int, float, int]:
            order_idx, cid = idx_and_cid
            if cid in misc_set:
                tier = 0
                eff_r = low_r_map.get(cid, 0.0)
            elif cid in unlearned_set:
                tier = 1
                eff_r = 0.0
            elif cid in skipped_set:
                tier = 2
                eff_r = low_r_map.get(cid, 0.5)
            else:
                tier = 3
                eff_r = low_r_map.get(cid, 0.69)
            return (tier, eff_r, order_idx)

        ranked_candidates = [
            cid for _, cid in sorted(enumerate(all_candidates), key=_severity_key)
        ]
        has_gap = len(ranked_candidates) > 0
        root_concept = ranked_candidates[0] if ranked_candidates else (concept or "Kiến thức nền tảng")
        return {
            "ok": True,
            "tool": "diagnose_gap",
            "concept": concept,
            "has_prerequisite_gap": has_gap,
            "root_concept": root_concept,
            "weak_prerequisites": ranked_candidates[:5],
            "prerequisite_retrievability": {k: round(v, 3) for k, v in low_r_map.items()},
            "misconceptions": misconceptions[:4],
            "recommended_action": "open_side_branch" if has_gap else "inline_scaffold",
        }

    def _run_lookup_section(self, args: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        query = str(args.get("query") or ctx.get("query") or "").strip()
        target_file = str(args.get("target_file") or ctx.get("target_file") or "").strip()
        exclude_section = str(args.get("exclude_section") or ctx.get("target_section") or "").strip()
        if not callable(self.lookup_fn):
            return {"ok": True, "tool": "lookup_section", "excerpt": ""}
        try:
            excerpt = self.lookup_fn(
                query=query,
                target_file=target_file,
                exclude_section=exclude_section,
            )
            return {
                "ok": True,
                "tool": "lookup_section",
                "query": query,
                "excerpt": str(excerpt or "")[:1800],
            }
        except Exception as exc:
            return {"ok": False, "tool": "lookup_section", "error": str(exc), "excerpt": ""}

    def _run_inspect_project_studio(self, args: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        """Read-only inspection of learner's Project Studio workspace, draft, and latest rubric review."""
        user_id = str(args.get("user_id") or ctx.get("user_id") or "guest_01").strip() or "guest_01"
        course_id = str(args.get("course_id") or ctx.get("course_id") or "").strip()
        milestone_id = str(args.get("milestone_id") or "").strip()
        language = str(args.get("language") or ctx.get("language") or "vi").strip()

        if not course_id and self.graph_db is not None and ctx.get("target_file"):
            tf = str(ctx.get("target_file") or "").strip()
            if tf.startswith("course::"):
                course_id = tf[len("course::"):].strip()
            elif hasattr(self.graph_db, "find_course_by_doc"):
                try:
                    found = self.graph_db.find_course_by_doc(tf)
                    if isinstance(found, dict):
                        course_id = str(found.get("course_id") or "").strip()
                except Exception:
                    pass

        if not course_id:
            return {
                "ok": False,
                "tool": "inspect_project_studio",
                "read_only": True,
                "error": "No active course_id available to inspect Project Studio.",
            }

        raw_ps: Optional[Dict[str, Any]] = None
        if callable(self.project_inspector_fn):
            try:
                raw_ps = self.project_inspector_fn(
                    user_id=user_id,
                    course_id=course_id,
                    milestone_id=milestone_id,
                    language=language,
                )
            except Exception as exc:
                return {"ok": False, "tool": "inspect_project_studio", "read_only": True, "error": str(exc)}
        elif self.graph_db is not None and hasattr(self.graph_db, "get_course"):
            try:
                course = self.graph_db.get_course(course_id)
                if isinstance(course, dict):
                    p_states = course.get("project_states")
                    if isinstance(p_states, dict) and isinstance(p_states.get(user_id), dict):
                        raw_ps = p_states[user_id]
                    elif isinstance(course.get("project_state"), dict):
                        raw_ps = course["project_state"]
            except Exception as exc:
                return {"ok": False, "tool": "inspect_project_studio", "read_only": True, "error": str(exc)}

        if not isinstance(raw_ps, dict):
            return {
                "ok": True,
                "tool": "inspect_project_studio",
                "read_only": True,
                "course_id": course_id,
                "enabled": False,
                "frozen": False,
                "has_workspace": False,
            }

        ws = raw_ps.get("workspace") if isinstance(raw_ps.get("workspace"), dict) else None
        if not ws:
            return {
                "ok": True,
                "tool": "inspect_project_studio",
                "read_only": True,
                "course_id": course_id,
                "enabled": bool(raw_ps.get("enabled", False)),
                "frozen": bool(raw_ps.get("frozen", False)),
                "has_workspace": False,
            }

        milestones = [m for m in (ws.get("milestones") or []) if isinstance(m, dict)]
        target_ms = None
        if milestone_id:
            target_ms = next((m for m in milestones if str(m.get("milestone_id") or "") == milestone_id), None)
        if target_ms is None and ws.get("active_milestone_id"):
            target_ms = next((m for m in milestones if str(m.get("milestone_id") or "") == str(ws.get("active_milestone_id"))), None)
        if target_ms is None and milestones:
            target_ms = milestones[0]

        active_ms_summary: Optional[Dict[str, Any]] = None
        if isinstance(target_ms, dict):
            delivs = [d for d in (target_ms.get("deliverables") or []) if isinstance(d, dict)]
            first_deliv = delivs[0] if delivs else {}
            draft_text = str(first_deliv.get("draft_content") or "")
            revs = [r for r in (target_ms.get("revisions") or []) if isinstance(r, dict)]
            latest_rev = revs[-1] if revs else None
            latest_rev_summary = None
            if isinstance(latest_rev, dict):
                crit_results = [c for c in (latest_rev.get("criteria_results") or []) if isinstance(c, dict)]
                unmet = [
                    {
                        "criterion_index": c.get("criterion_index"),
                        "criterion_text": str(c.get("criterion_text") or "")[:200],
                        "status": c.get("status"),
                        "feedback": str(c.get("feedback") or "")[:240],
                    }
                    for c in crit_results
                    if str(c.get("status") or "").lower() != "met"
                ]
                latest_rev_summary = {
                    "version": int(latest_rev.get("version") or len(revs)),
                    "passed": bool(latest_rev.get("passed", False)),
                    "unmet_criteria": unmet[:5],
                    "socratic_hint": str(latest_rev.get("socratic_hint") or "")[:300],
                }
            active_ms_summary = {
                "milestone_id": str(target_ms.get("milestone_id") or ""),
                "title": str(target_ms.get("title") or ""),
                "status": str(target_ms.get("status") or ""),
                "linked_chapter": str(target_ms.get("linked_chapter") or ""),
                "acceptance_criteria": [str(c) for c in (target_ms.get("acceptance_criteria") or [])][:6],
                "draft_char_count": len(draft_text),
                "draft_content": draft_text[:2000],
                "citations_count": len(first_deliv.get("citations") or []),
                "submission_count": len(revs),
                "latest_revision": latest_rev_summary,
            }

        return {
            "ok": True,
            "tool": "inspect_project_studio",
            "read_only": True,
            "course_id": course_id,
            "project_title": str(ws.get("title") or ""),
            "enabled": bool(raw_ps.get("enabled", False)),
            "frozen": bool(raw_ps.get("frozen", False)),
            "discipline": str(ws.get("discipline") or ""),
            "completion_percent": float(ws.get("completion_percent", 0.0) or 0.0),
            "milestones_total": len(milestones),
            "milestones_completed": sum(1 for m in milestones if str(m.get("status") or "") == "completed"),
            "building_blocks_count": len(ws.get("building_blocks") or []),
            "active_milestone": active_ms_summary,
        }
