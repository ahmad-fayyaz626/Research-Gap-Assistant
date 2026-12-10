"""Build canonical page text and map each text block back to the PDF."""

from dataclasses import dataclass
import json
from math import isfinite
import subprocess
import sys

import pymupdf

from ..contracts import Contract


class ParseError(Exception):
    """A safe diagnostic for a PDF whose text cannot be used."""

    def __init__(self, reason: str, page: int | None = None):
        super().__init__(reason)
        self.page = page


class TextBlock(Contract):
    page: int
    bbox: tuple[float, float, float, float]
    start: int
    end: int
    rotated: bool = False


@dataclass(frozen=True)
class ParsedPDF:
    pages: tuple[str, ...]
    blocks: tuple[TextBlock, ...]


@dataclass(frozen=True)
class _Block:
    box: tuple[float, float, float, float]
    text: str
    rotated: bool


def _vertical(block: _Block) -> tuple[float, float]:
    return block.box[1], block.box[0]


def _reading_order(blocks: list[_Block], center: float) -> list[_Block]:
    left = [block for block in blocks if block.box[2] <= center]
    right = [block for block in blocks if block.box[0] >= center]
    spanning = sorted(
        (block for block in blocks if block.box[0] < center < block.box[2]),
        key=_vertical,
    )
    if not left or not right:
        return sorted(blocks, key=_vertical)

    # A full-width heading or caption divides the page into independent bands.
    # A block spanning the gutter alongside body text has no reliable order here.
    ordered = []
    bottom = float("-inf")
    for divider in spanning:
        top = divider.box[1]
        if top < bottom or any(
            block.box[1] < divider.box[3] and block.box[3] > top
            for block in (*left, *right)
        ):
            raise ParseError("ambiguous_reading_order")
        for column in (left, right):
            ordered.extend(
                sorted(
                    (block for block in column if bottom <= block.box[1] < top),
                    key=_vertical,
                )
            )
        ordered.append(divider)
        bottom = divider.box[3]
    for column in (left, right):
        ordered.extend(
            sorted((block for block in column if block.box[1] >= bottom), key=_vertical)
        )
    return ordered


def _page_text(page: pymupdf.Page) -> tuple[str, tuple[TextBlock, ...]]:
    # The dictionary exposes line direction without loading image bytes.
    layout = page.get_text(
        "dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    )
    blocks = []
    for item in layout["blocks"]:
        if item["type"] != 0:
            continue
        lines = item["lines"]
        if any(line["wmode"] or line["dir"][0] < -0.01 for line in lines):
            raise ParseError("unsupported_text_direction")
        rotated = {abs(line["dir"][1]) > 0.01 for line in lines}
        if len(rotated) > 1:
            raise ParseError("mixed_block_directions")
        text = "\n".join(
            "".join(span["text"] for span in line["spans"]) for line in lines
        )
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text:
            continue
        if "\ufffd" in text or any(
            ord(character) < 32 and character not in "\n\t" for character in text
        ):
            raise ParseError("invalid_extracted_characters")
        if not all(isfinite(value) for value in item["bbox"]):
            raise ParseError("invalid_text_geometry")
        blocks.append(_Block(tuple(item["bbox"]), text, True in rotated))
    body = [block for block in blocks if not block.rotated]
    if not body:
        raise ParseError("empty_extracted_page")

    # PyMuPDF reports text coordinates before page rotation.
    center = page.cropbox.width / 2
    ordered = _reading_order(body, center)
    # Preserve rotated axis labels and margin stamps without interleaving them with prose.
    ordered.extend(sorted((block for block in blocks if block.rotated), key=_vertical))
    offsets = []
    start = 0
    for block in ordered:
        end = start + len(block.text)
        offsets.append(
            TextBlock(
                page=page.number + 1,
                bbox=block.box,
                start=start,
                end=end,
                rotated=block.rotated,
            )
        )
        start = end + 2
    return "\n\n".join(block.text for block in ordered), tuple(offsets)


def parse_pdf(data: bytes, *, max_pages: int, max_characters: int) -> ParsedPDF:
    pages = []
    blocks = []
    remaining_characters = max_characters
    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass or pdf.is_encrypted:
                raise ParseError("encrypted_pdf")
            if pdf.is_repaired:
                raise ParseError("repaired_pdf")
            if not pdf.page_count:
                raise ParseError("empty_pdf")
            if pdf.page_count > max_pages:
                raise ParseError("page_limit")
            for page in pdf:
                try:
                    text, page_blocks = _page_text(page)
                except ParseError as error:
                    raise ParseError(str(error), page=page.number + 1) from error
                remaining_characters -= len(text)
                if remaining_characters < 0:
                    raise ParseError("extracted_text_limit")
                pages.append(text)
                blocks.extend(page_blocks)
    except (pymupdf.FileDataError, RuntimeError, ValueError) as error:
        raise ParseError("corrupt_pdf") from error
    return ParsedPDF(tuple(pages), tuple(blocks))


def parse_in_subprocess(
    data: bytes, *, max_pages: int, max_characters: int, timeout: float
) -> ParsedPDF:
    """Keep a PDF parser crash or timeout from taking down the worker."""
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "research_gap.acquisition.parser",
                str(max_pages),
                str(max_characters),
            ],
            input=data,
            capture_output=True,
            timeout=timeout,
            check=True,
        )
        payload = json.loads(result.stdout)
        if "error" in payload:
            raise ParseError(payload["error"], payload.get("page"))
        return ParsedPDF(
            tuple(payload["pages"]),
            tuple(TextBlock.model_validate(block) for block in payload["blocks"]),
        )
    except subprocess.TimeoutExpired as error:
        raise ParseError("pdf_parse_timeout") from error
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError) as error:
        raise ParseError("pdf_parser_process_failed") from error


def _main() -> None:
    try:
        pdf = parse_pdf(
            sys.stdin.buffer.read(),
            max_pages=int(sys.argv[1]),
            max_characters=int(sys.argv[2]),
        )
        payload = {
            "pages": pdf.pages,
            "blocks": [block.model_dump() for block in pdf.blocks],
        }
    except ParseError as error:
        payload = {"error": str(error), "page": error.page}
    print(json.dumps(payload))


if __name__ == "__main__":
    _main()
