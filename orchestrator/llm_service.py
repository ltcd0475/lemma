import base64
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, model_validator
from config.settings import settings
from core.schemas import TeachingStep
from core.interfaces import ILLMService
from orchestrator.rate_limiter import execute_with_rate_limit_and_retry
from runtime.protocols import coerce_text_content, extract_json_object, parse_json_object

# ==========================================
# INGESTION SCHEMAS (UPDATED FOR GRAPH ONTOLOGY)
# ==========================================
class GraphNode(BaseModel):
    """Defines entities with canonical English identifier, friendly Vietnamese label, type, and summary."""
    name: str = Field(description="Canonical singular Academic English concept name (e.g., 'Gradient Descent')")
    name_vn: Optional[str] = Field(default=None, description="Concise friendly Vietnamese label for UI display")
    aliases: List[str] = Field(default_factory=list, description="Alternative English/Vietnamese aliases or acronyms")
    type: str = Field(default="concept", description="Type/category of the node (e.g., graph, matrix, concept, algorithm)")
    description: str = Field(default="", description="A very short description (1 sentence) of the concept based on the text")

    @model_validator(mode="before")
    @classmethod
    def _normalize_bilingual_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if not out.get("name"):
            out["name"] = out.get("name_en") or out.get("canonical_name") or out.get("id") or ""
        if out.get("name_vn") is None and out.get("display_label"):
            out["name_vn"] = out.get("display_label")
        if not out.get("type"):
            out["type"] = "concept"
        if out.get("description") is None:
            out["description"] = ""
        if not isinstance(out.get("aliases"), list):
            out["aliases"] = []
        return out

class GraphEdge(BaseModel):
    """Defines the relationships between GraphNodes."""
    source: str
    relation: str = Field(default="RELATES_TO", description="Strictly use: PREREQUISITE_OF, RELATES_TO, PART_OF, DESCRIBES")
    target: str


def _sanitize_kg_payload(raw_kg: Any) -> Dict[str, List[Dict[str, Any]]]:
    """Filter malformed graph items from live LLM JSON so valid extraction slices never drop."""
    kg = raw_kg if isinstance(raw_kg, dict) else {}
    nodes: List[Dict[str, Any]] = []
    for raw_n in kg.get("nodes") or []:
        if not isinstance(raw_n, dict):
            continue
        name = str(raw_n.get("name") or raw_n.get("name_en") or raw_n.get("canonical_name") or raw_n.get("id") or "").strip()
        if not name:
            continue
        nodes.append({
            **raw_n,
            "name": name,
            "type": str(raw_n.get("type") or "concept").strip() or "concept",
            "description": str(raw_n.get("description") or "").strip(),
            "aliases": [str(a).strip() for a in (raw_n.get("aliases") or []) if str(a).strip()]
            if isinstance(raw_n.get("aliases"), list)
            else [],
        })

    edges: List[Dict[str, Any]] = []
    for raw_e in kg.get("edges") or []:
        if not isinstance(raw_e, dict):
            continue
        src = str(raw_e.get("source") or "").strip()
        tgt = str(raw_e.get("target") or "").strip()
        if not src or not tgt:
            continue
        rel = str(raw_e.get("relation") or "RELATES_TO").strip() or "RELATES_TO"
        edges.append({"source": src, "relation": rel, "target": tgt})
    return {"nodes": nodes, "edges": edges}

class KnowledgeGraph(BaseModel):
    """Standard Ontology container for the DAG extraction task."""
    nodes: List[GraphNode]
    edges: List[GraphEdge]

class SectionExtraction(BaseModel):
    main_entities: List[str] = Field(default_factory=list, description="The main entities or primary objectives described in the section")
    teaching_roadmap: List[TeachingStep] = Field(default_factory=list, description="Optional legacy teaching roadmap")
    teaching_beats: List[Dict[str, Any]] = Field(default_factory=list, description="Semantic boundary anchors for adaptive teaching beats")
    knowledge_graph: KnowledgeGraph = Field(description="The extracted knowledge graph with nodes and edges")

