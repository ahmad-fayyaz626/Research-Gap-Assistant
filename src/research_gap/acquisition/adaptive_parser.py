"""Isolated native PDF observations and conditional installed-layout recovery."""

import importlib.metadata
import json
import re
import sys
from hashlib import sha256
from math import isfinite
from time import process_time
from unicodedata import normalize
from unittest.mock import patch

import pymupdf

from ..document import DocumentPage, DocumentRegion, RegionGap, SourceLine


ROLES = {"text", "caption", "section-header", "list-item"}


def _fingerprint(package: str) -> str:
    return f"{package}@{importlib.metadata.version(package)}"


def _invalid(text: str) -> bool:
    return "\ufffd" in text or any(ord(char) < 32 and char not in "\n\t" for char in text)


def _tokens(text: str) -> list[str]:
    # Comparison only. The text committed to the index remains native and verbatim.
    text = normalize("NFKC", text).casefold()
    return re.findall(r"\w+", re.sub(r"</?(?:sup|sub|br)[^>]*>", "", text))


def _alignment(text: str) -> str:
    # Only remove recognized Markdown formatting, never mathematical punctuation.
    text = re.sub(r"(?m)^\s*#{1,6}\s+", "", text)
    text = re.sub(r"\*\*([^*]+)\*\*|(?<!\w)_([^_]+)_(?!\w)", lambda m: m[1] or m[2], text)
    return " ".join(normalize("NFC", text).split())


def _box_union(lines):
    return (min(box[0] for box, _ in lines), min(box[1] for box, _ in lines),
            max(box[2] for box, _ in lines), max(box[3] for box, _ in lines))


def _inside(item, container) -> bool:
    return all(isfinite(value) for value in item) and (
        container[0] - 2 <= item[0] < item[2] <= container[2] + 2
        and container[1] - 2 <= item[1] < item[3] <= container[3] + 2
    )


def _sequence_valid(lines) -> bool:
    for (first, _), (second, _) in zip(lines, lines[1:]):
        # A prose block moves down the page or right along the same baseline.
        if second[1] < first[1] - 2:
            return False
        if abs(second[1] - first[1]) <= 2:
            if second[0] < first[2] - 2 or second[0] - first[2] > 18:
                return False
        elif min(first[2], second[2]) <= max(first[0], second[0]):
            return False
        elif second[1] - first[3] > 1.6 * max(first[3] - first[1], second[3] - second[1]):
            return False
    return True


def _region(page: int, lines: list, order: str, role="native_text") -> DocumentRegion:
    text = "\n".join(text for _, text in lines)
    digest = sha256(text.encode()).hexdigest()
    key = sha256(json.dumps([page, [(box, value) for box, value in lines]], ensure_ascii=False).encode()).hexdigest()
    spans = []
    start = 0
    for box, value in lines:
        end = start + len(value)
        spans.append(SourceLine(start=start, end=end, box=box))
        start = end + 1
    return DocumentRegion(id=key, text=text, text_sha256=digest, lines=tuple(spans),
                          parser_revision=_fingerprint("PyMuPDF"), order_revision=order, role=role)


def _line_key(box, text):
    return tuple(box), text


def _overlap(first, second) -> bool:
    x0, y0, x1, y1 = first
    a0, b0, a1, b1 = second
    area = max(0, min(x1, a1) - max(x0, a0)) * max(0, min(y1, b1) - max(y0, b0))
    return area > .65 * min((x1 - x0) * (y1 - y0), (a1 - a0) * (b1 - b0))


def _native(page):
    layout = page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
    width, height = page.cropbox.width, page.cropbox.height
    accepted, gaps, candidates = [], [], []
    used = set()
    for item in layout["blocks"]:
        if item["type"] != 0:
            continue
        grouped = [[]]
        for line in item["lines"]:
            raw = "".join(span["text"] for span in line["spans"])
            text = raw.strip()
            if not text and not _invalid(raw):
                continue
            box = tuple(line["bbox"])
            if not _inside(box, (0, 0, width, height)) or _invalid(raw) or line["wmode"] or line["dir"][0] < .99:
                gaps.append(RegionGap(reason="invalid_or_unsupported_native_line", box=box if all(map(isfinite, box)) else None))
                grouped.append([])
                continue
            grouped[-1].append((box, text))
        for lines in filter(None, grouped):
            box = _box_union(lines)
            candidates.extend(lines)
            if not _sequence_valid(lines):
                gaps.append(RegionGap(reason="unverified_native_block", box=box))
                continue
            if len(_tokens(" ".join(value for _, value in lines))) < 4:
                gaps.append(RegionGap(reason="unclassified_short_block", box=box))
                continue
            keys = {_line_key(*line) for line in lines}
            if not keys & used and not any(_overlap(bounds, other) for bounds, _ in lines for other, _ in used):
                accepted.append(_region(page.number + 1, lines, "native-block-v2"))
                used.update(keys)
            elif not keys <= used:
                gaps.append(RegionGap(reason="overlapping_native_region", box=box))
    for image in page.get_image_info():
        gaps.append(RegionGap(reason="unreviewed_image", box=tuple(image["bbox"])))
    if page.get_cdrawings():
        # Drawings may encode scientific content that is absent from the text layer.
        gaps.append(RegionGap(reason="unreviewed_vector_content"))
    return accepted, gaps, candidates, used


