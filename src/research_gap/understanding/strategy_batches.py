"""Plan exact canonical source slices without using the retrieval index."""

from collections.abc import Callable, Iterator

from ..acquisition.contracts import AcquisitionOutcome
from ..acquisition.repository import stable_key
from ..contracts import Passage


def _regions(source: AcquisitionOutcome) -> Iterator[tuple[int | None, str | None, str]]:
    if source.representation and source.representation.has_text:
        for page in source.representation.pages:
            for region in page.regions:
                yield page.number, region.id, region.text
    elif source.document.pages:
        for number, text in enumerate(source.document.pages, 1):
            yield number, None, text
    elif source.document.abstract:
        yield None, None, source.document.abstract


def source_slices(source: AcquisitionOutcome, fits: Callable[[Passage], bool]) -> tuple[Passage, ...]:
    result = []
    document = source.document
    for page, region, text in _regions(source):
        start = 0

        def passage(end):
            return Passage(id=stable_key("canonical-analysis-slice-v1", document.id, document.version_id,
                                        document.representation_id or "", str(page), region or "",
                                        str(start), str(end)),
                           study_id=source.study_id, document_id=document.id, page=page, start=start, end=end,
                           quote=text[start:end], region_id=region,
                           representation_id=document.representation_id if region else None)

        while start < len(text):
            full = passage(len(text))
            if fits(full):
                result.append(full)
                break
            if not fits(passage(start + 1)):
                # Keep the exact unreviewed slice visible when even one character cannot be sent.
                result.append(full)
                break
            low, high = start + 1, len(text)
            while low + 1 < high:
                middle = (low + high) // 2
                if fits(passage(middle)):
                    low = middle
                else:
                    high = middle
            boundary_start = start + (low - start) * 3 // 4
            boundary = text.rfind("\n\n", boundary_start, low)
            end = boundary + 2 if boundary >= boundary_start else low
            picked = passage(end)
            result.append(picked if fits(picked) else passage(low))
            start = result[-1].end
    return tuple(result)


def pack_slices(slices: tuple[Passage, ...], fits: Callable[[tuple[Passage, ...]], bool]):
    batch: tuple[Passage, ...] = ()
    for passage in slices:
        if batch and not fits((*batch, passage)):
            yield batch
            batch = ()
        batch = (*batch, passage)
    if batch:
        yield batch
