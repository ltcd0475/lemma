"""Multimodal Document Router & Ingestion Engine.

Routes documents by format (.pdf, .pptx, .docx, .md, .txt) and document type
(PAPER, BOOK, SLIDE), utilizing Gemini Multimodal Vision, deterministic page bounds
validation, and fallback to local typographic processors.
"""

import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple, Union

from core.schemas import DocumentStructure, DocumentType, SubSectionNode
from database.document_processor import MathAwareDocumentProcessor, sub_chunk_section
from database.gemini_extractor import GeminiStructureExtractor
from database.page_validator import PageBoundsValidator
from database.ppt_ole_parser import extract_ppt_ole_slides

logger = logging.getLogger(__name__)
_UNSET = object()


class DocumentRouter:
    """Central traffic controller for document processing and hierarchical chunking."""

    def __init__(
        self,
        gemini_extractor: Any = _UNSET,
        page_validator: Optional[PageBoundsValidator] = None,
        fallback_processor: Optional[MathAwareDocumentProcessor] = None,
        asset_store: Optional[Any] = None,
    ):
        """Initialize the router with extractor, page validator, fallback processor, and asset store."""
        self.gemini_extractor = (
            GeminiStructureExtractor() if gemini_extractor is _UNSET else gemini_extractor
        )
        self.page_validator = page_validator or PageBoundsValidator()
        self.fallback_processor = fallback_processor or MathAwareDocumentProcessor()
        self.asset_store = asset_store

    @staticmethod
    def _table_to_markdown(rows: List[List[str]]) -> str:
        """Convert matrix of cell strings into a Markdown table."""
        cleaned_rows = [[str(cell or "").replace("\n", " ").replace("|", "\\|").strip() for cell in row] for row in rows]
        if not cleaned_rows:
            return ""
        col_count = max(len(r) for r in cleaned_rows)
        if col_count == 0:
            return ""
        normalized = [r + [""] * (col_count - len(r)) for r in cleaned_rows]
        header = "| " + " | ".join(normalized[0]) + " |"
        sep = "| " + " | ".join(["---"] * col_count) + " |"
        body = ["| " + " | ".join(r) + " |" for r in normalized[1:]]
        return "\n".join([header, sep, *body])

    @staticmethod
    def _sort_pptx_shapes(shapes: Any) -> List[Any]:
        """Sort PowerPoint shapes top-to-bottom, left-to-right to preserve visual reading order."""
        shape_list = list(shapes or [])
        return sorted(
            shape_list,
            key=lambda s: (
                int(getattr(s, "top", 0) or 0),
                int(getattr(s, "left", 0) or 0),
            ),
        )

    def _extract_pptx_shapes_recursive(
        self,
        shapes: Any,
        *,
        slide_idx: int,
        filename: str,
        title_shape: Any,
        body_lines: List[str],
        figures_out: List[Dict[str, Any]],
    ) -> None:
        """Recursively collect text, Markdown tables, grouped shapes, and embedded images from PPTX slides."""
        for shape in self._sort_pptx_shapes(shapes):
            if shape == title_shape:
                continue
            if hasattr(shape, "shapes"):
                self._extract_pptx_shapes_recursive(
                    shape.shapes,
                    slide_idx=slide_idx,
                    filename=filename,
                    title_shape=None,
                    body_lines=body_lines,
                    figures_out=figures_out,
                )
                continue
            if getattr(shape, "has_table", False):
                try:
                    rows = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
                    md_table = self._table_to_markdown(rows)
                    if md_table:
                        body_lines.append(md_table)
                except Exception:
                    pass
                continue
            if hasattr(shape, "image") and self.asset_store is not None:
                try:
                    blob = shape.image.blob
                    ext = shape.image.ext
                    if blob:
                        fig_idx = len(figures_out) + 1
                        fig_id = f"slide_{slide_idx}_fig_{fig_idx}"
                        image_url, local_path = self.asset_store.save_image_bytes(blob, ext, filename, fig_id)
                        figures_out.append({
                            "figure_id": fig_id,
                            "title": f"Hình {fig_idx} (Slide {slide_idx})",
                            "caption": "",
                            "image_url": image_url,
                            "local_path": local_path,
                            "page_number": slide_idx,
                            "hotspots": [],
                        })
                except Exception:
                    pass
                continue
            if hasattr(shape, "text") and shape.text.strip():
                body_lines.append(shape.text.strip())

    @staticmethod
    def _extract_docx_paragraph_text(p_elem: Any, paragraph_obj: Any) -> str:
        """Extract paragraph text including inline Word OMML math (<m:oMath>) as $...$."""
        has_omath = any(el.tag.endswith("}oMath") for el in p_elem.iter())
        if not has_omath:
            return paragraph_obj.text.strip()

        parts: List[str] = []
        for child in p_elem:
            if child.tag.endswith("}oMath") or child.tag.endswith("}oMathPara"):
                math_tokens = [node.text for node in child.iter() if node.tag.endswith("}t") and node.text]
                expr = "".join(math_tokens).strip()
                if expr:
                    parts.append(f" ${expr}$ ")
            elif child.tag.endswith("}r"):
                run_tokens = [node.text for node in child.iter() if node.tag.endswith("}t") and node.text]
                if run_tokens:
                    parts.append("".join(run_tokens))
        combined = "".join(parts).strip()
        return combined or paragraph_obj.text.strip()

    def process_document(
        self,
        content_or_bytes: Union[str, bytes, None] = None,
        file_path: Optional[str] = None,
        file_bytes: Optional[bytes] = None,
        filename: str = "",
        content: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
        """Route and process a document into pedagogical chunks and Table of Contents.

        Supports:
        - PPTX: python-pptx slide-by-slide + speaker notes.
        - DOCX: python-docx native headings hierarchy.
        - PDF: Gemini Multimodal Vision + PageBoundsValidator -> Type-specific slicing (SLIDE, PAPER, BOOK).
        - Markdown/Text/Fallbacks: Local typographic processor.

        Returns:
            Tuple containing:
            - final_documents: List of dicts with 'page_content' and 'metadata'.
            - toc_tree: Dict mapping parent headers to lists of sections.
        """
        resolved_filename = filename or ""
        if not resolved_filename and file_path:
            resolved_filename = os.path.basename(file_path)

        resolved_bytes = file_bytes
        resolved_content = content or (content_or_bytes if isinstance(content_or_bytes, str) else None)

        if resolved_bytes is None and isinstance(content_or_bytes, bytes):
            resolved_bytes = content_or_bytes

        # Read bytes from file path if available
        if resolved_bytes is None and file_path and os.path.exists(file_path) and os.path.isfile(file_path):
            try:
                with open(file_path, "rb") as f:
                    resolved_bytes = f.read()
            except Exception as read_err:
                logger.warning(f"[DocumentRouter] Could not read file from path {file_path}: {read_err}")

        # Check for base64 or path in string content
        ext = os.path.splitext(resolved_filename)[1].lower() if resolved_filename else ""

        if resolved_bytes is None and resolved_content:
            if os.path.exists(resolved_content) and os.path.isfile(resolved_content):
                try:
                    with open(resolved_content, "rb") as f:
                        resolved_bytes = f.read()
                    if not resolved_filename:
                        resolved_filename = os.path.basename(resolved_content)
                        ext = os.path.splitext(resolved_filename)[1].lower()
                except Exception:
                    pass
            elif ext in (".pdf", ".docx", ".pptx", ".ppt"):
                import base64

                clean_str = resolved_content.strip()
                if clean_str.startswith("data:") and ";base64," in clean_str:
                    clean_str = clean_str.split(";base64,")[1]
                try:
                    decoded = base64.b64decode(clean_str, validate=True)
                    if len(decoded) > 0:
                        resolved_bytes = decoded
                except Exception:
                    resolved_bytes = resolved_content.encode("latin1", errors="replace")

        # Route by file extension
        if ext == ".ppt" and resolved_bytes:
            return self._process_ppt(resolved_bytes, resolved_filename)

        if ext == ".pptx" and resolved_bytes:
            return self._process_pptx(resolved_bytes, resolved_filename)

        if ext == ".docx" and resolved_bytes:
            return self._process_docx(resolved_bytes, resolved_filename)

        if ext == ".pdf" and resolved_bytes:
            return self._process_pdf(resolved_bytes, resolved_filename)

        # Fallback to local processor for markdown, text, or non-binary content
        text_to_process = resolved_content
        if text_to_process is None and resolved_bytes:
            text_to_process = resolved_bytes.decode("utf-8", errors="replace")

        clean_md = self.fallback_processor.convert_to_markdown(
            content_or_bytes=text_to_process,
            file_path=file_path,
            file_bytes=resolved_bytes,
            filename=resolved_filename,
        )
        return self.fallback_processor.process_markdown(clean_md)

    @staticmethod
    def _prepend_section_heading(title: str, body: str) -> str:
        """Preserve meaningful section/slide titles inside body text after context stripping."""
        t = (title or "").strip()
        b = (body or "").strip()
        if not b:
            return f"## {t}" if t else ""
        if not t or re.match(r"^Slide\s+\d+$", t, re.IGNORECASE):
            return b
        clean_t = re.sub(r"^Slide\s+\d+\s*:\s*", "", t, flags=re.IGNORECASE).strip() or t
        first_line = b.splitlines()[0].strip().lstrip("#").strip()
        first_l = first_line.lower()
        if first_l.startswith(t.lower()) or first_l.startswith(clean_t.lower()):
            return b
        return f"## {t}\n\n{b}"

    def _process_pptx(
        self,
        file_bytes: bytes,
        filename: str,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
        """Extract slide-by-slide units and speaker notes from PPTX presentation."""
        try:
            import pptx
            stream = io.BytesIO(file_bytes)
            prs = pptx.Presentation(stream)
        except Exception as pptx_err:
            logger.warning(
                f"[DocumentRouter] python-pptx failed to load presentation: {pptx_err}. Falling back."
            )
            clean_md = self.fallback_processor.convert_to_markdown(file_bytes=file_bytes, filename=filename)
            return self.fallback_processor.process_markdown(clean_md)

        final_documents: List[Dict[str, Any]] = []
        toc: Dict[str, List[str]] = {}

        topic = os.path.splitext(filename)[0] if filename else "Slide Presentation"
        if len(prs.slides) > 0:
            first_slide = prs.slides[0]
            if first_slide.shapes.title and first_slide.shapes.title.text.strip():
                topic = first_slide.shapes.title.text.strip()
            else:
                for shp in self._sort_pptx_shapes(first_slide.shapes):
                    if hasattr(shp, "text") and shp.text.strip():
                        first_line = shp.text.strip().splitlines()[0].strip()
                        if first_line:
                            topic = first_line
                            break

        toc[topic] = []
        global_seq_id = 0

        for idx, slide in enumerate(prs.slides, 1):
            slide_title = ""
            title_shape = slide.shapes.title if getattr(slide.shapes, "title", None) else None
            if title_shape and getattr(title_shape, "text", "").strip():
                slide_title = title_shape.text.strip()

            body_lines: List[str] = []
            slide_figures: List[Dict[str, Any]] = []
            self._extract_pptx_shapes_recursive(
                slide.shapes,
                slide_idx=idx,
                filename=filename,
                title_shape=title_shape,
                body_lines=body_lines,
                figures_out=slide_figures,
            )

            if not slide_title:
                if body_lines:
                    first_line = body_lines[0].splitlines()[0].strip()
                    if len(first_line) < 60 and not first_line.startswith("|"):
                        slide_title = first_line
                        body_lines = body_lines[1:]
                if not slide_title:
                    slide_title = f"Slide {idx}"

            # Extract speaker notes
            notes_text = ""
            if slide.has_notes_slide and slide.notes_slide:
                notes_tf = slide.notes_slide.notes_text_frame
                if notes_tf and notes_tf.text.strip():
                    notes_text = notes_tf.text.strip()

            slide_body = "\n\n".join(body_lines).strip()
            if notes_text:
                if slide_body:
                    slide_body = f"{slide_body}\n\n**Speaker Notes:**\n{notes_text}"
                else:
                    slide_body = f"**Speaker Notes:**\n{notes_text}"

            if not slide_body:
                slide_body = slide_title
            slide_body = self._prepend_section_heading(slide_title, slide_body)

            if slide_title not in toc[topic]:
                toc[topic].append(slide_title)

            # Slicing: Exactly 1 chunk per slide, sub-chunk only if > 1200 words
            sub_chunks = sub_chunk_section(
                section_text=slide_body,
                chapter=topic,
                section=slide_title,
                max_words=1200,
            )

            for sub_idx, sub_text in enumerate(sub_chunks):
                meta: Dict[str, Any] = {
                    "Chapter": topic,
                    "Section": slide_title,
                    "seq_id": global_seq_id,
                    "document_type": "SLIDE",
                    "slide_number": idx,
                    "sub_chunk_index": sub_idx,
                    "total_sub_chunks": len(sub_chunks),
                }
                if sub_idx == 0 and slide_figures:
                    meta["figures"] = slide_figures
                final_documents.append({
                    "page_content": sub_text.strip(),
                    "metadata": meta,
                })
                global_seq_id += 1

        if not final_documents:
            clean_md = self.fallback_processor.convert_to_markdown(file_bytes=file_bytes, filename=filename)
            return self.fallback_processor.process_markdown(clean_md)

        return final_documents, toc

    def _process_ppt(
        self,
        file_bytes: bytes,
        filename: str,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
        """Extract slides & speaker notes from legacy binary ``.ppt`` files."""
        soffice_bin = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice_bin:
            try:
                with tempfile.TemporaryDirectory() as tmpdir:
                    src_path = os.path.join(tmpdir, os.path.basename(filename or "deck.ppt") or "deck.ppt")
                    with open(src_path, "wb") as f:
                        f.write(file_bytes)
                    subprocess.run(
                        [soffice_bin, "--headless", "--convert-to", "pptx", "--outdir", tmpdir, src_path],
                        check=True,
                        timeout=30,
                        capture_output=True,
                    )
                    converted = os.path.splitext(src_path)[0] + ".pptx"
                    if os.path.exists(converted):
                        with open(converted, "rb") as f:
                            return self._process_pptx(f.read(), os.path.splitext(filename)[0] + ".pptx")
            except Exception as conv_err:
                logger.info(f"[DocumentRouter] LibreOffice .ppt conversion skipped ({conv_err}); using pure-Python OLE parser.")

        try:
            slides = extract_ppt_ole_slides(file_bytes)
        except Exception as ole_err:
            logger.warning(f"[DocumentRouter] Binary .ppt OLE extraction failed: {ole_err}. Falling back.")
            clean_md = self.fallback_processor.convert_to_markdown(file_bytes=file_bytes, filename=filename)
            return self.fallback_processor.process_markdown(clean_md)

        if not slides:
            clean_md = self.fallback_processor.convert_to_markdown(file_bytes=file_bytes, filename=filename)
            return self.fallback_processor.process_markdown(clean_md)

        topic = slides[0].get("title") or (os.path.splitext(filename)[0] if filename else "Legacy Presentation")
        toc: Dict[str, List[str]] = {topic: []}
        final_documents: List[Dict[str, Any]] = []
        global_seq_id = 0

        for slide in slides:
            idx = int(slide.get("slide_number") or (len(toc[topic]) + 1))
            slide_title = str(slide.get("title") or f"Slide {idx}").strip()
            raw_body = str(slide.get("body") or "").strip()
            notes_text = str(slide.get("notes") or "").strip()
            if notes_text:
                raw_body = f"{raw_body}\n\n**Speaker Notes:**\n{notes_text}" if raw_body else f"**Speaker Notes:**\n{notes_text}"
            slide_body = self._prepend_section_heading(slide_title, raw_body) or slide_title

            if slide_title not in toc[topic]:
                toc[topic].append(slide_title)

            sub_chunks = sub_chunk_section(
                section_text=slide_body,
                chapter=topic,
                section=slide_title,
                max_words=1200,
            )
            for sub_idx, sub_text in enumerate(sub_chunks):
                final_documents.append({
                    "page_content": sub_text.strip(),
                    "metadata": {
                        "Chapter": topic,
                        "Section": slide_title,
                        "seq_id": global_seq_id,
                        "document_type": "SLIDE",
                        "slide_number": idx,
                        "sub_chunk_index": sub_idx,
                        "total_sub_chunks": len(sub_chunks),
                    },
                })
                global_seq_id += 1

        return final_documents, toc

    def _extract_docx_blips(
        self,
        element: Any,
        *,
        doc: Any,
        filename: str,
        section_label: str,
        figures_out: List[Dict[str, Any]],
        fig_counter: int,
    ) -> int:
        """Extract embedded ``<a:blip>`` images inside a DOCX paragraph or table into AssetStore."""
        if self.asset_store is None:
            return fig_counter
        rel_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
        for el in element.iter():
            if not el.tag.endswith("}blip"):
                continue
            rel_id = el.get(rel_attr)
            if not rel_id or rel_id not in doc.part.related_parts:
                continue
            try:
                part = doc.part.related_parts[rel_id]
                blob = getattr(part, "blob", b"")
                ct = str(getattr(part, "content_type", "image/png"))
                ext = ct.split("/")[-1].split(";")[0] if "/" in ct else "png"
                if blob:
                    fig_counter += 1
                    fig_id = f"docx_fig_{fig_counter}"
                    img_url, local_path = self.asset_store.save_image_bytes(blob, ext, filename, fig_id)
                    figures_out.append({
                        "figure_id": fig_id,
                        "title": f"Hình {fig_counter} ({section_label})",
                        "caption": "",
                        "image_url": img_url,
                        "local_path": local_path,
                        "hotspots": [],
                    })
            except Exception:
                pass
        return fig_counter

    def _process_docx(
        self,
        file_bytes: bytes,
        filename: str,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
        """Extract native heading hierarchy (Heading 1/2/3) from DOCX document."""
        try:
            import docx
            stream = io.BytesIO(file_bytes)
            doc = docx.Document(stream)
        except Exception as docx_err:
            logger.warning(
                f"[DocumentRouter] python-docx failed to load document: {docx_err}. Falling back."
            )
            clean_md = self.fallback_processor.convert_to_markdown(file_bytes=file_bytes, filename=filename)
            return self.fallback_processor.process_markdown(clean_md)

        from docx.table import Table
        from docx.text.paragraph import Paragraph

        final_documents: List[Dict[str, Any]] = []
        toc: Dict[str, List[str]] = {}

        doc_title = os.path.splitext(filename)[0] if filename else "Document"
        current_chapter = doc_title
        current_section = "Overview"
        current_subsection = ""

        nodes_content = []
        current_blocks: List[str] = []
        current_figures: List[Dict[str, Any]] = []
        fig_counter = 0

        def _flush_docx_section() -> None:
            if any(not b.lstrip().startswith("#") for b in current_blocks) or current_figures:
                nodes_content.append(
                    (current_chapter, current_section, current_subsection, list(current_blocks), list(current_figures))
                )
                current_blocks.clear()
                current_figures.clear()

        for child in doc.element.body:
            if child.tag.endswith("}p"):
                p = Paragraph(child, doc)
                txt = self._extract_docx_paragraph_text(child, p)
                style_name = (p.style.name if p.style else "").lower()
                is_heading = False
                if txt and "heading 1" in style_name:
                    is_heading = True
                    _flush_docx_section()
                    current_blocks.clear()
                    current_chapter = txt
                    current_section = f"{txt} (Overview)"
                    current_subsection = ""
                    current_blocks.append(f"# {txt}")
                elif txt and "heading 2" in style_name:
                    is_heading = True
                    _flush_docx_section()
                    current_section = txt
                    current_subsection = ""
                    current_blocks.append(f"## {txt}")
                elif txt and "heading 3" in style_name:
                    is_heading = True
                    _flush_docx_section()
                    current_subsection = txt
                    current_blocks.append(f"### {txt}")

                # Extract images AFTER heading switch so graphics on/adjacent to headings stay in the new section.
                section_label = f"{current_section} > {current_subsection}" if current_subsection else current_section
                fig_counter = self._extract_docx_blips(
                    child,
                    doc=doc,
                    filename=filename,
                    section_label=section_label,
                    figures_out=current_figures,
                    fig_counter=fig_counter,
                )
                if txt and not is_heading:
                    current_blocks.append(txt)
            elif child.tag.endswith("}tbl"):
                section_label = f"{current_section} > {current_subsection}" if current_subsection else current_section
                fig_counter = self._extract_docx_blips(
                    child,
                    doc=doc,
                    filename=filename,
                    section_label=section_label,
                    figures_out=current_figures,
                    fig_counter=fig_counter,
                )
                tbl = Table(child, doc)
                rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
                md_table = self._table_to_markdown(rows)
                if md_table:
                    current_blocks.append(md_table)

        if current_blocks or current_figures:
            nodes_content.append(
                (current_chapter, current_section, current_subsection, list(current_blocks), list(current_figures))
            )

        global_seq_id = 0
        for ch, sec, sub, blocks, sec_figures in nodes_content:
            content_text = "\n\n".join(blocks).strip()
            if not content_text and sec_figures:
                content_text = f"{sec}\n[Hình minh họa đính kèm]"
            if not content_text:
                continue

            if ch not in toc:
                toc[ch] = []

            display_sec = f"{sec} > {sub}" if sub else sec
            if display_sec not in toc[ch]:
                toc[ch].append(display_sec)

            sub_chunks = sub_chunk_section(
                section_text=content_text,
                chapter=ch,
                section=display_sec,
                max_words=1200,
            )

            for sub_idx, sub_text in enumerate(sub_chunks):
                meta: Dict[str, Any] = {
                    "Chapter": ch,
                    "Section": display_sec,
                    "seq_id": global_seq_id,
                    "document_type": "BOOK" if sub else "PAPER",
                    "sub_chunk_index": sub_idx,
                    "total_sub_chunks": len(sub_chunks),
                }
                if sub_idx == 0 and sec_figures:
                    meta["figures"] = sec_figures
                final_documents.append({
                    "page_content": sub_text.strip(),
                    "metadata": meta,
                })
                global_seq_id += 1

        if not final_documents:
            clean_md = self.fallback_processor.convert_to_markdown(file_bytes=file_bytes, filename=filename)
            return self.fallback_processor.process_markdown(clean_md)

        return final_documents, toc

    def _process_pdf(
        self,
        file_bytes: bytes,
        filename: str,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
        """Process PDF document via Gemini Multimodal Vision with deterministic page bounds validation."""
        total_pages = 1
        pdf_doc = None
        try:
            import fitz
            pdf_doc = fitz.open(stream=file_bytes, filetype="pdf")
            total_pages = pdf_doc.page_count
        except Exception as fitz_err:
            logger.warning(f"[DocumentRouter] fitz could not open PDF stream: {fitz_err}")

        try:
            # Attempt Gemini Multimodal Vision extraction
            structure: Optional[DocumentStructure] = None
            if self.gemini_extractor:
                structure = self.gemini_extractor.extract_structure(
                    file_bytes=file_bytes,
                    total_pages=total_pages,
                )

            # Validate and sanitize page boundaries, ensuring zero physical page drops
            if structure and self.page_validator:
                if hasattr(self.page_validator, "ensure_full_page_coverage"):
                    structure = self.page_validator.ensure_full_page_coverage(
                        structure=structure,
                        total_pages=total_pages,
                    )
                else:
                    structure = self.page_validator.validate_and_sanitize(
                        structure=structure,
                        total_pages=total_pages,
                    )

            # Slice PDF according to validated DocumentStructure
            if structure and structure.hierarchy and pdf_doc is not None:
                try:
                    final_documents, toc = self._slice_pdf_hierarchy(pdf_doc, structure, filename=filename)
                    if final_documents:
                        logger.info(
                            f"[DocumentRouter] Successfully routed PDF as {structure.document_type.value} with {len(final_documents)} chunks."
                        )
                        return final_documents, toc
                except Exception as slice_err:
                    logger.warning(
                        f"[DocumentRouter] Slicing error: {slice_err}. Falling back to local processor."
                    )

            # Offline / 429 fallback while pdf_doc is still open so slide layout and page_images stay intact
            logger.info("[DocumentRouter] Falling back to offline PDF processor.")
            return self._fallback_process_pdf(pdf_doc=pdf_doc, file_bytes=file_bytes, filename=filename)
        finally:
            if pdf_doc is not None:
                try:
                    pdf_doc.close()
                except Exception:
                    pass

    @staticmethod
    def _extract_pdf_page_text_ordered(page: Any, *, total_pages: int = 1) -> str:
        """Extract PDF page text in reading order, separating 2-column blocks cleanly."""
        try:
            raw_blocks = page.get_text("blocks")
        except Exception:
            raw_blocks = None

        if isinstance(raw_blocks, list):
            rect = getattr(page, "rect", None)
            width = float(getattr(rect, "width", 595.0) or 595.0)
            height = float(getattr(rect, "height", 842.0) or 842.0)
            text_blocks: List[Any] = []
            for b in raw_blocks:
                if not (isinstance(b, (list, tuple)) and len(b) >= 7 and b[6] == 0 and str(b[4] or "").strip()):
                    continue
                txt_b = str(b[4]).strip()
                if total_pages >= 3 and (float(b[3]) <= height * 0.065 or float(b[1]) >= height * 0.935):
                    if re.match(r"^(?:page\s*)?\d{1,4}(?:\s*/\s*\d{1,4})?$", txt_b, re.IGNORECASE):
                        continue
                text_blocks.append(b)
            if text_blocks:
                top_banners: List[Any] = []
                bottom_banners: List[Any] = []
                body_blocks: List[Any] = []
                for b in text_blocks:
                    x0, y0, x1, y1 = float(b[0]), float(b[1]), float(b[2]), float(b[3])
                    spans_gutter = x0 < width * 0.42 and x1 > width * 0.58
                    if spans_gutter and y1 <= height * 0.22:
                        top_banners.append(b)
                    elif spans_gutter and y0 >= height * 0.88:
                        bottom_banners.append(b)
                    else:
                        body_blocks.append(b)

                left_cols = [b for b in body_blocks if float(b[2]) <= width * 0.52]
                right_cols = [b for b in body_blocks if float(b[0]) >= width * 0.48]
                center_cols = [b for b in body_blocks if b not in left_cols and b not in right_cols]
                right_chars = sum(len(str(b[4] or "").strip()) for b in right_cols)

                if (
                    width > 300
                    and len(left_cols) >= 2
                    and len(right_cols) >= 2
                    and len(center_cols) <= 1
                    and right_chars >= 25
                ):
                    top_banners.sort(key=lambda b: (float(b[1]), float(b[0])))
                    left_cols.sort(key=lambda b: (float(b[1]), float(b[0])))
                    right_cols.sort(key=lambda b: (float(b[1]), float(b[0])))
                    center_cols.sort(key=lambda b: (float(b[1]), float(b[0])))
                    bottom_banners.sort(key=lambda b: (float(b[1]), float(b[0])))
                    ordered = top_banners + left_cols + right_cols + center_cols + bottom_banners
                else:
                    ordered = sorted(text_blocks, key=lambda b: (round(float(b[1]) / 6.0), float(b[0])))
                return "\n\n".join(str(b[4]).strip() for b in ordered if str(b[4] or "").strip())

        return (page.get_text() or "").strip()

    def _fallback_process_pdf(
        self,
        *,
        pdf_doc: Any,
        file_bytes: bytes,
        filename: str,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
        """Offline PDF fallback that detects landscape Slide PDFs and preserves page_images."""
        if pdf_doc is not None and getattr(pdf_doc, "page_count", 0) >= 1:
            total_pages = int(pdf_doc.page_count)
            landscape_count = 0
            slide_heading_count = 0
            word_counts: List[int] = []
            page_texts: List[str] = []
            for p_idx in range(total_pages):
                page = pdf_doc[p_idx]
                rect = getattr(page, "rect", None)
                w = float(getattr(rect, "width", 595.0) or 595.0)
                h = float(getattr(rect, "height", 842.0) or 842.0)
                if w > h * 1.12:
                    landscape_count += 1
                txt = self._extract_pdf_page_text_ordered(page, total_pages=total_pages)
                page_texts.append(txt)
                word_counts.append(len(txt.split()))
                first_ln = txt.splitlines()[0].strip() if txt.strip() else ""
                if re.match(r"^(?:slide|chương|module|lecture)\s*\d+", first_ln, re.IGNORECASE):
                    slide_heading_count += 1

            avg_words = sum(word_counts) / max(1, total_pages)
            is_slide_deck = (landscape_count / total_pages >= 0.6) or (
                slide_heading_count / total_pages >= 0.6 and avg_words < 220
            )
            if is_slide_deck:
                topic = os.path.splitext(filename)[0] if filename else "Presentation Slides"
                toc: Dict[str, List[str]] = {topic: []}
                docs: List[Dict[str, Any]] = []
                seq = 0
                for idx, raw_txt in enumerate(page_texts, 1):
                    lines = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
                    lead = lines[0] if lines else ""
                    if lead and len(lead) < 80:
                        if re.match(rf"^slide\s*{idx}\b", lead, re.IGNORECASE):
                            slide_title = lead
                        else:
                            slide_title = f"Slide {idx}: {lead}"
                    else:
                        slide_title = f"Slide {idx}"
                    if slide_title not in toc[topic]:
                        toc[topic].append(slide_title)

                    page_imgs = (
                        self.asset_store.render_pdf_pages(pdf_doc, idx, idx, filename)
                        if (self.asset_store is not None and filename)
                        else []
                    )
                    sub_chunks = sub_chunk_section(
                        section_text=raw_txt or slide_title,
                        chapter=topic,
                        section=slide_title,
                        max_words=1200,
                    )
                    for sub_idx, sub_chunk in enumerate(sub_chunks):
                        meta: Dict[str, Any] = {
                            "Chapter": topic,
                            "Section": slide_title,
                            "seq_id": seq,
                            "document_type": "SLIDE",
                            "start_page": idx,
                            "end_page": idx,
                            "sub_chunk_index": sub_idx,
                            "total_sub_chunks": len(sub_chunks),
                        }
                        if sub_idx == 0 and page_imgs:
                            meta["page_images"] = page_imgs
                        docs.append({"page_content": sub_chunk.strip(), "metadata": meta})
                        seq += 1
                if docs:
                    return docs, toc

        clean_md = self.fallback_processor.convert_to_markdown(file_bytes=file_bytes, filename=filename)
        docs, toc = self.fallback_processor.process_markdown(clean_md)
        if pdf_doc is not None and getattr(pdf_doc, "page_count", 0) >= 1 and docs:
            page_lowers = [
                (pdf_doc[p].get_text() or "").lower()
                for p in range(pdf_doc.page_count)
            ]
            for chunk in docs:
                meta = chunk.setdefault("metadata", {})
                sec_name = str(meta.get("Section") or "").strip().lower()
                body_snippet = " ".join(str(chunk.get("page_content") or "").split()[6:18]).lower()
                matched_pages = [
                    p + 1
                    for p, ptxt in enumerate(page_lowers)
                    if (sec_name and len(sec_name) >= 4 and sec_name in ptxt)
                    or (body_snippet and len(body_snippet) >= 12 and body_snippet in ptxt)
                ]
                sp = min(matched_pages) if matched_pages else 1
                ep = max(matched_pages) if matched_pages else pdf_doc.page_count
                meta.setdefault("start_page", sp)
                meta.setdefault("end_page", ep)
                if self.asset_store is not None and filename and int(meta.get("sub_chunk_index", 0) or 0) == 0:
                    try:
                        meta.setdefault(
                            "page_images",
                            self.asset_store.render_pdf_pages(pdf_doc, sp, ep, filename),
                        )
                    except Exception:
                        pass
        return docs, toc

    def _slice_pdf_hierarchy(
        self,
        pdf_doc: Any,
        structure: DocumentStructure,
        filename: str = "",
    ) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
        """Slice PDF content into pedagogical chunks based on document type and hierarchy."""
        final_documents: List[Dict[str, Any]] = []
        toc: Dict[str, List[str]] = {}
        global_seq_id = 0

        doc_type = structure.document_type
        doc_title = structure.document_title or "Document"

        def get_page_images(start_p: int, end_p: int) -> List[Dict[str, Any]]:
            if self.asset_store is None or not filename:
                return []
            try:
                return self.asset_store.render_pdf_pages(pdf_doc, start_p, end_p, filename)
            except Exception:
                return []

        def emit_sub_chunks(
            *,
            chapter: str,
            section_label: str,
            raw_text: str,
            document_type: str,
            start_page: int,
            end_page: int,
            extra_meta: Optional[Dict[str, Any]] = None,
        ) -> None:
            nonlocal global_seq_id
            sub_chunks = sub_chunk_section(
                section_text=raw_text,
                chapter=chapter,
                section=section_label,
                max_words=1200,
            )
            page_imgs = get_page_images(start_page, end_page)
            for sub_idx, sub_chunk in enumerate(sub_chunks):
                meta: Dict[str, Any] = {
                    "Chapter": chapter,
                    "Section": section_label,
                    "seq_id": global_seq_id,
                    "document_type": document_type,
                    "start_page": start_page,
                    "end_page": end_page,
                    "sub_chunk_index": sub_idx,
                    "total_sub_chunks": len(sub_chunks),
                }
                if extra_meta:
                    meta.update(extra_meta)
                if sub_idx == 0 and page_imgs:
                    meta["page_images"] = page_imgs
                final_documents.append({
                    "page_content": sub_chunk.strip(),
                    "metadata": meta,
                })
                global_seq_id += 1

        page_cache: Dict[int, str] = {}
        for p_num in range(1, pdf_doc.page_count + 1):
            try:
                txt = self._extract_pdf_page_text_ordered(
                    pdf_doc[p_num - 1], total_pages=pdf_doc.page_count
                )
                if txt and txt.strip():
                    page_cache[p_num] = txt.strip()
            except Exception:
                pass

        def get_pages_text(start_p: int, end_p: int) -> str:
            s = max(1, min(start_p, pdf_doc.page_count))
            e = max(s, min(end_p, pdf_doc.page_count))
            return "\n\n".join(page_cache[p] for p in range(s, e + 1) if page_cache.get(p))

        def find_title_pos(page_text: str, titles: List[str], min_pos: int) -> int:
            tail = page_text[min_pos:]
            if not tail:
                return -1
            cleaned: List[str] = []
            for raw_t in titles:
                t = " ".join(str(raw_t or "").split())
                if t and t not in cleaned:
                    cleaned.append(t)

            # Pass 1: Line-start heading match (avoids mid-sentence prose false positives)
            best_pos: Optional[int] = None
            for t in cleaned:
                words = t.split()
                lengths = [len(words)] + [k for k in (4, 3, 2, 1) if k < len(words)]
                for k in lengths:
                    cand = " ".join(words[:k])
                    if k == 1 and len(words) > 1 and not (
                        re.match(r"^\d+(?:\.\d+)*\.?$", cand) or len(cand) >= 4
                    ):
                        continue
                    pat_body = re.sub(r"\s+", r"\\s+", re.escape(cand))
                    m = re.search(rf"(?im)^[ \t#*]*{pat_body}(?=\s|$|[:.\-])", tail)
                    if m:
                        abs_idx = min_pos + m.start()
                        if best_pos is None or abs_idx < best_pos:
                            best_pos = abs_idx
                        break
            if best_pos is not None:
                return best_pos

            # Pass 2: Fallback substring match >= min_pos
            lower_page = page_text.lower()
            for t in cleaned:
                words = t.split()
                lengths = [len(words)] + [k for k in (4, 3, 2, 1) if k < len(words)]
                for k in lengths:
                    if k == 1 and len(words) > 1 and not (
                        re.match(r"^\d+(?:\.\d+)*\.?$", words[0]) or len(words[0]) >= 4
                    ):
                        continue
                    short = " ".join(words[:k]).lower()
                    idx = lower_page.find(short, min_pos)
                    if idx != -1:
                        if best_pos is None or idx < best_pos:
                            best_pos = idx
                        break
            return best_pos if best_pos is not None else -1

        def partition_ordered_leaves(leaf_items: List[Dict[str, Any]]) -> None:
            """Assign disjoint page slices to ordered leaf units, splitting every shared boundary page."""
            if not leaf_items:
                return
            for item in leaf_items:
                s = max(1, min(int(item["start_page"]), pdf_doc.page_count))
                e = max(s, min(int(item["end_page"]), pdf_doc.page_count))
                item["start_page"] = s
                item["end_page"] = e
                item["parts"] = []

            for p in range(1, pdf_doc.page_count + 1):
                raw_page = page_cache.get(p) or ""
                if not raw_page:
                    continue
                active = [it for it in leaf_items if it["start_page"] <= p <= it["end_page"]]
                if not active:
                    continue
                if len(active) == 1:
                    active[0]["parts"].append(raw_page)
                    continue

                min_search = 0
                if active[0]["start_page"] == p:
                    pos_0 = find_title_pos(raw_page, active[0]["search_titles"], 0)
                    if pos_0 != -1:
                        min_search = pos_0 + 1

                cuts: List[Tuple[int, int]] = [(0, 0)]
                prev_pos = 0
                for j in range(1, len(active)):
                    search_from = max(prev_pos, min_search)
                    pos_j = find_title_pos(raw_page, active[j]["search_titles"], search_from)
                    if pos_j != -1:
                        cuts.append((j, pos_j))
                        prev_pos = pos_j
                        min_search = pos_j + 1

                for c_idx, (leaf_idx, start_off) in enumerate(cuts):
                    end_off = cuts[c_idx + 1][1] if c_idx + 1 < len(cuts) else len(raw_page)
                    piece = raw_page[start_off:end_off].strip()
                    if piece:
                        active[leaf_idx]["parts"].append(piece)

        if doc_type == DocumentType.SLIDE:
            # SLIDE: Topic > Slide Title (1 atomic chunk per slide)
            for chapter in structure.hierarchy:
                topic = chapter.name or doc_title
                if topic not in toc:
                    toc[topic] = []

                for section in chapter.sections:
                    slide_title = section.title
                    slide_text = get_pages_text(section.start_page, section.end_page)
                    if not slide_text.strip():
                        slide_text = f"{slide_title}\n[Slide {section.start_page}]"

                    if slide_title not in toc[topic]:
                        toc[topic].append(slide_title)

                    emit_sub_chunks(
                        chapter=topic,
                        section_label=slide_title,
                        raw_text=slide_text,
                        document_type="SLIDE",
                        start_page=section.start_page,
                        end_page=section.end_page,
                    )

        else:
            # BOOK & PAPER: Boundary-aware leaf slicing (zero cross-section overlap on shared pages)
            is_book = doc_type == DocumentType.BOOK
            doc_type_str = "BOOK" if is_book else "PAPER"
            leaf_items: List[Dict[str, Any]] = []

            for chapter in structure.hierarchy:
                chap_name = chapter.name
                sections = chapter.sections or []
                if not sections:
                    leaf_items.append({
                        "chapter": chap_name if is_book else doc_title,
                        "section_label": chap_name,
                        "start_page": chapter.start_page,
                        "end_page": chapter.end_page,
                        "search_titles": [chap_name],
                        "extra_meta": None,
                    })
                    continue

                for sec_idx, section in enumerate(sections):
                    sec_name = section.title
                    subsections = section.subsections or []
                    if subsections:
                        for sub_idx_in_sec, sub in enumerate(subsections):
                            full_sec_path = f"{sec_name} > {sub.title}"
                            search_titles = []
                            if (
                                not is_book
                                and sec_idx == 0
                                and sub_idx_in_sec == 0
                                and chapter.start_page == sub.start_page
                            ):
                                search_titles.append(chap_name)
                            if sub_idx_in_sec == 0 and section.start_page == sub.start_page:
                                search_titles.append(sec_name)
                            search_titles.append(sub.title)
                            leaf_items.append({
                                "chapter": chap_name,
                                "section_label": full_sec_path,
                                "start_page": sub.start_page,
                                "end_page": sub.end_page,
                                "search_titles": search_titles,
                                "extra_meta": {
                                    "parent_section": sec_name,
                                    "subsection_title": sub.title,
                                    "subsection_index": sub_idx_in_sec,
                                    "section_start_page": section.start_page,
                                    "section_end_page": section.end_page,
                                },
                            })
                    else:
                        search_titles = []
                        if not is_book and sec_idx == 0 and chapter.start_page == section.start_page:
                            search_titles.append(chap_name)
                        search_titles.append(sec_name)
                        leaf_items.append({
                            "chapter": chap_name,
                            "section_label": sec_name,
                            "start_page": section.start_page,
                            "end_page": section.end_page,
                            "search_titles": search_titles,
                            "extra_meta": None,
                        })

            partition_ordered_leaves(leaf_items)

            for item in leaf_items:
                chap = item["chapter"]
                label = item["section_label"]
                if chap not in toc:
                    toc[chap] = []
                if label not in toc[chap]:
                    toc[chap].append(label)

                raw_text = "\n\n".join(item["parts"]).strip()
                if not raw_text:
                    raw_text = f"{label}\n[Pages {item['start_page']}-{item['end_page']}]"

                emit_sub_chunks(
                    chapter=chap,
                    section_label=label,
                    raw_text=raw_text,
                    document_type=doc_type_str,
                    start_page=item["start_page"],
                    end_page=item["end_page"],
                    extra_meta=item["extra_meta"],
                )

        return final_documents, toc

    def convert_to_markdown(
        self,
        content_or_bytes: Union[str, bytes, None] = None,
        file_path: Optional[str] = None,
        file_bytes: Optional[bytes] = None,
        filename: str = "",
    ) -> str:
        """Compatibility delegate to MathAwareDocumentProcessor.convert_to_markdown."""
        return self.fallback_processor.convert_to_markdown(
            content_or_bytes=content_or_bytes,
            file_path=file_path,
            file_bytes=file_bytes,
            filename=filename,
        )

    def process_markdown(
        self,
        markdown_text: str,
        filename: str = "",
    ) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
        """Compatibility delegate to MathAwareDocumentProcessor.process_markdown."""
        return self.fallback_processor.process_markdown(markdown_text)

    def process_file(
        self,
        file_path: str,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
        """Process document file on disk."""
        filename = os.path.basename(file_path)
        with open(file_path, "rb") as f:
            file_bytes = f.read()
        return self.process_document(
            file_path=file_path,
            file_bytes=file_bytes,
            filename=filename,
        )
