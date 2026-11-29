"""Pure-Python legacy binary PowerPoint (.ppt / CFBF OLE2) slide and notes extractor.

Supports Compound File Binary Format (CFBF) + [MS-PPT] record parsing without
requiring ``olefile`` or Microsoft Office.
"""

from __future__ import annotations

import struct
from typing import Any, Dict, List, Sequence, Tuple

_CFBF_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_FREESECT = 0xFFFFFFFF
_ENDOFCHAIN = 0xFFFFFFFE
_FATSECT = 0xFFFFFFFD
_DIFSECT = 0xFFFFFFFC

# [MS-PPT] record type IDs
_REC_SLIDE = 0x03EE
_REC_NOTES = 0x03F0
_REC_SLIDE_PERSIST_ATOM = 0x03F3
_REC_MAIN_MASTER = 0x03F8
_REC_PPDRAWING = 0x040C
_REC_TEXT_CHARS_ATOM = 0x0FA0
_REC_TEXT_BYTES_ATOM = 0x0FA8
_REC_SLIDE_LIST_WITH_TEXT = 0x0FF0
_REC_ESCHER_TEXTBOX = 0xF00D


def _decode_ppt_text(raw: bytes, *, unicode_utf16: bool) -> str:
    if not raw:
        return ""
    if unicode_utf16:
        text = raw[: len(raw) - (len(raw) % 2)].decode("utf-16-le", errors="replace")
    else:
        try:
            text = raw.decode("cp1252")
        except Exception:
            text = raw.decode("latin-1", errors="replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0b", "\n")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines).strip()


def _read_cfbf_stream(file_bytes: bytes, target_stream_name: str = "PowerPoint Document") -> bytes:
    """Read a named stream from a Compound File Binary Format (OLE2) container."""
    if not file_bytes or len(file_bytes) < 512 or file_bytes[:8] != _CFBF_MAGIC:
        raise ValueError("Invalid CFBF / OLE2 .ppt header.")

    sector_shift = struct.unpack_from("<H", file_bytes, 0x1E)[0]
    mini_sector_shift = struct.unpack_from("<H", file_bytes, 0x20)[0]
    sector_size = 1 << max(9, min(12, sector_shift))
    mini_sector_size = 1 << max(6, min(9, mini_sector_shift))

    first_dir_sector = struct.unpack_from("<I", file_bytes, 0x30)[0]
    mini_stream_cutoff = struct.unpack_from("<I", file_bytes, 0x38)[0] or 4096
    first_minifat_sector = struct.unpack_from("<I", file_bytes, 0x3C)[0]
    num_minifat_sectors = struct.unpack_from("<I", file_bytes, 0x40)[0]
    first_difat_sector = struct.unpack_from("<I", file_bytes, 0x44)[0]
    num_difat_sectors = struct.unpack_from("<I", file_bytes, 0x48)[0]

    def read_sector(sec_idx: int) -> bytes:
        offset = (sec_idx + 1) * sector_size
        if offset < 0 or offset >= len(file_bytes):
            return b""
        return file_bytes[offset : offset + sector_size]

    # Collect FAT sector indices from header DIFAT + extended DIFAT chain
    fat_sector_ids: List[int] = [
        sec for sec in struct.unpack_from("<109I", file_bytes, 0x4C) if sec < _DIFSECT
    ]
    difat_sec = first_difat_sector
    ints_per_sec = sector_size // 4
    seen_difat: set[int] = set()
    while difat_sec < _DIFSECT and len(seen_difat) < max(1, num_difat_sectors + 1):
        if difat_sec in seen_difat:
            break
        seen_difat.add(difat_sec)
        sec_data = read_sector(difat_sec)
        if len(sec_data) < sector_size:
            break
        entries = struct.unpack_from(f"<{ints_per_sec}I", sec_data, 0)
        for sec in entries[:-1]:
            if sec < _DIFSECT:
                fat_sector_ids.append(sec)
        difat_sec = entries[-1]

    # Build FAT lookup table
    fat: List[int] = []
    for f_sec in fat_sector_ids:
        sec_data = read_sector(f_sec)
        if not sec_data:
            continue
        count = len(sec_data) // 4
        fat.extend(struct.unpack_from(f"<{count}I", sec_data, 0))

    def read_chain(start_sec: int) -> bytes:
        out = bytearray()
        sec = start_sec
        visited: set[int] = set()
        while sec < len(fat) and sec < _DIFSECT and sec not in visited:
            visited.add(sec)
            out.extend(read_sector(sec))
            sec = fat[sec]
        return bytes(out)

    dir_bytes = read_chain(first_dir_sector)
    if not dir_bytes:
        raise ValueError("Empty CFBF directory stream.")

    root_start = _ENDOFCHAIN
    root_size = 0
    found_start: int | None = None
    found_size = 0
    target_lower = target_stream_name.casefold()

    for entry_off in range(0, len(dir_bytes) - 127, 128):
        entry = dir_bytes[entry_off : entry_off + 128]
        name_len = struct.unpack_from("<H", entry, 0x40)[0]
        obj_type = entry[0x42]
        start_sec = struct.unpack_from("<I", entry, 0x74)[0]
        stream_size = struct.unpack_from("<Q", entry, 0x78)[0]
        if sector_size == 512:
            # v3 CFBF stores upper 32 bits as zero/undefined in some writers
            stream_size &= 0xFFFFFFFF
        raw_name = entry[: max(0, min(64, name_len - 2))]
        name = raw_name.decode("utf-16-le", errors="ignore").rstrip("\x00")
        if obj_type == 5:  # Root Storage Entry holds MiniStream
            root_start = start_sec
            root_size = stream_size
        elif obj_type == 2 and name.casefold() == target_lower:
            found_start = start_sec
            found_size = stream_size

    if found_start is None:
        raise ValueError(f"Stream {target_stream_name!r} not found in CFBF archive.")

    if found_size < mini_stream_cutoff and root_start < _DIFSECT and num_minifat_sectors > 0:
        minifat_bytes = read_chain(first_minifat_sector)
        minifat = list(struct.unpack_from(f"<{len(minifat_bytes) // 4}I", minifat_bytes, 0))
        ministream = read_chain(root_start)[:root_size]
        out = bytearray()
        sec = found_start
        visited_mini: set[int] = set()
        while sec < len(minifat) and sec < _DIFSECT and sec not in visited_mini:
            visited_mini.add(sec)
            off = sec * mini_sector_size
            out.extend(ministream[off : off + mini_sector_size])
            sec = minifat[sec]
        return bytes(out[:found_size])

    raw_stream = read_chain(found_start)
    return raw_stream[:found_size] if found_size > 0 else raw_stream


