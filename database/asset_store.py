"""Storage manager for rendered PDF pages, cropped 250-DPI figures, and embedded Office visuals."""

import hashlib
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional, Sequence, Tuple


class AssetStore:
    """Manages static image assets per ingested document under ``storage/assets/<doc_slug>``."""

    def __init__(self, base_dir: str | Path = "storage/assets", url_prefix: str = "/api/assets"):
        self.base_dir = Path(base_dir)
        self.url_prefix = "/" + url_prefix.strip("/")
        self.base_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def doc_slug(file_name: str) -> str:
        """Return a collision-free filesystem slug for a document filename."""
        raw = str(file_name or "document").strip()
        stem = os.path.splitext(os.path.basename(raw))[0] or "document"
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", stem).strip("_")[:48] or "document"
        digest = hashlib.md5(raw.encode("utf-8")).hexdigest()[:8]
        return f"{safe_stem}_{digest}"

    def _doc_dir(self, file_name: str) -> Path:
        path = self.base_dir / self.doc_slug(file_name)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @classmethod
    def normalize_box_2d(cls, box_2d: Any) -> Optional[Tuple[int, int, int, int]]:
        """Clamp ``[ymin, xmin, ymax, xmax]`` (or merge multi-panel nested boxes) to ``0..1000``."""
        if not isinstance(box_2d, (list, tuple)) or not box_2d:
            return None
        if all(isinstance(item, (list, tuple)) for item in box_2d):
            sub_boxes = []
            for item in box_2d:
                nb = cls.normalize_box_2d(item)
                if nb is not None:
                    sub_boxes.append(nb)
            if not sub_boxes:
                return None
            box_2d = [
                min(b[0] for b in sub_boxes),
                min(b[1] for b in sub_boxes),
                max(b[2] for b in sub_boxes),
                max(b[3] for b in sub_boxes),
            ]
        if len(box_2d) != 4:
            return None
        try:
            y1, x1, y2, x2 = (int(round(float(v))) for v in box_2d)
        except (TypeError, ValueError):
            return None

        y1 = max(0, min(1000, y1))
        y2 = max(0, min(1000, y2))
        x1 = max(0, min(1000, x1))
        x2 = max(0, min(1000, x2))
        if y1 > y2:
            y1, y2 = y2, y1
        if x1 > x2:
            x1, x2 = x2, x1

        if y2 - y1 < 20:
            center_y = (y1 + y2) // 2
            y1 = max(0, center_y - 10)
            y2 = min(1000, max(y1 + 20, center_y + 10))
        if x2 - x1 < 20:
            center_x = (x1 + x2) // 2
            x1 = max(0, center_x - 10)
            x2 = min(1000, max(x1 + 20, center_x + 10))
        return y1, x1, y2, x2

    @classmethod
    def transform_box_to_crop(
        cls,
        inner_box: Sequence[int | float],
        outer_box: Sequence[int | float],
    ) -> List[int]:
        """Map a page-relative box inside ``outer_box`` to cropped ``0..1000`` coordinates."""
        inner = cls.normalize_box_2d(inner_box)
        outer = cls.normalize_box_2d(outer_box)
        if inner is None:
            return [0, 0, 1000, 1000]
        if outer is None:
            return list(inner)

        oy1, ox1, oy2, ox2 = outer
        iy1, ix1, iy2, ix2 = inner
        # If the box lies inside outer_box, rescale to the cropped box; otherwise keep crop-relative coords.
        if iy1 >= oy1 - 15 and ix1 >= ox1 - 15 and iy2 <= oy2 + 15 and ix2 <= ox2 + 15:
            oh = max(1, oy2 - oy1)
            ow = max(1, ox2 - ox1)
            ny1 = int(round(((iy1 - oy1) / oh) * 1000))
            nx1 = int(round(((ix1 - ox1) / ow) * 1000))
            ny2 = int(round(((iy2 - oy1) / oh) * 1000))
            nx2 = int(round(((ix2 - ox1) / ow) * 1000))
            rescaled = cls.normalize_box_2d([ny1, nx1, ny2, nx2])
            if rescaled is not None:
                return list(rescaled)
        return list(inner)

    def render_pdf_pages(
        self,
        pdf_doc: Any,
        start_page: int,
        end_page: int,
        file_name: str,
        dpi: int = 180,
    ) -> List[Dict[str, Any]]:
        """Render PNG images for a range of 1-based physical PDF pages."""
        if pdf_doc is None or getattr(pdf_doc, "page_count", 0) <= 0:
            return []

        slug = self.doc_slug(file_name)
        doc_dir = self._doc_dir(file_name)
        s = max(1, min(int(start_page), pdf_doc.page_count))
        e = max(s, min(int(end_page), pdf_doc.page_count))
        rendered: List[Dict[str, Any]] = []

        for page_num in range(s, e + 1):
            out_name = f"page_{page_num}.png"
            out_path = doc_dir / out_name
            if not out_path.exists():
                page = pdf_doc[page_num - 1]
                pix = page.get_pixmap(dpi=dpi)
                pix.save(str(out_path))
            rendered.append({
                "page_number": page_num,
                "image_url": f"{self.url_prefix}/{slug}/{out_name}",
                "local_path": str(out_path),
            })
        return rendered

    @staticmethod
    def extract_pdf_slice_bytes(pdf_doc: Any, start_page: int, end_page: int) -> bytes:
        """Create a standalone sub-PDF containing physical pages ``start_page..end_page``."""
        if pdf_doc is None or getattr(pdf_doc, "page_count", 0) <= 0:
            return b""
        import fitz

        s = max(1, min(int(start_page), pdf_doc.page_count))
        e = max(s, min(int(end_page), pdf_doc.page_count))
        sub_doc = fitz.open()
        try:
            sub_doc.insert_pdf(pdf_doc, from_page=s - 1, to_page=e - 1)
            return sub_doc.tobytes()
        finally:
            sub_doc.close()

    def crop_pdf_figure(
        self,
        pdf_doc: Any,
        page_number: int,
        box_2d: Sequence[int | float],
        file_name: str,
        figure_id: str,
        dpi: int = 250,
    ) -> Optional[Tuple[str, str]]:
        """Crop a normalized ``[ymin, xmin, ymax, xmax]`` region from a PDF page at high DPI."""
        if pdf_doc is None or getattr(pdf_doc, "page_count", 0) <= 0:
            return None
        bounds = self.normalize_box_2d(box_2d)
        if bounds is None:
            return None

        import fitz

        p_num = max(1, min(int(page_number), pdf_doc.page_count))
        page = pdf_doc[p_num - 1]
        rect_w = float(page.rect.width)
        rect_h = float(page.rect.height)
        y1, x1, y2, x2 = bounds

        pad = 10.0
        clip = fitz.Rect(
            max(0.0, (x1 / 1000.0) * rect_w - pad),
            max(0.0, (y1 / 1000.0) * rect_h - pad),
            min(rect_w, (x2 / 1000.0) * rect_w + pad),
            min(rect_h, (y2 / 1000.0) * rect_h + pad),
        )
        if clip.is_empty or clip.width < 4 or clip.height < 4:
            clip = page.rect

        pix = page.get_pixmap(clip=clip, dpi=dpi)
        safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", figure_id).strip("_") or "figure"
        slug = self.doc_slug(file_name)
        out_path = self._doc_dir(file_name) / f"{safe_id}.png"
        pix.save(str(out_path))
        return f"{self.url_prefix}/{slug}/{safe_id}.png", str(out_path)

    def crop_from_page_image(
        self,
        *,
        file_name: str,
        page_number: int,
        box_2d: Sequence[int | float],
        crop_id: str,
        page_image_url_or_path: str = "",
    ) -> Optional[Tuple[str, str]]:
        """Crop a normalized ``[ymin, xmin, ymax, xmax]`` region from an already rendered page PNG."""
        source_path = self.resolve_local_path(page_image_url_or_path) if page_image_url_or_path else None
        if source_path is None:
            candidate = self._doc_dir(file_name) / f"page_{max(1, int(page_number))}.png"
            if candidate.exists() and candidate.is_file():
                source_path = candidate
        if source_path is None:
            return None

        bounds = self.normalize_box_2d(box_2d)
        if bounds is None:
            return None

        from PIL import Image

        with Image.open(source_path) as img:
            width, height = img.size
            if width <= 0 or height <= 0:
                return None
            y1, x1, y2, x2 = bounds
            pad = 6
            left = max(0, int(round((x1 / 1000.0) * width)) - pad)
            top = max(0, int(round((y1 / 1000.0) * height)) - pad)
            right = min(width, int(round((x2 / 1000.0) * width)) + pad)
            bottom = min(height, int(round((y2 / 1000.0) * height)) + pad)
            if right - left < 8 or bottom - top < 8:
                left, top, right, bottom = 0, 0, width, height
            cropped = img.crop((left, top, right, bottom))
            safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", crop_id).strip("_") or "crop"
            slug = self.doc_slug(file_name)
            doc_dir = self._doc_dir(file_name)
            out_path = doc_dir / f"{safe_id}.png"
            img_filename = getattr(img, "filename", None)
            same_as_source = bool(
                img_filename and type(out_path)(img_filename).resolve() == out_path.resolve()
            )
            if re.fullmatch(r"page_\d+", safe_id) or same_as_source:
                safe_id = f"{safe_id}_crop_{left}_{top}_{right}_{bottom}"
                out_path = doc_dir / f"{safe_id}.png"
            cropped.save(str(out_path))
            return f"{self.url_prefix}/{slug}/{safe_id}.png", str(out_path)

    def save_image_bytes(
        self,
        image_bytes: bytes,
        ext: str,
        file_name: str,
        figure_id: str,
    ) -> Tuple[str, str]:
        """Persist raw image bytes from DOCX/PPTX and return ``(image_url, local_path)``."""
        clean_ext = re.sub(r"[^a-zA-Z0-9]+", "", str(ext or "png")).lower() or "png"
        if clean_ext == "jpeg":
            clean_ext = "jpg"
        safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", figure_id).strip("_") or "figure"
        slug = self.doc_slug(file_name)
        out_name = f"{safe_id}.{clean_ext}"
        out_path = self._doc_dir(file_name) / out_name
        out_path.write_bytes(image_bytes)
        return f"{self.url_prefix}/{slug}/{out_name}", str(out_path)

    def resolve_local_path(self, image_url_or_path: str) -> Optional[Path]:
        """Safely resolve an asset URL or local path confined within ``base_dir``."""
        raw = str(image_url_or_path or "").strip()
        if not raw:
            return None

        root = self.base_dir.resolve()
        if raw.startswith(self.url_prefix + "/"):
            rel = raw[len(self.url_prefix) + 1 :]
            candidate = (root / rel).resolve()
        else:
            candidate = Path(raw).resolve()

        try:
            candidate.relative_to(root)
        except ValueError:
            return None
        return candidate if candidate.exists() and candidate.is_file() else None

    def delete_document_assets(self, file_name: str) -> None:
        """Remove all stored visual assets belonging to one document."""
        if not file_name or not str(file_name).strip():
            return
        shutil.rmtree(self.base_dir / self.doc_slug(file_name), ignore_errors=True)
