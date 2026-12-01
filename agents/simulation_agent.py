"""Generative Interactive Micro-Lab Agent producing HTML5/Canvas parameter sandboxes."""

import json
import re
import uuid
from typing import Any, Dict, List

from agents.base import BaseAgent
from core.i18n import normalize_lang, tr
from core.schemas import AgentTask, BlackboardState, InteractiveSimulation, SimulationParameter
from runtime.protocols import parse_json_object


def _build_fallback_simulation(
    simulation_id: str,
    title: str,
    concept_id: str,
    description: str,
    language: str = "vi",
) -> InteractiveSimulation:
    """Build a reliable Light Studio HTML5 Canvas parameter explorer when offline or LLM fails."""
    lang = normalize_lang(language)
    safe_title = json.dumps(title or tr(lang, "Phòng Thí Nghiệm Tương Tác", "Interactive Experiment Lab"))
    safe_sim_id = json.dumps(simulation_id)
    params = [
        SimulationParameter(
            name="rate",
            label=tr(lang, "Tham số chính (α / Hệ số tỉ lệ)", "Primary Parameter (α / Scale)"),
            min_val=0.1,
            max_val=3.0,
            default_val=1.0,
            step=0.1,
        ),
        SimulationParameter(
            name="steps",
            label=tr(lang, "Số bước / Độ phân giải", "Steps / Resolution"),
            min_val=2,
            max_val=24,
            default_val=10,
            step=1,
        ),
        SimulationParameter(
            name="bias",
            label=tr(lang, "Độ dịch / Pha (β)", "Offset / Phase (β)"),
            min_val=-2.0,
            max_val=2.0,
            default_val=0.0,
            step=0.1,
        ),
    ]
    teacher_preset = {"rate": 1.8, "steps": 16, "bias": 0.4}
    lbl_rate = tr(lang, "Tham số α", "Parameter α")
    lbl_steps = tr(lang, "Số bước N", "Steps N")
    lbl_bias = tr(lang, "Độ dịch β", "Offset β")
    html_code = f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="UTF-8" />
