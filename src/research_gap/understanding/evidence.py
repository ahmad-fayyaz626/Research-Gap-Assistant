"""Resolve evidence against the canonical source before judging claim support."""

from ..acquisition.contracts import AcquisitionOutcome
from ..contracts import Passage
from ..rag.provenance import resolve_hit as resolve_hit


def reviewed_all_text(outcome: AcquisitionOutcome, examined: tuple[Passage, ...]) -> bool:
    document = outcome.document
    if document.parsing == "partial":
        return False
    manifest = outcome.representation
    if manifest and manifest.has_text:
        sources = {(page.number, region.id): region.text for page in manifest.pages for region in page.regions}
    else:
        sources = {(page, None): text for page, text in enumerate(document.pages, start=1)} or {(None, None): document.abstract}
    if not examined:
        return False
    for location, text in sources.items():
        if not text:
            continue
        end = 0
        for passage in sorted((p for p in examined if (p.page, p.region_id) == location), key=lambda p: p.start):
            if passage.start > end and text[end:passage.start].strip():
                return False
            end = max(end, passage.end)
        if text[end:].strip():
            return False
    return True
