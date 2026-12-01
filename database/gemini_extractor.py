"""Gemini Multimodal Document Structure Extractor.

Extracts hierarchical document structure (PAPER, BOOK, SLIDE) directly from PDF bytes
using the google.genai SDK with structured JSON schemas.
"""

import logging
import os
import re
from typing import Any, Optional
from config.settings import settings
from core.schemas import DocumentStructure
from orchestrator.rate_limiter import (
    execute_with_rate_limit_and_retry,
    is_transient_llm_error,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are an expert document layout and academic curriculum analyzer.
Analyze the attached PDF document thoroughly.

Your objectives:
1. Classify the document_type into exactly one of:
   - 'SLIDE': Presentation slides, lecture slide decks, or keynotes.
   - 'PAPER': Academic papers, journal articles, technical reports, conference preprints.
   - 'BOOK': Textbooks, comprehensive coursebooks, manuals, multi-chapter books.
2. Extract the canonical document_title.
3. Detect the total_pages (1-based physical PDF pages).
4. Provide a concise 2-3 sentence pedagogical summary of the core subject matter.
5. Extract the complete hierarchical outline tree:
   - For 'SLIDE':
     * Each ChapterOrTopicNode represents a major Topic or Module.
     * Each SectionNode represents an atomic Slide (e.g. 'Slide 1: Introduction', 'Slide 2: Background') with exact 1-based start_page and end_page (typically start_page == end_page).
   - For 'PAPER':
     * Each ChapterOrTopicNode represents a Major Section (e.g. '1. Introduction', '2. Methodology', '3. Results').
     * SectionNodes represent secondary subsections (e.g. '2.1 Dataset', '2.2 Architecture').
   - For 'BOOK':
     * Each ChapterOrTopicNode represents a Chapter (e.g. 'Chapter 1: Foundations of Deep Learning').
     * Each SectionNode represents a Section (e.g. '1.1 Optimization Algorithms').
     * Each SubSectionNode represents a Subsection (e.g. '1.1.1 Stochastic Gradient Descent'). You MUST drill down to the subsection level for books.

Critical constraints:
- All page numbers must be 1-based physical PDF page numbers matching the document layout.
- Ensure 1 <= start_page <= end_page <= total_pages.
- Never invent sections or hallucinate non-existent page boundaries.
"""


class GeminiStructureExtractor:
    """Multimodal structure extractor leveraging Gemini Flash and structured schemas."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        client: Optional[Any] = None,
        key_pool: Optional[Any] = None,
    ):
        """Initialize the extractor with optional API key, model name, pre-configured client, or key pool."""
        self.api_key = (
            api_key
            or getattr(settings, "google_api_key", "")
            or os.environ.get("GOOGLE_API_KEY", "")
            or os.environ.get("GEMINI_API_KEY", "")
        )
        provider = str(getattr(settings, "llm_provider", "gemini") or "gemini").lower()
        cfg_model = str(getattr(settings, "llm_model_name", "") or "").strip()
        default_model = cfg_model if (provider == "gemini" and cfg_model) else "gemini-2.5-flash"
        self.model_name = str(model_name or default_model).strip() or "gemini-2.5-flash"
        self._client = client
        self._key_pool = key_pool

    def _get_client(self) -> Optional[Any]:
        """Obtain or initialize the google.genai Client."""
        if self._client is not None:
            return self._client
        key = str(self.api_key or os.environ.get("GOOGLE_API_KEY", "") or os.environ.get("GEMINI_API_KEY", "")).strip()
        if not key:
            return None
        try:
            from google import genai
            from google.genai import types

            try:
                self._client = genai.Client(
                    api_key=key,
                    http_options=types.HttpOptions(
                        retry_options=types.HttpRetryOptions(attempts=1)
                    ),
                )
            except TypeError:
                self._client = genai.Client(api_key=key)
            return self._client
        except Exception as exc:
            logger.warning(
                f"[GeminiStructureExtractor] Failed to initialize google.genai Client: {exc}"
            )
            return None

    def extract_structure(
        self,
        file_bytes: bytes,
        total_pages: Optional[int] = None,
    ) -> Optional[DocumentStructure]:
        """Extract hierarchical document outline from PDF bytes via Gemini multimodal vision.

        Returns:
            DocumentStructure if extraction succeeds; None if API key is missing,
            network fails, or quota (429) is exceeded.
        """
        if not file_bytes:
            logger.warning("[GeminiStructureExtractor] Empty PDF bytes provided.")
            return None

        if self._client is None and self._key_pool is not None:
            try:
                from google.genai import types

                pdf_part = types.Part.from_bytes(data=file_bytes, mime_type="application/pdf")
                prompt = SYSTEM_PROMPT
                if total_pages and total_pages > 0:
                    prompt += f"\nNote: The physical PDF has {total_pages} total pages."
                config = types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=DocumentStructure,
                    temperature=0.0,
                )

                def _pooled_call(pooled_client: Any, pooled_model: str) -> Any:
                    return pooled_client.models.generate_content(
                        model=pooled_model,
                        contents=[pdf_part, prompt],
                        config=config,
                    )

                response = self._key_pool.execute_gemini_genai(
                    _pooled_call,
                    op_name="gemini_structure_pool",
                )
                if response is None:
                    return None
                if hasattr(response, "parsed") and response.parsed is not None:
                    if isinstance(response.parsed, DocumentStructure):
                        return response.parsed
                    if isinstance(response.parsed, dict):
                        return DocumentStructure.model_validate(response.parsed)
                if hasattr(response, "text") and response.text:
                    clean_text = response.text.strip()
                    if clean_text.startswith("```"):
                        clean_text = re.sub(r"^```(?:json)?\s*", "", clean_text)
                        clean_text = re.sub(r"\s*```$", "", clean_text)
                    return DocumentStructure.model_validate_json(clean_text)
                return None
            except Exception as exc:
                logger.warning(
                    f"[GeminiStructureExtractor] Pooled extraction failed ({exc}); falling back to local processor."
                )
                return None

        client = self._get_client()
        if client is None:
            logger.info(
                "[GeminiStructureExtractor] No Google API key configured or client unavailable. Gracefully falling back to local processor."
            )
            return None

        try:
            from google.genai import types

            pdf_part = types.Part.from_bytes(data=file_bytes, mime_type="application/pdf")
            prompt = SYSTEM_PROMPT
            if total_pages and total_pages > 0:
                prompt += f"\nNote: The physical PDF has {total_pages} total pages."

            config = types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=DocumentStructure,
                temperature=0.0,
            )

            candidates = [self.model_name]
            if self.model_name != "gemini-2.5-flash":
                candidates.append("gemini-2.5-flash")

            last_exc: Optional[Exception] = None
            for cand_model in candidates:
                try:
                    logger.info(
                        f"[GeminiStructureExtractor] Calling {cand_model} for multimodal document structure extraction..."
                    )
                    response = execute_with_rate_limit_and_retry(
                        lambda m=cand_model: client.models.generate_content(
                            model=m,
                            contents=[pdf_part, prompt],
                            config=config,
                        ),
                        op_name=f"gemini_structure:{cand_model}",
                    )
                    if hasattr(response, "parsed") and response.parsed is not None:
                        if isinstance(response.parsed, DocumentStructure):
                            return response.parsed
                        if isinstance(response.parsed, dict):
                            return DocumentStructure.model_validate(response.parsed)

                    if hasattr(response, "text") and response.text:
                        clean_text = response.text.strip()
                        if clean_text.startswith("```"):
                            clean_text = re.sub(r"^```(?:json)?\s*", "", clean_text)
                            clean_text = re.sub(r"\s*```$", "", clean_text)
                        return DocumentStructure.model_validate_json(clean_text)
                except Exception as inner_exc:
                    last_exc = inner_exc
                    retryable, is_quota_429 = is_transient_llm_error(inner_exc)
                    msg_upper = str(inner_exc or "").upper()
                    is_auth_or_bad_req = bool(
                        re.search(
                            r"\b(400|401|403|404)\b|API_KEY_INVALID|UNAUTHENTICATED|PERMISSION_DENIED|INVALID_ARGUMENT",
                            msg_upper,
                        )
                    )
                    if is_auth_or_bad_req or (is_quota_429 and not retryable):
                        logger.warning(
                            f"[GeminiStructureExtractor] Model {cand_model} hit non-retryable/daily-quota error ({inner_exc}); aborting fallback."
                        )
                        break
                    logger.warning(
                        f"[GeminiStructureExtractor] Model {cand_model} failed ({inner_exc}); trying fallback if available."
                    )

            if last_exc is not None:
                raise last_exc
            logger.warning(
                "[GeminiStructureExtractor] Response did not contain parsed DocumentStructure or text."
            )
            return None

        except Exception as exc:
            logger.warning(
                f"[GeminiStructureExtractor] Error during multimodal extraction: {exc}. Gracefully falling back to local processor."
            )
            return None