def _collect_text_atoms(buf: bytes, start: int, end: int, out_texts: List[str]) -> None:
    """Recursively collect TextCharsAtom / TextBytesAtom inside a [MS-PPT] container slice."""
    pos = start
    while pos + 8 <= end:
        ver_inst, rec_type, rec_len = struct.unpack_from("<HHI", buf, pos)
        payload_start = pos + 8
        payload_end = min(end, payload_start + rec_len)
        rec_ver = ver_inst & 0x0F
        if rec_type == _REC_MAIN_MASTER:
            pos = payload_end
            continue
        if rec_type == _REC_TEXT_CHARS_ATOM:
            txt = _decode_ppt_text(buf[payload_start:payload_end], unicode_utf16=True)
            if txt and txt not in out_texts:
                out_texts.append(txt)
        elif rec_type == _REC_TEXT_BYTES_ATOM:
            txt = _decode_ppt_text(buf[payload_start:payload_end], unicode_utf16=False)
            if txt and txt not in out_texts:
                out_texts.append(txt)
        elif rec_ver == 0x0F or rec_type in (_REC_SLIDE, _REC_NOTES, _REC_PPDRAWING, _REC_ESCHER_TEXTBOX):
            _collect_text_atoms(buf, payload_start, payload_end, out_texts)
        pos = max(pos + 8, payload_end)


def _parse_slide_list_with_text(buf: bytes, start: int, end: int) -> List[List[str]]:
    """Parse SlideListWithText groups delimited by SlidePersistAtom."""
    groups: List[List[str]] = []
    current: List[str] | None = None
    pos = start
    while pos + 8 <= end:
        ver_inst, rec_type, rec_len = struct.unpack_from("<HHI", buf, pos)
        payload_start = pos + 8
        payload_end = min(end, payload_start + rec_len)
        if rec_type == _REC_SLIDE_PERSIST_ATOM:
            current = []
            groups.append(current)
        elif rec_type in (_REC_TEXT_CHARS_ATOM, _REC_TEXT_BYTES_ATOM):
            txt = _decode_ppt_text(
                buf[payload_start:payload_end],
                unicode_utf16=(rec_type == _REC_TEXT_CHARS_ATOM),
            )
            if txt:
                if current is None:
                    current = []
                    groups.append(current)
                if txt not in current:
                    current.append(txt)
        pos = max(pos + 8, payload_end)
    return groups