<style>
  * {{ box-sizing: border-box; font-family: "Be Vietnam Pro", ui-sans-serif, system-ui, sans-serif; }}
  body {{ margin: 0; padding: 14px; background: #F8FAFC; color: #0B0D12; }}
  .wrap {{ display: grid; grid-template-columns: 1.55fr 1fr; gap: 14px; align-items: stretch; }}
  canvas {{ width: 100%; height: 252px; background: #FFFFFF; border: 1px solid #E2E7F0; border-radius: 12px; display: block; }}
  .panel {{ background: #FFFFFF; border: 1px solid #E2E7F0; border-radius: 12px; padding: 12px; display: flex; flex-direction: column; justify-content: space-between; }}
  h3 {{ margin: 0 0 8px 0; font-size: 13px; color: #0B0D12; font-weight: 700; }}
  label {{ display: block; font-size: 11px; color: #4B5565; margin-top: 8px; font-weight: 500; }}
  label span {{ font-family: "Fira Code", monospace; color: #1D4ED8; font-weight: 600; }}
  input[type=range] {{ width: 100%; accent-color: #1D4ED8; cursor: pointer; margin-top: 3px; }}
  .readout {{ margin-top: 10px; font-family: "Fira Code", monospace; font-size: 11px; color: #1E3A8A; background: #EFF6FF; border: 1px solid #BFDBFE; padding: 8px; border-radius: 8px; }}
</style>
</head>
<body>
<div class="wrap">
  <canvas id="labCanvas" width="540" height="252"></canvas>
  <div class="panel">
    <div>
      <h3 id="labTitle"></h3>
      <label>{lbl_rate}: <span id="v_rate">1.0</span>
        <input id="rate" type="range" min="0.1" max="3.0" step="0.1" value="1.0" />
      </label>
      <label>{lbl_steps}: <span id="v_steps">10</span>
        <input id="steps" type="range" min="2" max="24" step="1" value="10" />
      </label>
      <label>{lbl_bias}: <span id="v_bias">0.0</span>
        <input id="bias" type="range" min="-2.0" max="2.0" step="0.1" value="0.0" />
      </label>
    </div>
    <div class="readout" id="metrics"></div>
  </div>
</div>
<script>
document.getElementById("labTitle").textContent = {safe_title};
const SIM_ID = {safe_sim_id};
const canvas = document.getElementById("labCanvas");
const ctx = canvas.getContext("2d");

function draw() {{
  const rate = parseFloat(document.getElementById("rate").value);
  const steps = parseInt(document.getElementById("steps").value, 10);
  const bias = parseFloat(document.getElementById("bias").value);
  document.getElementById("v_rate").textContent = rate.toFixed(1);
  document.getElementById("v_steps").textContent = String(steps);
  document.getElementById("v_bias").textContent = bias.toFixed(1);

  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  ctx.strokeStyle = "#E2E7F0";
  ctx.lineWidth = 1;
  for (let gx = 40; gx < W - 20; gx += 48) {{
    ctx.beginPath(); ctx.moveTo(gx, 14); ctx.lineTo(gx, H - 24); ctx.stroke();
  }}
  ctx.strokeStyle = "#94A3B8";
  ctx.beginPath(); ctx.moveTo(20, H - 26); ctx.lineTo(W - 20, H - 26); ctx.moveTo(W / 2, 14); ctx.lineTo(W / 2, H - 14); ctx.stroke();

  const fn = (x) => 0.45 * rate * (x - bias) * (x - bias) + 0.35;
  ctx.strokeStyle = "#1D4ED8";
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  for (let px = 20; px <= W - 20; px += 4) {{
    const x = ((px - W / 2) / (W / 5.5));
    const py = H - 30 - fn(x) * 44;
    if (px === 20) ctx.moveTo(px, py); else ctx.lineTo(px, py);
  }}
  ctx.stroke();

  let curX = -2.1;
  const lr = Math.min(0.45, 0.08 * rate + 0.04);
  ctx.strokeStyle = "#0B0D12";
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  for (let i = 0; i <= steps; i++) {{
    const sx = W / 2 + curX * (W / 5.5);
    const sy = H - 30 - fn(curX) * 44;
    if (i === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
    ctx.fillStyle = i === steps ? "#15803D" : "#2563EB";
    ctx.beginPath(); ctx.arc(sx, sy, i === steps ? 4.5 : 3, 0, Math.PI * 2); ctx.fill();
    const grad = 0.9 * rate * (curX - bias);
    curX = Math.max(-2.6, Math.min(2.6, curX - lr * grad));
  }}

  document.getElementById("metrics").textContent =
    "x* = " + curX.toFixed(3) + " | f(x*) = " + fn(curX).toFixed(3) + " | lr = " + lr.toFixed(2);

  window.parent.postMessage({{
    type: "OMNI_SIMULATION_CHANGE",
    widget_id: SIM_ID,
    values: {{ rate, steps, bias, x_final: Number(curX.toFixed(3)), loss_final: Number(fn(curX).toFixed(3)) }}
  }}, "*");
}}

["rate", "steps", "bias"].forEach((id) => {{
  document.getElementById(id).addEventListener("input", draw);
}});

window.addEventListener("message", (event) => {{
  const msg = event && event.data;
  if (!msg || msg.type !== "OMNI_SET_PARAMS" || !msg.values) return;
  let updated = false;
  ["rate", "steps", "bias"].forEach((id) => {{
    if (msg.values[id] !== undefined && msg.values[id] !== null) {{
      const el = document.getElementById(id);
      if (el) {{
        el.value = String(msg.values[id]);
        updated = true;
      }}
    }}
  }});
  if (updated) draw();
}});

draw();
</script>
</body>
</html>"""
    return InteractiveSimulation(
        simulation_id=simulation_id,
        title=title or tr(lang, "Phòng Thí Nghiệm Khái Niệm Tương Tác", "Interactive Concept Micro-Lab"),
        concept_id=concept_id,
        description=description
        or tr(
            lang,
            "Điều chỉnh thanh trượt để quan sát trực quan sự biến thiên trên mô hình.",
            "Adjust the sliders to visually observe how the mathematical model responds.",
        ),
        html_code=html_code,
        parameters=params,
        teacher_preset=teacher_preset,
        challenge_prompt=tr(
            lang,
            "Thử kéo α ≈ 1.8 để quan sát đường hội tụ chạm đáy ổn định nhất.",
            "Drag α ≈ 1.8 to observe smooth convergence toward the minimum.",
        ),
        target_param="rate",
        target_value=1.8,
        target_tolerance=0.2,
    )


class SimulationAgent(BaseAgent):
    """Generates self-contained HTML5/Canvas parameter micro-labs for formulas & algorithms."""

    name = "simulation"
    role = "Interactive Simulation Lab Architect"
    goal = "Build an interactive HTML5 Canvas sandbox where learners manipulate parameters and observe live visual behavior."

    def run(self, task: AgentTask, blackboard: BlackboardState):
        section_label = blackboard.target_section or blackboard.lesson_goal or "Interactive Lab"
        sim_id = f"sim_{uuid.uuid4().hex[:10]}"
        lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        figures = list(blackboard.artifacts.get("visual_figures") or [])
        image_paths = [
            str(f.get("local_path"))
            for f in figures[:2]
            if isinstance(f, dict) and f.get("local_path")
        ]

        chat_llm = (
            getattr(self.llm_service, "chat_llm", None) or getattr(self.llm_service, "llm", None)
            if self.llm_service is not None
            else None
        )
        if chat_llm is None:
            sim = _build_fallback_simulation(
                sim_id,
                tr(lang, f"Mô phỏng trực quan: {section_label}", f"Visual Lab: {section_label}"),
                section_label,
                tr(
                    lang,
                    f"Điều chỉnh tham số để kiểm chứng trực quan hành vi toán học của {section_label}.",
                    f"Adjust the live sliders to visually explore and verify {section_label}.",
                ),
                language=lang,
            )
            blackboard.artifacts["interactive_simulation"] = sim.model_dump()
            summary = tr(
                lang,
                f"Đã tạo phòng thí nghiệm tương tác **{sim.title}** ({len(sim.parameters)} thanh trượt tham số).",
                f"Created interactive micro-lab **{sim.title}** ({len(sim.parameters)} live sliders).",
            )
            return self._build_result(task, summary, confidence=0.85, metadata={"simulation": sim.model_dump()})

        text_lang_rule = (
            "Write `title`, `description`, every parameter `label`, visible canvas labels, and `challenge_prompt` in crisp Academic English (<html lang=\"en\">)."
            if lang == "en"
            else "Viết `title`, `description`, từng `label` tham số, nhãn chữ trên canvas, và `challenge_prompt` bằng Tiếng Việt tự nhiên (<html lang=\"vi\">)."
        )
        challenge_desc = (
            "<1 short English discovery mission under 15 words>"
            if lang == "en"
            else "<1 short Vietnamese discovery mission under 15 words>"
        )
        system_prompt = (
            "You are SimulationAgent. Generate a self-contained single-file HTML5 + Canvas/SVG interactive micro-lab "
            "for the target mathematical formula, physics principle, or algorithm. Output ONLY valid JSON:\n"
            '{"title": "...", "concept_id": "...", "description": "...", '
            '"parameters": [{"name": "...", "label": "...", "min_val": 0, "max_val": 10, "default_val": 1, "step": 0.1, "unit": ""}], '
            '"teacher_preset": {"<param_name>": 1.8}, '
            f'"challenge_prompt": "{challenge_desc}", '
            '"target_param": "<first_param_name>", "target_value": 1.8, "target_tolerance": 0.2, '
            '"html_code": "<!DOCTYPE html>..."}\n'
            f"Language rule: {text_lang_rule}\n"
            "Rules for html_code:\n"
            "- Escape all newlines inside html_code as \\n so the output is strict single-object JSON.\n"
            "- Zero external CDN scripts/CSS. Use crisp Light Studio theme: body background #F8FAFC, text #0B0D12, white canvas/panel #FFFFFF with 1px solid #E2E7F0 border, accent Cobalt #1D4ED8 and Emerald #15803D, height ~252px.\n"
            "- Every slider input change MUST emit: "
            "window.parent.postMessage({type: 'OMNI_SIMULATION_CHANGE', widget_id: '" + sim_id + "', values: {...}}, '*').\n"
            "- Listen for window.addEventListener('message', (ev) => ...) so when ev.data?.type === 'OMNI_SET_PARAMS', sliders matching ev.data.values keys update their .value and immediately re-render and emit OMNI_SIMULATION_CHANGE."
        )
        human_prompt = (
            f"[SECTION]: {section_label}\n"
            f"[GOAL]: {blackboard.lesson_goal}\n"
            f"[MICRO CONTEXT]: {(blackboard.micro_context or '')[:1500]}\n"
            f"[MACRO CONTEXT]: {(blackboard.macro_context or '')[:2500]}\n"
            f"[TASK]: {task.instruction}"
        )

        try:
            raw = (
                self._llm_invoke_multimodal(system_prompt, human_prompt, image_paths=image_paths)
                if image_paths
                else self._llm_invoke_text(system_prompt, human_prompt)
            )
            parsed = parse_json_object(raw)
            html_code = str(parsed.get("html_code") or "").strip()
            if "<script" not in html_code.lower() or ("<canvas" not in html_code.lower() and "<svg" not in html_code.lower()):
                raise ValueError("Generated HTML lacked interactive canvas/svg + script.")

            params: List[SimulationParameter] = []
            for p in parsed.get("parameters") or []:
                if isinstance(p, dict) and p.get("name"):
                    params.append(SimulationParameter(
                        name=str(p["name"]),
                        label=str(p.get("label") or p["name"]),
                        min_val=float(p.get("min_val", 0.0)),
                        max_val=float(p.get("max_val", 10.0)),
                        default_val=float(p.get("default_val", 1.0)),
                        step=float(p.get("step", 0.1)),
                        unit=str(p.get("unit") or ""),
                    ))

            raw_preset = parsed.get("teacher_preset") if isinstance(parsed.get("teacher_preset"), dict) else {}
            teacher_preset: Dict[str, float] = {}
            for k, v in raw_preset.items():
                try:
                    teacher_preset[str(k)] = float(v)
                except (TypeError, ValueError):
                    pass
            target_param = str(parsed.get("target_param") or (params[0].name if params else ""))
            raw_tval = parsed.get("target_value")
            target_value: float | None = None
            if raw_tval is not None:
                try:
                    target_value = float(raw_tval)
                except (TypeError, ValueError):
                    target_value = None
            if target_value is None and params:
                first = params[0]
                target_value = round(first.min_val + 0.65 * (first.max_val - first.min_val), 2)
            if not teacher_preset and params and target_param:
                teacher_preset = {target_param: float(target_value or params[0].default_val)}
            try:
                tol = float(parsed.get("target_tolerance") or 0.15)
            except (TypeError, ValueError):
                tol = 0.15

            clean_desc = re.sub(
                r"^(?:\[(?:LÝ THUYẾT|SƯỜN Ý|BÀI TẬP|LECTURE|DEEP THEORY|EXERCISES|Pedagogical Context)[^\]]*\]\s*)+",
                "",
                str(parsed.get("description") or ""),
                flags=re.IGNORECASE | re.MULTILINE,
            ).strip()
            sim = InteractiveSimulation(
                simulation_id=sim_id,
                title=str(parsed.get("title") or tr(lang, f"Mô phỏng: {section_label}", f"Interactive Lab: {section_label}")),
                concept_id=str(parsed.get("concept_id") or section_label),
                description=clean_desc,
                html_code=html_code,
                parameters=params,
                teacher_preset=teacher_preset,
                challenge_prompt=str(
                    parsed.get("challenge_prompt")
                    or (
                        tr(
                            lang,
                            f"Kéo {target_param} tới ~{target_value} để quan sát trạng thái then chốt.",
                            f"Adjust {target_param} toward ~{target_value} to inspect the critical state.",
                        )
                        if target_param and target_value is not None
                        else ""
                    )
                ),
                target_param=target_param,
                target_value=target_value,
                target_tolerance=max(0.05, tol),
            )
        except Exception:
            sim = _build_fallback_simulation(
                sim_id,
                tr(lang, f"Mô phỏng trực quan: {section_label}", f"Interactive Lab: {section_label}"),
                section_label,
                tr(
                    lang,
                    f"Điều chỉnh tham số để kiểm chứng trực quan hành vi toán học của {section_label}.",
                    f"Adjust the live sliders to visually explore and verify {section_label}.",
                ),
                language=lang,
            )

        blackboard.artifacts["interactive_simulation"] = sim.model_dump()
        summary = tr(
            lang,
            f"Đã tạo phòng thí nghiệm tương tác **{sim.title}** — em hãy kéo các thanh trượt để kiểm chứng!",
            f"Built interactive micro-lab **{sim.title}** — drag the sliders to verify the dynamics!",
        )
        return self._build_result(task, summary, confidence=0.9, metadata={"simulation": sim.model_dump()})
