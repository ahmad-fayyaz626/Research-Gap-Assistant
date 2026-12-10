"""Bound native parsing and layout recovery, checkpointing each subprocess unit."""

from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic

from ..document import DocumentPage, DocumentRepresentation, RegionGap
from .parser import ParseError
from .repository import stable_key


def _layout_revision() -> str:
    try:
        return version("pymupdf4llm")
    except PackageNotFoundError:
        return "unavailable"


def _missing(page: int, reason: str) -> DocumentPage:
    return DocumentPage(number=page, status="unavailable", gaps=(RegionGap(reason=reason),))


def process_pdf(data, *, repository, config, study_id, version_id, seconds):
    digest = sha256(data).hexdigest()
    source = stable_key(repository.ids.session_id, study_id, version_id, digest)
    layout = _layout_revision()
    implementation = sha256(Path(__file__).with_name("adaptive_parser.py").read_bytes()).hexdigest()
    controller = sha256(Path(__file__).read_bytes()).hexdigest()
    policy = stable_key("adaptive-layout-v1", implementation, controller, version("PyMuPDF"), layout, str(config.max_pages),
                        str(config.max_characters), str(config.fallback_pages), str(config.parser_batch_pages),
                        str(config.processing_seconds), str(config.timeout_seconds))
    deadline = monotonic() + min(seconds, config.processing_seconds)

    def dispatch(start, count, mode, characters):
        nonlocal deadline
        key = stable_key(source, policy, mode, str(start), str(count), str(characters))
        saved = repository.parser_checkpoint(study_id, key)
        if saved is not None and saved["status"] == "settled":
            deadline -= saved["elapsed_seconds"] or 0
            return json.loads(saved["result"])
        if saved is not None:
            deadline -= saved["reserved_seconds"]
        if saved is not None and (mode == "layout" or saved["attempt"] >= 2):
            return {"error": "parser_attempt_unresolved"}
        remaining = min(config.timeout_seconds, deadline - monotonic())
        if remaining <= 0:
            return {"error": "processing_deadline"}
        attempt = 1 if saved is None else saved["attempt"] + 1
        repository.reserve_parser(study_id, key, attempt, remaining)
        started = monotonic()
        try:
            result = subprocess.run(
                [sys.executable, "-m", "research_gap.acquisition.adaptive_parser", str(start), str(count),
                 str(config.max_pages), str(characters), mode],
                input=data, capture_output=True, timeout=remaining, check=True,
            )
            outcome = json.loads(result.stdout)
        except subprocess.TimeoutExpired:
            outcome = {"error": "parser_timeout"}
        except (subprocess.CalledProcessError, OSError, ValueError):
            outcome = {"error": "parser_process_failed"}
        repository.settle_parser(study_id, key, attempt, monotonic() - started, outcome)
        return outcome

    batch = config.parser_batch_pages
    characters = config.max_characters
    first = dispatch(1, batch, "native", characters)
    if "error" in first:
        # A crashing batch can still have a readable inventory and healthy sibling pages.
        if first["error"] in {"parser_timeout", "parser_process_failed", "parser_attempt_unresolved"}:
            first = dispatch(1, 0, "inventory", characters)
        if "error" in first:
            raise ParseError(first["error"])
    total = first["total"]
    pages = [DocumentPage.model_validate(page) for page in first["pages"]]
    if not pages:
        batch = 1
    characters -= sum(len(region.text) for page in pages for region in page.regions)
    for start in range(len(pages) + 1, total + 1, batch):
        outcome = dispatch(start, batch, "native", characters)
        if "error" in outcome and batch > 1 and outcome["error"] != "processing_deadline":
            units = [dispatch(number, 1, "native", characters)
                     for number in range(start, min(total + 1, start + batch))]
        else:
            units = [outcome]
        recovered = {value["number"]: DocumentPage.model_validate(value)
                     for unit in units for value in unit.get("pages", ())}
        for number in range(start, min(total + 1, start + batch)):
            page = recovered.get(number)
            size = sum(len(region.text) for region in page.regions) if page else 0
            if size > characters:
                page = _missing(number, "extracted_text_limit")
            elif page is None:
                page = _missing(number, outcome.get("error", "missing_page_result"))
            else:
                characters -= size
            pages.append(page)

    # Keep accepted primary regions intact. A layout attempt may add only newly aligned source lines.
    remaining_fallback = config.fallback_pages if layout != "unavailable" else 0
    for position, page in enumerate(pages):
        if not remaining_fallback or monotonic() >= deadline:
            break
        if not any(gap.reason in {"unverified_native_block", "unclassified_short_block"} for gap in page.gaps):
            continue
        remaining_fallback -= 1
        current_size = sum(len(region.text) for region in page.regions)
        response = dispatch(page.number, 1, "layout", characters + current_size)
        if not response.get("pages"):
            continue
        candidate = DocumentPage.model_validate(response["pages"][0])
        if {region.id for region in page.regions} <= {region.id for region in candidate.regions}:
            added = sum(len(region.text) for region in candidate.regions) - current_size
            if 0 < added <= characters:
                pages[position] = candidate
                characters -= added
    representation_key = stable_key(source, policy, *(page.model_dump_json() for page in pages))
    return DocumentRepresentation(id=representation_key, source_id=source, pdf_sha256=digest,
                                  policy_revision=policy, pages=tuple(pages))