def _offline(*_args, **_kwargs):
    raise RuntimeError("parser subprocess network access is disabled")


def _fallback(doc, page, candidates, used, gaps):
    # The installed layout adapter proposes grouping. Only native source text is committed.
    with patch("socket.socket.connect", _offline), patch("socket.socket.connect_ex", _offline):
        import pymupdf4llm

        result, = pymupdf4llm.to_markdown(doc, pages=[page.number], page_chunks=True,
                                         use_ocr=False, show_progress=False)
    recovered = []
    for box in result.get("page_boxes", ()):
        if box.get("class") not in ROLES or "pos" not in box:
            continue
        start, end = box["pos"]
        if not 0 <= start < end <= len(result["text"]):
            continue
        proposed = result["text"][start:end]
        if _invalid(proposed):
            continue
        if any(gap.box and gap.reason == "invalid_or_unsupported_native_line"
               and _overlap(box["bbox"], gap.box) for gap in gaps):
            continue
        lines = sorted({(bounds, text) for bounds, text in candidates if _inside(bounds, box["bbox"])},
                       key=lambda line: (round(line[0][1], 1), line[0][0]))
        if not lines or not _sequence_valid(lines):
            continue
        expected = " ".join(text for _, text in lines)
        if len(_tokens(expected)) < 4 or _alignment(expected) != _alignment(proposed):
            continue
        keys = {_line_key(*line) for line in lines}
        if keys & used or any(_overlap(bounds, other) for bounds, _ in lines for other, _ in used):
            continue
        recovered.append(_region(page.number + 1, lines, _fingerprint("pymupdf4llm"), box["class"]))
        used.update(keys)
    return recovered


def _page(doc, number, mode):
    page = doc[number - 1]
    regions, gaps, candidates, used = _native(page)
    if mode == "layout" and gaps:
        try:
            regions.extend(_fallback(doc, page, candidates, used, gaps))
        except Exception:
            gaps.append(RegionGap(reason="layout_adapter_failed"))
    if not regions and not gaps:
        if candidates:
            gaps.append(RegionGap(reason="no_accepted_text"))
        else:
            return DocumentPage(number=number, status="verified_blank")
    return DocumentPage(
        number=number, status="partial" if regions and gaps else "complete" if regions else "unavailable",
        width=page.cropbox.width, height=page.cropbox.height, rotation=page.rotation,
        crop_box=tuple(page.cropbox), regions=tuple(regions), gaps=tuple(gaps),
    )


def _main() -> None:
    started = process_time()
    start, count, page_limit, character_limit = map(int, sys.argv[1:5])
    mode = sys.argv[5]
    pages = []
    try:
        with pymupdf.open(stream=sys.stdin.buffer.read(), filetype="pdf") as doc:
            if doc.is_encrypted or doc.needs_pass or doc.is_repaired or not 0 < doc.page_count <= page_limit:
                print(json.dumps({"error": "unverified_pdf_inventory"}))
                return
            count_total = doc.page_count
            for number in range(start, min(start + count, count_total + 1)):
                try:
                    page = _page(doc, number, mode)
                    length = sum(len(region.text) for region in page.regions)
                    if length > character_limit:
                        page = DocumentPage(number=number, status="unavailable",
                                            gaps=(RegionGap(reason="extracted_text_limit"),))
                    else:
                        character_limit -= length
                except Exception:
                    page = DocumentPage(number=number, status="unavailable", gaps=(RegionGap(reason="pdf_page_error"),))
                pages.append(page.model_dump())
    except (RuntimeError, ValueError):
        print(json.dumps({"error": "corrupt_pdf"}))
        return
    peak_memory = None
    try:
        import psutil

        memory = psutil.Process().memory_info()
        peak_memory = getattr(memory, "peak_wset", None)
    except (ImportError, OSError):
        pass
    print(json.dumps({"total": count_total, "pages": pages, "cpu_seconds": process_time() - started,
                      "peak_working_set_bytes": peak_memory}))


if __name__ == "__main__":
    _main()