# ==========================================
# LOCAL LLM SERVICE ORCHESTRATOR
# ==========================================
class LLMService(ILLMService):
    def __init__(self, llm: Any, chat_llm: Any, key_pool: Optional[Any] = None):
        """Initialize the service using injected LLM instances and optional rotating key pool."""
        self.llm = llm
        self.chat_llm = chat_llm
        self.key_pool = key_pool

    def _extract_json_from_text(self, text: str) -> str:
        """Delegate JSON object extraction to runtime.protocols with array fallback."""
        extracted = extract_json_object(text)
        if "{" in extracted and "}" in extracted:
            return extracted
        start_arr = extracted.find("[")
        end_arr = extracted.rfind("]")
        if start_arr != -1 and end_arr != -1 and end_arr > start_arr:
            return extracted[start_arr:end_arr + 1]
        return extracted

    def extract_section_curriculum_and_dag(self, section_text: str, existing_nodes: List[str] = None) -> Dict[str, Any]:
        """Perform AOT routing, Adaptive Beat Boundary Anchors, Ontology extraction, and Entity Tagging."""
        if existing_nodes is None: existing_nodes = []
        json_format = """
        {
            "main_entities": ["Canonical English Concept 1", "Canonical English Concept 2"],
            "teaching_beats": [
                {
                    "beat_id": "beat_1",
                    "title": "Tiêu đề chặng giảng ngắn gọn bằng tiếng Việt",
                    "title_en": "Concise English beat title",
                    "archetype": "intuition|definition_formula|derivation_proof|worked_example|algorithm_trace|comparison|synthesis",
                    "start_anchor": "Exact 6-10 consecutive words starting this beat in SOURCE TEXT",
                    "needs_simulation": false
                }
            ],
            "knowledge_graph": {
                "nodes": [
                    {"name": "Canonical English Concept", "name_vn": "Nhãn Tiếng Việt Thân Thiện", "aliases": ["Alias"], "type": "category", "description": "1-sentence summary"}
                ],
                "edges": [
                    {"source": "Canonical English Concept A", "relation": "RELATES_TO", "target": "Canonical English Concept B"}
                ]
            }
        }
        """

        existing_nodes_str = ", ".join(existing_nodes) if existing_nodes else "None"
        messages = [
            (
                "system",
                "You are an advanced Data Extraction API. Your sole purpose is to process textual information and output strictly valid JSON. Any conversational text, markdown outside of the JSON block, or hallucinated fields will cause a critical system failure. Always return a raw JSON object.",
            ),
            (
                "human",
                f"""
            Please analyze the provided textbook section and perform the following three extraction tasks:

            ### TASK 1: MAIN ENTITIES EXTRACTION
            - Identify the primary subjects, core concepts, or main objectives discussed in the text.
            - Use singular Canonical Academic English names (e.g., "Gradient Descent", "L1 Regularization") matching the node names below.

            ### TASK 2: ADAPTIVE TEACHING BEATS (NO VERBATIM RE-QUOTING)
            - Partition the section into 1 to 5 pedagogical beats (`teaching_beats`) depending on length and conceptual density.
            - NEVER split between a theorem/formula and its proof/derivation, and NEVER split a worked example in half.
            - For each beat, output `beat_id`, a friendly Vietnamese `title`, a concise Academic English `title_en`, `archetype` (`intuition`, `definition_formula`, `derivation_proof`, `worked_example`, `algorithm_trace`, `comparison`, or `synthesis`), `start_anchor` (exact 6-10 word substring from `[SOURCE TEXT TO ANALYZE]` where the beat begins), and `needs_simulation` (`true` if interactive sliders help visualize dynamics).

            ### TASK 3: BILINGUAL KNOWLEDGE GRAPH ONTOLOGY EXTRACTION
            - Extract `nodes` and `edges`.
            - Nodes:
              * `name`: Singular Canonical Academic English identifier (e.g., "Gaussian Elimination", "Stochastic Gradient Descent"). NEVER merge distinct sibling variants (e.g., keep L1 vs L2, 1D vs 2D, Gauss vs Gauss-Jordan, Forward vs Backward separate!).
              * `name_vn`: Concise, natural Vietnamese display label for students (e.g., "Khử Gauss", "Hạ Gradient ngẫu nhiên").
              * `aliases`: Alternative terms, abbreviations, or synonyms.
              * `type`: Logical category; `description`: 1-sentence summary.
            - Edges: Allowed relations: PREREQUISITE_OF, RELATES_TO, PART_OF, DESCRIBES, VERSUS, EXEMPLIFIES, APPLIED_IN. Use VERSUS between contrasting sibling concepts.
            
            [CRITICAL LINKING RULE]: 
            You are provided with canonical English concepts already extracted from previous sections. 
            If a concept matches or is synonymous with an item in [EXISTING KNOWLEDGE GRAPH NODES], reuse that exact canonical English name.
            If the text implies a relationship between a new concept and an existing concept, CREATE AN EDGE connecting them.

            ---
            [EXISTING KNOWLEDGE GRAPH NODES]:
            {existing_nodes_str}

            [SOURCE TEXT TO ANALYZE]:
            {section_text}
            ---

            ### STRICT JSON FORMAT INSTRUCTIONS:
            You MUST wrap your entire response exactly in the following JSON structure. Do NOT add any conversational text before or after the JSON.

            {json_format}
            """,
            ),
        ]

        print("\n[*] Invoking LLM for Adaptive Beats, Entities, and DAG Ontology Extraction...")
        raw_response = self.llm.invoke(messages)
        raw_content = coerce_text_content(raw_response)

        try:
            parsed_dict = parse_json_object(raw_content)
            parsed_dict["knowledge_graph"] = _sanitize_kg_payload(parsed_dict.get("knowledge_graph"))
            validated_data = SectionExtraction(**parsed_dict)
            return validated_data.model_dump()
        except Exception as e:
            print(f"[!] JSON Parse Error (LLM Format Hallucination): {e}")
            print(f"RAW OUTPUT:\n{raw_content}")
            return {"main_entities": [], "teaching_roadmap": [], "teaching_beats": [], "knowledge_graph": {"nodes": [], "edges": []}}

    def plan_section_beats(self, full_section_text: str, section_title: str = "") -> List[Dict[str, Any]]:
        """Stitch-Then-Segment pass: place semantic beat boundaries over a stitched multi-window section."""
        clean_text = str(full_section_text or "").strip()
        if not clean_text:
            return []
        messages = [
            (
                "system",
                "You are a Strict Curriculum Boundary Planner. Output ONLY a valid JSON object with key 'teaching_beats'. Never re-copy full paragraphs.",
            ),
            (
                "human",
                f"""
            Analyze the complete stitched Markdown of section '{section_title or "Section"}' below and segment it into 2 to 6 sequential pedagogical beats (`teaching_beats`) for deep classroom teaching.

            STRICT BOUNDARY RULES:
            1. NEVER place a boundary between a Definition/Theorem/Formula and its immediate Proof/Derivation.
            2. NEVER split a Worked Example, Case Study, or Algorithm Dry-Run in half.
            3. Keep each beat roughly 1.5 to 3.5 pages (~2,500 to 4,500 characters) so the professor can derive every equation line-by-line without summarizing.
            4. `start_anchor` MUST be an EXACT verbatim 6-to-12 word substring copied from the start of that beat in [STITCHED SECTION MARKDOWN] (Beat 1 starts at the very beginning).

            [STITCHED SECTION MARKDOWN]:
            {clean_text[:48000]}

            Return strictly valid JSON:
            {{
                "teaching_beats": [
                    {{
                        "beat_id": "beat_1",
                        "title": "Tiêu đề chặng giảng ngắn gọn tiếng Việt",
                        "title_en": "Concise English beat title",
                        "archetype": "intuition|definition_formula|derivation_proof|worked_example|algorithm_trace|comparison|synthesis",
                        "start_anchor": "Exact 6-12 words starting this beat",
                        "needs_simulation": false
                    }}
                ]
            }}
            """,
            ),
        ]
        try:
            raw_response = self.llm.invoke(messages)
            parsed = parse_json_object(coerce_text_content(raw_response))
            beats = parsed.get("teaching_beats")
            return [dict(b) for b in beats if isinstance(b, dict)] if isinstance(beats, list) else []
        except Exception as exc:
            print(f"[!] plan_section_beats fallback: {exc}")
            return []

    def generate_hypothetical_questions(self, section_text: str, num_questions: int = 6) -> List[Dict[str, str]]:
        """Generate bilingual FAQ-style questions and concise answers for HyDE retrieval."""
        vi_count = max(1, (int(num_questions or 6) + 1) // 2)
        en_count = max(1, int(num_questions or 6) - vi_count)
        messages = [
            (
                "system",
                "YOU ARE A STRICT DATA EXTRACTION API. Output ONLY a valid JSON object. No extra text.",
            ),
            (
                "human",
                f"""
            Generate {int(num_questions or 6)} bilingual FAQ questions and concise answers (Key Knowledge) grounded ONLY in the text:
            - {vi_count} pairs in natural academic Vietnamese (optionally keeping canonical English terms in parentheses).
            - {en_count} pairs in clear Academic English so English queries match accurately.
            Each `key_knowledge` should be a 1-2 sentence technical summary answering the question accurately.

            [SOURCE TEXT]: 
            {section_text}

            [REQUIRED JSON FORMAT]:
            {{
                "qa_pairs": [
                    {{"question": "Khái niệm X hoạt động như thế nào?", "key_knowledge": "X là phương pháp dùng để..."}},
                    {{"question": "How does X work mathematically?", "key_knowledge": "X computes ... via ..."}}
                ]
            }}
            """,
            ),
        ]

        raw_response = self.llm.invoke(messages)
        raw_content = coerce_text_content(raw_response)

        try:
            parsed_dict = parse_json_object(raw_content)
            return parsed_dict.get("qa_pairs", [])
        except Exception as e:
            print(f"[!] Question Generation Error: {e}")
            return []

    def generate_source_briefing(self, file_name: str, full_text: str, language: str = "vi") -> tuple[Dict, Any]:
        """Generate a high-level briefing based on the full document content in 'vi' or 'en'."""
        is_en = str(language or "").strip().lower().startswith("en")
        lang_rule = (
            "Write `synopsis`, EVERY item in `key_themes`, and `podcast_script` in crisp Academic English."
            if is_en
            else "Viết `synopsis`, từng mục trong `key_themes`, và `podcast_script` bằng Tiếng Việt học thuật tự nhiên (giữ thuật ngữ tiếng Anh chuẩn trong ngoặc khi cần)."
        )
        prompt = f"""
        You are an expert academic researcher. Based on the FULL CONTENT of the document '{file_name}' provided below, generate a comprehensive 'Source Briefing'.
        Everything must be grounded in the text. Do NOT hallucinate.
        {lang_rule}
        
        [FULL DOCUMENT CONTENT]:
        {full_text[:100000]}
        
        Return ONLY a JSON object:
        {{
            "synopsis": "...",
            "key_themes": ["...", "..."],
            "podcast_script": "..."
        }}
        """
        try:
            raw_response = self.llm.invoke(prompt)
            content = coerce_text_content(raw_response)

            try:
                data = parse_json_object(content)
                return data, None
            except (json.JSONDecodeError, ValueError):
                return {}, f"Briefing JSON Error. AI output was: {content[:200]}..."
        except Exception as e:
            return {}, f"Briefing LLM Error: {str(e)}"

    def rerank_candidate_questions(self, user_query: str, candidates: List[Dict[str, str]]) -> List[str]:
        """Identify the 1-2 hypothetical questions most semantically similar to the user query."""
        if not candidates:
            return []
            
        candidates_str = json.dumps(candidates, ensure_ascii=False, indent=2)
        
        messages = [
            (
                "system",
                "You are a strict semantic matching API. Your job is to select the candidate question that best matches the intent of the User Query. Return ONLY a valid JSON object. No markdown formatting outside the JSON block. Do not converse.",
            ),
            (
                "human",
                f"""
            [USER QUERY]:
            {user_query}
            
            [CANDIDATE QUESTIONS]:
            {candidates_str}
            
            Find the 1 or 2 candidates that best match the intent of the User Query. 
            If multiple candidates point to the same parent_id, only include that parent_id once.
            
            [REQUIRED JSON FORMAT]:
            {{
                "best_parent_ids": ["id_1", "id_2"]
            }}
            """,
            ),
        ]
        
        try:
            raw_response = self.llm.invoke(messages)
            parsed_dict = parse_json_object(coerce_text_content(raw_response))
            ids = parsed_dict.get("best_parent_ids", [])
            if not ids and candidates:
                return [candidates[0].get("parent_id", "")]
            return list(dict.fromkeys(ids))  # Deduplicate while preserving order
        except Exception as e:
            print(f"[!] Rerank Error: {e}")
            if candidates:
                return [candidates[0].get("parent_id", "")]
            return []

    def analyze_section_multimodal(
        self,
        section_text: str,
        *,
        pdf_slice_bytes: Optional[bytes] = None,
        image_paths: Optional[List[str]] = None,
        start_page: int = 1,
        existing_nodes: Optional[List[str]] = None,
        subsection_titles: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Run a 1-pass multimodal extraction over a PDF section slice or section images.

        Returns rich LaTeX Markdown, figure bounding boxes + semantic hotspots (0..1000),
        curriculum roadmap, Knowledge Graph nodes/edges, and HyDE FAQ pairs in one call.
        Returns None when Google API credentials are unavailable or no visual payload exists.
        """
        if not pdf_slice_bytes and not image_paths:
            return None

        client = getattr(self, "_vision_client", None)
        use_key_pool = client is None and getattr(self, "key_pool", None) is not None
        if client is None and not use_key_pool:
            api_key = str(
                getattr(settings, "google_api_key", "")
                or os.environ.get("GOOGLE_API_KEY", "")
                or os.environ.get("GEMINI_API_KEY", "")
            ).strip()
            if not api_key:
                return None
            try:
                from google import genai
                from google.genai import types

                try:
                    client = genai.Client(
                        api_key=api_key,
                        http_options=types.HttpOptions(
                            retry_options=types.HttpRetryOptions(attempts=1)
                        ),
                    )
                except TypeError:
                    client = genai.Client(api_key=api_key)
                self._vision_client = client
            except Exception:
                return None

        try:
            from google.genai import types

            parts: List[Any] = []
            if pdf_slice_bytes:
                parts.append(types.Part.from_bytes(data=pdf_slice_bytes, mime_type="application/pdf"))
            for img_path in (image_paths or [])[:4]:
                path_obj = Path(img_path)
                if path_obj.exists() and path_obj.is_file():
                    suffix = path_obj.suffix.lower().lstrip(".") or "png"
                    mime = "image/jpeg" if suffix in {"jpg", "jpeg"} else f"image/{suffix}"
                    parts.append(types.Part.from_bytes(data=path_obj.read_bytes(), mime_type=mime))

            if not parts:
                return None

            existing_nodes_str = ", ".join(existing_nodes or []) if existing_nodes else "None"
            subsection_hint = (
                f"\n   - Preserve exact level-3 Markdown headings ('### <Title>') at the boundary of each subsection in this slice: {json.dumps(subsection_titles, ensure_ascii=False)}."
                if subsection_titles
                else ""
            )
            prompt = f"""
You are a Multimodal Academic Curriculum & Spatial Grounding Engine.
Inspect the attached pages/images for this section (first physical page in this slice = page {start_page}) alongside the extracted text below.

Perform ALL 5 tasks in ONE valid JSON response:
1. "rich_markdown": Reconstruct the COMPLETE educational content of this section into clean Markdown without dropping details.
   - Convert ALL mathematical equations/symbols into valid KaTeX LaTeX ($...$ inline, $$...$$ block).
   - Convert ALL tables into clean Markdown tables.{subsection_hint}
2. "figures": Detect EVERY visual figure, diagram, chart, architecture schematic, or large equation box visible in the attached pages/images.
   - "title": concise title (e.g. "Hình 1: Kiến trúc Transformer").
   - "caption": 1-sentence description of what the figure illustrates.
   - "page_offset": 1-based page index INSIDE this attached slice ONLY (1 for first page of slice, 2 for second, etc.; NEVER use the global textbook page number).
   - "box_2d": tight normalized bounding box [ymin, xmin, ymax, xmax] on 0..1000 scale on that page enclosing the whole diagram, axes, and labels cleanly without bleeding into surrounding body prose.
   - "hotspots": list of key semantic sub-components inside that figure, each with {{"id": "hs_1", "label": "...", "box_2d": [ymin, xmin, ymax, xmax]}} normalized 0..1000 on the SAME full-page coordinate frame inside the parent figure's `box_2d`.
3. "main_entities": singular Canonical Academic English concept names in this section.
4. "teaching_beats": 1 to 4 semantic teaching beat anchors [{{"beat_id": "beat_1", "title": "Tiêu đề chặng tiếng Việt", "title_en": "Concise English beat title", "archetype": "intuition|definition_formula|derivation_proof|worked_example|algorithm_trace|comparison|synthesis", "start_anchor": "Exact 6-10 words starting this beat in rich_markdown", "needs_simulation": false}}] (NEVER split mid-proof or mid-example).
5. "knowledge_graph": {{"nodes": [{{"name": "Canonical Singular English Name", "name_vn": "Nhãn Tiếng Việt Thân Thiện", "aliases": ["..."], "type": "...", "description": "..."}}], "edges": [{{"source": "Canonical English A", "relation": "PREREQUISITE_OF|RELATES_TO|PART_OF|DESCRIBES|VERSUS|EXEMPLIFIES|APPLIED_IN", "target": "Canonical English B"}}]}}
   Keep contrasting sibling variants separate (L1 vs L2, 1D vs 2D, Gauss vs Gauss-Jordan, Forward vs Backward) and link them with VERSUS.
   Reuse exact existing names from [{existing_nodes_str}] when matching.
6. "qa_pairs": 6 concise bilingual HyDE FAQ pairs (3 natural Vietnamese + 3 Academic English) [{{"question": "...", "key_knowledge": "..."}}] (keeping canonical English terms in parentheses inside Vietnamese pairs).

[RAW TEXT HINT]:
{section_text[:16000]}

Return strictly valid JSON only with keys:
rich_markdown, figures, main_entities, teaching_beats, knowledge_graph, qa_pairs.
"""
            parts.append(prompt)

            provider = str(getattr(settings, "llm_provider", "gemini") or "gemini").lower()
            configured_model = str(getattr(settings, "llm_model_name", "") or "").strip()
            model_name = configured_model if (provider == "gemini" and configured_model) else "gemini-4-hydrogen"

            raw_text = ""
            if use_key_pool:
                ing_prov, ing_mod = self.key_pool.resolve_role_target("ingestion")
                # Direct PyMuPDF pdf_slice_bytes dispatch for OpenAI (GPT-6) & Claude (5.5) when selected
                if ing_prov in {"openai", "claude"} and self.key_pool.count_usable_keys(ing_prov) > 0:
                    mm_blocks: List[Dict[str, Any]] = []
                    if pdf_slice_bytes:
                        mm_blocks.append({
                            "type": "file",
                            "source_type": "base64",
                            "mime_type": "application/pdf",
                            "data": base64.b64encode(pdf_slice_bytes).decode("ascii"),
                            "filename": f"slice_p{start_page}.pdf",
                        })
                    for img_path in (image_paths or [])[:4]:
                        p_obj = Path(img_path)
                        if p_obj.exists() and p_obj.is_file():
                            suf = p_obj.suffix.lower().lstrip(".") or "png"
                            m_type = "image/jpeg" if suf in {"jpg", "jpeg"} else f"image/{suf}"
                            b64_img = base64.b64encode(p_obj.read_bytes()).decode("ascii")
                            mm_blocks.append({"type": "image_url", "image_url": {"url": f"data:{m_type};base64,{b64_img}"}})
                    mm_blocks.append({"type": "text", "text": prompt})
                    lc_res = self.llm.invoke([("human", mm_blocks)])
                    raw_text = coerce_text_content(lc_res)
                else:
                    config = types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.0,
                    )
                    response = self.key_pool.execute_gemini_genai(
                        lambda pooled_client, pooled_model: pooled_client.models.generate_content(
                            model=ing_mod if ing_prov == "gemini" else pooled_model,
                            contents=parts,
                            config=config,
                        ),
                        op_name="gemini_vision_pool",
                    )
                    if response is not None:
                        raw_text = str(getattr(response, "text", "") or "")
                    elif self.key_pool.vision_fallback_enabled:
                        # Borrow OpenAI / Claude for PDF slice extraction when no Gemini key is configured
                        for fb_prov in ("openai", "claude"):
                            if self.key_pool.count_usable_keys(fb_prov) > 0:
                                from orchestrator.key_pool import PROVIDER_CATALOG, build_raw_langchain_model

                                fb_mod = PROVIDER_CATALOG[fb_prov]["default_model"]
                                mm_blocks_fb: List[Dict[str, Any]] = []
                                if pdf_slice_bytes:
                                    mm_blocks_fb.append({
                                        "type": "file",
                                        "source_type": "base64",
                                        "mime_type": "application/pdf",
                                        "data": base64.b64encode(pdf_slice_bytes).decode("ascii"),
                                        "filename": f"slice_p{start_page}.pdf",
                                    })
                                mm_blocks_fb.append({"type": "text", "text": prompt})
                                fb_res = self.key_pool.execute_with_pool(
                                    fb_prov,
                                    lambda slot, p=fb_prov, m=fb_mod: build_raw_langchain_model(
                                        provider=p, model_name=m, api_key=slot.api_key, temperature=0.0, max_tokens=4096, json_mode=True
                                    ).invoke([("human", mm_blocks_fb)]),
                                    op_name=f"{fb_prov}_pdf_slice_fallback",
                                )
                                raw_text = coerce_text_content(fb_res)
                                break
            else:
                config = types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.0,
                )
                response = execute_with_rate_limit_and_retry(
                    lambda: client.models.generate_content(
                        model=model_name,
                        contents=parts,
                        config=config,
                    ),
                    op_name=f"gemini_vision:{model_name}",
                )
                raw_text = str(getattr(response, "text", "") or "")
            if not raw_text:
                return None

            parsed = parse_json_object(raw_text)
            validated = SectionExtraction(
                main_entities=[str(e).strip() for e in (parsed.get("main_entities") or []) if str(e).strip()],
                teaching_roadmap=[r for r in (parsed.get("teaching_roadmap") or []) if isinstance(r, dict)],
                teaching_beats=[b for b in (parsed.get("teaching_beats") or []) if isinstance(b, dict)],
                knowledge_graph=_sanitize_kg_payload(parsed.get("knowledge_graph")),
            )
            result = validated.model_dump()
            result["rich_markdown"] = str(parsed.get("rich_markdown") or "").strip()
            result["figures"] = list(parsed.get("figures") or [])
            result["qa_pairs"] = list(parsed.get("qa_pairs") or [])
            return result
        except Exception as exc:
            print(f"[!] Multimodal section extraction fallback: {exc}")
            return None