def extract_ppt_ole_slides(file_bytes: bytes) -> List[Dict[str, Any]]:
    """Extract ordered slides (title, body, speaker notes) from binary ``.ppt`` bytes."""
    ppt_stream = _read_cfbf_stream(file_bytes, "PowerPoint Document")
    slide_groups: List[List[str]] = []
    notes_groups: List[List[str]] = []
    direct_slides: List[List[str]] = []

    pos = 0
    end = len(ppt_stream)
    while pos + 8 <= end:
        ver_inst, rec_type, rec_len = struct.unpack_from("<HHI", ppt_stream, pos)
        rec_ver = ver_inst & 0x0F
        rec_inst = ver_inst >> 4
        payload_start = pos + 8
        payload_end = min(end, payload_start + rec_len)

        if rec_type == _REC_MAIN_MASTER:
            pos = payload_end
            continue
        if rec_type == _REC_SLIDE_LIST_WITH_TEXT:
            parsed = _parse_slide_list_with_text(ppt_stream, payload_start, payload_end)
            if rec_inst == 0:
                slide_groups.extend(parsed)
            elif rec_inst == 2:
                notes_groups.extend(parsed)
        elif rec_type == _REC_SLIDE:
            texts: List[str] = []
            _collect_text_atoms(ppt_stream, payload_start, payload_end, texts)
            if texts:
                direct_slides.append(texts)
        elif rec_ver == 0x0F:
            # Walk into DocumentContainer (0x03E8) so nested SlideListWithText is reached
            sub_pos = payload_start
            while sub_pos + 8 <= payload_end:
                svi, srt, srl = struct.unpack_from("<HHI", ppt_stream, sub_pos)
                sps = sub_pos + 8
                spe = min(payload_end, sps + srl)
                if srt == _REC_SLIDE_LIST_WITH_TEXT:
                    parsed = _parse_slide_list_with_text(ppt_stream, sps, spe)
                    if (svi >> 4) == 0:
                        slide_groups.extend(parsed)
                    elif (svi >> 4) == 2:
                        notes_groups.extend(parsed)
                elif srt == _REC_SLIDE:
                    texts = []
                    _collect_text_atoms(ppt_stream, sps, spe, texts)
                    if texts:
                        direct_slides.append(texts)
                sub_pos = max(sub_pos + 8, spe)
        pos = max(pos + 8, payload_end)

    resolved_slides = slide_groups if slide_groups else direct_slides
    if slide_groups and direct_slides and len(direct_slides) == len(slide_groups):
        for idx, extra in enumerate(direct_slides):
            for txt in extra:
                if txt not in resolved_slides[idx]:
                    resolved_slides[idx].append(txt)

    output: List[Dict[str, Any]] = []
    for idx, texts in enumerate(resolved_slides, 1):
        clean_parts = [t for t in texts if t.strip()]
        if clean_parts:
            first_lines = clean_parts[0].splitlines()
            title = first_lines[0].strip()
            rem_first = "\n".join(first_lines[1:]).strip()
            body_chunks = ([rem_first] if rem_first else []) + clean_parts[1:]
            body = "\n\n".join(c for c in body_chunks if c.strip()).strip() or title
        else:
            title = f"Slide {idx}"
            body = title
        notes = "\n".join(notes_groups[idx - 1]).strip() if idx - 1 < len(notes_groups) else ""
        output.append({
            "slide_number": idx,
            "title": title[:120] or f"Slide {idx}",
            "body": body,
            "notes": notes,
        })
    return output


def _ppt_record(rec_ver: int, rec_inst: int, rec_type: int, payload: bytes) -> bytes:
    ver_inst = ((rec_inst & 0x0FFF) << 4) | (rec_ver & 0x0F)
    return struct.pack("<HHI", ver_inst, rec_type, len(payload)) + payload


