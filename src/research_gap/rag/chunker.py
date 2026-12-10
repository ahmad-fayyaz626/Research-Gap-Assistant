"""Split stored text into exact slices without rewriting the source."""

from bisect import bisect_left, bisect_right
import re

from ..acquisition.repository import stable_key
from ..contracts import Passage, SourceDocument
from ..document import DocumentRepresentation
from ..embeddings import EmbeddingTokenLimitError
from .contracts import ChunkConfig, PassageTokenizer


def _paragraph_boundaries(text: str, starts: list[int]) -> list[int]:
    boundaries = set()
    block_start = 0
    for separator in re.finditer(r"\n[ \t]*\n", text):
        block = text[block_start:separator.start()].strip()
        block_start = separator.end()
        # Keep a short standalone heading with the text it introduces when possible.
        if block and "\n" not in block and len(block.split()) <= 12 and not block.endswith((".", "!", "?")):
            continue
        boundaries.add(bisect_left(starts, block_start))
    return sorted(boundaries)


def _page_spans(text: str, config: ChunkConfig, tokenizer: PassageTokenizer):
    starts = [start for start, _ in tokenizer.token_offsets(text)]
    if not starts:
        raise EmbeddingTokenLimitError("non-blank source text yielded no content tokens")
    if config.max_tokens + tokenizer.special_tokens > tokenizer.max_input_tokens:
        raise EmbeddingTokenLimitError("passage budget leaves insufficient room for special tokens")

    # Stored PDF text uses blank lines between blocks, including section headings.
    boundaries = _paragraph_boundaries(text, starts)
    starts.append(len(text))
    token_count = len(starts) - 1
    left = 0
    while left < token_count:
        start = starts[left] if left else 0
        right = min(left + config.max_tokens, token_count)
        if right < token_count:
            boundary = bisect_right(boundaries, right)
            if boundary and boundaries[boundary - 1] > left + config.overlap_tokens:
                right = boundaries[boundary - 1]

        # Retokenize the exact slice. A token split inside a word can change its count.
        while right > left:
            end = starts[right]
            if end > start and len(tokenizer.token_offsets(text[start:end])) <= config.max_tokens:
                break
            right -= 1
        if right == left:
            raise EmbeddingTokenLimitError("no exact source slice fits the passage token limit")
        yield start, end
        if right == token_count:
            break

        next_left = max(left + 1, right - config.overlap_tokens)
        # Multiple tokens can share a source offset. Advance by characters too.
        next_left = bisect_right(starts, start, next_left, right + 1)
        while next_left < right and len(tokenizer.token_offsets(text[starts[next_left]:end])) > config.overlap_tokens:
            next_left += 1
        left = next_left


def chunk_document(
    document: SourceDocument, study_id: str, config: ChunkConfig, tokenizer: PassageTokenizer,
    representation: DocumentRepresentation | None = None,
) -> tuple[Passage, ...]:
    sources = [(number, text, None) for number, text in enumerate(document.pages, start=1)]
    if representation and representation.has_text:
        sources = [(page.number, region.text, region.id) for page in representation.pages for region in page.regions]
    if not sources and document.abstract:
        sources = [(None, document.abstract, None)]
    passages = []
    config_key = config.key
    for page, text, region_id in sources:
        if not text.strip():
            continue
        for start, end in _page_spans(text, config, tokenizer):
            passages.append(Passage(
                id=stable_key(document.id, str(page), str(start), str(end), config_key,
                              *((representation.id, region_id) if region_id else ())),
                study_id=study_id, document_id=document.id, page=page, start=start, end=end,
                quote=text[start:end], region_id=region_id,
                representation_id=representation.id if region_id else None,
            ))
    return tuple(passages)
