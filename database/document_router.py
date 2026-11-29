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


class DocumentRouter:
    """Central traffic controller for document processing and hierarchical chunking."""

    def __init__(
        self,
        gemini_extractor: Optional[GeminiStructureExtractor] = None,
        page_validator: Optional[PageBoundsValidator] = None,
        fallback_processor: Optional[MathAwareDocumentProcessor] = None,
        asset_store: Optional[Any] = None,
    ):
        """Initialize the router with extractor, page validator, fallback processor, and asset store."""
        self.gemini_extractor = gemini_extractor or GeminiStructureExtractor()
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
            slide_body = str(slide.get("body") or slide_title).strip()
            notes_text = str(slide.get("notes") or "").strip()
            if notes_text:
                slide_body = f"{slide_body}\n\n**Speaker Notes:**\n{notes_text}" if slide_body else f"**Speaker Notes:**\n{notes_text}"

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

        for child in doc.element.body:
            if child.tag.endswith("}p"):
                p = Paragraph(child, doc)
                txt = self._extract_docx_paragraph_text(child, p)
                style_name = (p.style.name if p.style else "").lower()
                is_heading = False
                if txt and "heading 1" in style_name:
                    is_heading = True
                    if current_blocks or current_figures:
                        nodes_content.append(
                            (current_chapter, current_section, current_subsection, list(current_blocks), list(current_figures))
                        )
                        current_blocks = []
                        current_figures = []
                    current_chapter = txt
                    current_section = f"{txt} (Overview)"
                    current_subsection = ""
                elif txt and "heading 2" in style_name:
                    is_heading = True
                    if current_blocks or current_figures:
                        nodes_content.append(
                            (current_chapter, current_section, current_subsection, list(current_blocks), list(current_figures))
                        )
                        current_blocks = []
                        current_figures = []
                    current_section = txt
                    current_subsection = ""
                elif txt and "heading 3" in style_name:
                    is_heading = True
                    if current_blocks or current_figures:
                        nodes_content.append(
                            (current_chapter, current_section, current_subsection, list(current_blocks), list(current_figures))
                        )
                        current_blocks = []
                        current_figures = []
                    current_subsection = txt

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
    def _extract_pdf_page_text_ordered(page: Any) -> str:
        """Extract PDF page text in reading order, separating 2-column blocks cleanly."""
        try:
            raw_blocks = page.get_text("blocks")
        except Exception:
            raw_blocks = None

        if isinstance(raw_blocks, list):
            text_blocks = [
                b for b in raw_blocks
                if isinstance(b, (list, tuple)) and len(b) >= 7 and b[6] == 0 and str(b[4] or "").strip()
            ]
            if text_blocks:
                rect = getattr(page, "rect", None)
                width = float(getattr(rect, "width", 595.0) or 595.0)
                height = float(getattr(rect, "height", 842.0) or 842.0)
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
                txt = self._extract_pdf_page_text_ordered(page)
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

        def get_pages_text(start_p: int, end_p: int) -> str:
            texts = []
            s = max(1, min(start_p, pdf_doc.page_count))
            e = max(s, min(end_p, pdf_doc.page_count))
            for p_num in range(s, e + 1):
                try:
                    p = pdf_doc[p_num - 1]
                    t = self._extract_pdf_page_text_ordered(p)
                    if t and t.strip():
                        texts.append(t.strip())
                except Exception:
                    pass
            return "\n\n".join(texts)

        def partition_page_text_by_titles(
            page_num: int,
            nodes: List[Any],
        ) -> Dict[str, str]:
            """Partition text of a single physical page among candidate nodes based on their titles.

            Preserves preamble text before the first section heading in the first chunk,
            and handles partial title matches without discarding unmatched sections.
            """
            p_idx = max(1, min(page_num, pdf_doc.page_count)) - 1
            try:
                page_text = self._extract_pdf_page_text_ordered(pdf_doc[p_idx])
            except Exception:
                return {}

            if not page_text or not page_text.strip():
                return {}

            locations = []
            lower_page = page_text.lower()
            for node in nodes:
                node_title = getattr(node, "title", None) or getattr(node, "name", "")
                title = node_title.strip()
                if not title:
                    continue
                # Try exact case-insensitive match
                idx = lower_page.find(title.lower())
                if idx != -1:
                    locations.append((idx, title, node))
                else:
                    # Fallback to word prefix match (4, 3, 2, or 1 words)
                    words = title.split()
                    for count in (4, 3, 2, 1):
                        if len(words) >= count:
                            short_title = " ".join(words[:count]).lower()
                            idx = lower_page.find(short_title)
                            if idx != -1:
                                locations.append((idx, title, node))
                                break

            # Deduplicate by title, preserving earliest occurrence
            unique_locations = []
            seen_titles = set()
            locations.sort(key=lambda x: x[0])
            for idx, title, node in locations:
                if title not in seen_titles:
                    seen_titles.add(title)
                    unique_locations.append((idx, title, node))

            result = {}
            if unique_locations:
                for i, (idx, title, node) in enumerate(unique_locations):
                    # CRITICAL FIX: start_idx is 0 for first section on page to preserve preamble
                    start_idx = 0 if i == 0 else idx
                    end_idx = unique_locations[i + 1][0] if i + 1 < len(unique_locations) else len(page_text)
                    chunk_text = page_text[start_idx:end_idx].strip()
                    if chunk_text:
                        result[title] = chunk_text

            return result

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

        elif doc_type == DocumentType.BOOK:
            # BOOK: Deep Chapter > Section > Subsection slicing
            for chapter in structure.hierarchy:
                chap_name = chapter.name
                if chap_name not in toc:
                    toc[chap_name] = []

                for section in chapter.sections:
                    sec_name = section.title
                    subsections = section.subsections or []

                    if subsections:
                        # CRITICAL FIX: Group same-page subsections by page number to support
                        # multiple distinct single-page subsection groups in the same section.
                        page_to_subs: Dict[int, List[SubSectionNode]] = {}
                        for s in subsections:
                            if s.start_page == s.end_page:
                                page_to_subs.setdefault(s.start_page, []).append(s)

                        same_page_map: Dict[str, str] = {}
                        for p_num, p_subs in page_to_subs.items():
                            if len(p_subs) > 1 or any(sb.is_same_page for sb in p_subs):
                                partitioned = partition_page_text_by_titles(p_num, p_subs)
                                same_page_map.update(partitioned)

                        for sub_idx_in_sec, sub in enumerate(subsections):
                            sub_title = sub.title
                            full_sec_path = f"{sec_name} > {sub_title}"

                            if sub_title in same_page_map and same_page_map[sub_title]:
                                sub_text = same_page_map[sub_title]
                            else:
                                sub_text = get_pages_text(sub.start_page, sub.end_page)

                            if not sub_text.strip():
                                sub_text = f"{full_sec_path}\n[Pages {sub.start_page}-{sub.end_page}]"

                            if full_sec_path not in toc[chap_name]:
                                toc[chap_name].append(full_sec_path)

                            emit_sub_chunks(
                                chapter=chap_name,
                                section_label=full_sec_path,
                                raw_text=sub_text,
                                document_type="BOOK",
                                start_page=sub.start_page,
                                end_page=sub.end_page,
                                extra_meta={
                                    "parent_section": sec_name,
                                    "subsection_title": sub_title,
                                    "subsection_index": sub_idx_in_sec,
                                    "section_start_page": section.start_page,
                                    "section_end_page": section.end_page,
                                },
                            )
                    else:
                        sec_text = get_pages_text(section.start_page, section.end_page)
                        if not sec_text.strip():
                            sec_text = f"{sec_name}\n[Pages {section.start_page}-{section.end_page}]"

                        if sec_name not in toc[chap_name]:
                            toc[chap_name].append(sec_name)

                        emit_sub_chunks(
                            chapter=chap_name,
                            section_label=sec_name,
                            raw_text=sec_text,
                            document_type="BOOK",
                            start_page=section.start_page,
                            end_page=section.end_page,
                        )

        else:
            # PAPER: [Pedagogical Context: {Paper Title} > {Section}]
            paper_title = doc_title

            # Pre-partition root chapters sharing a single physical page (when chapters lack child sections)
            chap_page_map: Dict[str, str] = {}
            chap_by_page: Dict[int, List[Any]] = {}
            for chap in structure.hierarchy:
                if not chap.sections and chap.start_page == chap.end_page:
                    chap_by_page.setdefault(chap.start_page, []).append(chap)
            for p_num, c_nodes in chap_by_page.items():
                if len(c_nodes) > 1:
                    chap_page_map.update(partition_page_text_by_titles(p_num, c_nodes))

            for chapter in structure.hierarchy:
                major_sec = chapter.name
                if not chapter.sections:
                    if major_sec in chap_page_map and chap_page_map[major_sec]:
                        sec_text = chap_page_map[major_sec]
                    else:
                        sec_text = get_pages_text(chapter.start_page, chapter.end_page)

                    if not sec_text.strip():
                        sec_text = f"{major_sec}\n[Pages {chapter.start_page}-{chapter.end_page}]"

                    if paper_title not in toc:
                        toc[paper_title] = []
                    if major_sec not in toc[paper_title]:
                        toc[paper_title].append(major_sec)

                    emit_sub_chunks(
                        chapter=paper_title,
                        section_label=major_sec,
                        raw_text=sec_text,
                        document_type="PAPER",
                        start_page=chapter.start_page,
                        end_page=chapter.end_page,
                    )
                else:
                    if major_sec not in toc:
                        toc[major_sec] = []

                    # Pre-partition sibling sections sharing the same physical page
                    sec_page_map: Dict[str, str] = {}
                    sec_by_page: Dict[int, List[Any]] = {}
                    for s in chapter.sections:
                        if not s.subsections and s.start_page == s.end_page:
                            sec_by_page.setdefault(s.start_page, []).append(s)
                    for p_num, s_nodes in sec_by_page.items():
                        if len(s_nodes) > 1 or any(sn.is_same_page for sn in s_nodes):
                            sec_page_map.update(partition_page_text_by_titles(p_num, s_nodes))

                    for section in chapter.sections:
                        sec_name = section.title
                        subsections = section.subsections or []

                        if subsections:
                            # Pre-partition sibling subsections sharing the same physical page
                            sub_page_map: Dict[str, str] = {}
                            sub_by_page: Dict[int, List[SubSectionNode]] = {}
                            for sub in subsections:
                                if sub.start_page == sub.end_page:
                                    sub_by_page.setdefault(sub.start_page, []).append(sub)
                            for p_num, sub_nodes in sub_by_page.items():
                                if len(sub_nodes) > 1 or any(sb.is_same_page for sb in sub_nodes):
                                    sub_page_map.update(partition_page_text_by_titles(p_num, sub_nodes))

                            for sub_idx_in_sec, sub in enumerate(subsections):
                                sub_name = sub.title
                                full_sec = f"{sec_name} > {sub_name}"

                                if sub_name in sub_page_map and sub_page_map[sub_name]:
                                    sub_text = sub_page_map[sub_name]
                                else:
                                    sub_text = get_pages_text(sub.start_page, sub.end_page)

                                if not sub_text.strip():
                                    sub_text = f"{full_sec}\n[Pages {sub.start_page}-{sub.end_page}]"

                                if full_sec not in toc[major_sec]:
                                    toc[major_sec].append(full_sec)

                                emit_sub_chunks(
                                    chapter=major_sec,
                                    section_label=full_sec,
                                    raw_text=sub_text,
                                    document_type="PAPER",
                                    start_page=sub.start_page,
                                    end_page=sub.end_page,
                                    extra_meta={
                                        "parent_section": sec_name,
                                        "subsection_title": sub_name,
                                        "subsection_index": sub_idx_in_sec,
                                        "section_start_page": section.start_page,
                                        "section_end_page": section.end_page,
                                    },
                                )
                        else:
                            if sec_name in sec_page_map and sec_page_map[sec_name]:
                                sec_text = sec_page_map[sec_name]
                            else:
                                sec_text = get_pages_text(section.start_page, section.end_page)

                            if not sec_text.strip():
                                sec_text = f"{sec_name}\n[Pages {section.start_page}-{section.end_page}]"

                            if sec_name not in toc[major_sec]:
                                toc[major_sec].append(sec_name)

                            emit_sub_chunks(
                                chapter=major_sec,
                                section_label=sec_name,
                                raw_text=sec_text,
                                document_type="PAPER",
                                start_page=section.start_page,
                                end_page=section.end_page,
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