def build_minimal_ppt_ole_bytes(slides: Sequence[Tuple[str, str, str]]) -> bytes:
    """Build a valid CFBF OLE2 ``.ppt`` binary containing slide titles, bodies, and notes."""
    slide_payload = bytearray()
    notes_payload = bytearray()
    for idx, (title, body, notes) in enumerate(slides, 1):
        slide_payload.extend(_ppt_record(0, 0, _REC_SLIDE_PERSIST_ATOM, struct.pack("<IIIII", idx, 0, 1, idx + 255, 0)))
        if title.strip():
            slide_payload.extend(_ppt_record(0, 0, _REC_TEXT_CHARS_ATOM, title.strip().encode("utf-16-le")))
        if body.strip():
            slide_payload.extend(_ppt_record(0, 0, _REC_TEXT_CHARS_ATOM, body.strip().encode("utf-16-le")))
        notes_payload.extend(_ppt_record(0, 0, _REC_SLIDE_PERSIST_ATOM, struct.pack("<IIIII", idx, 0, 1, idx + 511, 0)))
        if notes.strip():
            notes_payload.extend(_ppt_record(0, 0, _REC_TEXT_CHARS_ATOM, notes.strip().encode("utf-16-le")))

    doc_inner = bytearray()
    doc_inner.extend(_ppt_record(0x0F, 0, _REC_SLIDE_LIST_WITH_TEXT, bytes(slide_payload)))
    doc_inner.extend(_ppt_record(0x0F, 2, _REC_SLIDE_LIST_WITH_TEXT, bytes(notes_payload)))
    ppt_stream = _ppt_record(0x0F, 0, 0x03E8, bytes(doc_inner))

    sector_size = 512
    # Pad stream to >= 4096 bytes (regular FAT storage, avoids mini-stream ambiguity)
    padded_stream = ppt_stream.ljust(max(4096, ((len(ppt_stream) + sector_size - 1) // sector_size) * sector_size), b"\x00")
    stream_sectors = len(padded_stream) // sector_size

    # Layout: sec 0 = FAT, sec 1 = Directory, secs 2..(2 + stream_sectors - 1) = ppt_stream
    total_sectors = 2 + stream_sectors
    fat_entries = [_FREESECT] * (sector_size // 4)
    fat_entries[0] = _FATSECT
    fat_entries[1] = _ENDOFCHAIN
    for i in range(stream_sectors):
        sec_id = 2 + i
        fat_entries[sec_id] = (sec_id + 1) if (i + 1 < stream_sectors) else _ENDOFCHAIN
    fat_sector = struct.pack(f"<{sector_size // 4}I", *fat_entries)

    def dir_entry(name: str, obj_type: int, start_sec: int, size: int) -> bytes:
        buf = bytearray(128)
        name_bytes = (name + "\x00").encode("utf-16-le") if name else b""
        buf[: len(name_bytes)] = name_bytes
        struct.pack_into("<H", buf, 0x40, len(name_bytes))
        buf[0x42] = obj_type
        buf[0x43] = 1  # black RB node
        struct.pack_into("<III", buf, 0x44, _FREESECT, _FREESECT, 1 if obj_type == 5 else _FREESECT)
        struct.pack_into("<II", buf, 0x74, start_sec, size)
        return bytes(buf)

    dir_sector = (
        dir_entry("Root Entry", 5, _ENDOFCHAIN, 0)
        + dir_entry("PowerPoint Document", 2, 2, len(ppt_stream))
        + (b"\x00" * (128 * 2))
    )

    header = bytearray(512)
    header[:8] = _CFBF_MAGIC
    struct.pack_into("<HHHH", header, 0x18, 0x003E, 0x0003, 0xFFFE, 9)
    struct.pack_into("<H", header, 0x20, 6)
    struct.pack_into("<I", header, 0x2C, 1)  # 1 FAT sector
    struct.pack_into("<I", header, 0x30, 1)  # Directory at sector 1
    struct.pack_into("<I", header, 0x38, 4096)
    struct.pack_into("<IIII", header, 0x3C, _ENDOFCHAIN, 0, _ENDOFCHAIN, 0)
    difat = [_FREESECT] * 109
    difat[0] = 0
    struct.pack_into("<109I", header, 0x4C, *difat)

    assert len(header) == 512 and total_sectors >= 10
    return bytes(header) + fat_sector + dir_sector + padded_stream


__all__ = ["extract_ppt_ole_slides", "build_minimal_ppt_ole_bytes"]
