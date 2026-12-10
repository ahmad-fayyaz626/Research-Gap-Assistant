"""Resolve a retrieved passage against its exact committed source span."""

from ..acquisition.contracts import AcquisitionOutcome
from ..contracts import Passage
from .contracts import RetrievedPassage


def resolve_hit(outcome: AcquisitionOutcome, hit: RetrievedPassage, stored: Passage | None) -> bool:
    document = outcome.document
    passage = hit.passage
    if (hit.version_id != document.version_id or passage.document_id != document.id
            or passage.study_id != outcome.study_id or passage != stored):
        return False
    manifest = outcome.representation
    if passage.region_id:
        if (manifest is None or passage.representation_id != manifest.id or passage.page is None
                or not 1 <= passage.page <= len(manifest.pages)):
            return False
        region = next((region for region in manifest.pages[passage.page - 1].regions if region.id == passage.region_id), None)
        source = region.text if region else None
    elif passage.page is None:
        source = document.abstract if not document.pages and not (manifest and manifest.has_text) else None
    else:
        source = document.pages[passage.page - 1] if passage.page <= len(document.pages) else None
    return bool(source and passage.start < passage.end <= len(source)
                and source[passage.start:passage.end] == passage.quote)
