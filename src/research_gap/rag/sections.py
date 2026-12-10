"""Find conservative section cues without changing canonical source text."""

import re
from dataclasses import dataclass
from unicodedata import normalize

from ..document import DocumentRepresentation

_NUMBER = r"(?:\d+(?:\.\d+)*\.?\s+)?"
_HEADINGS = {
    "background": r"abstract|introduction|motivation|background|related work",
    "methods": r"methods?|methodology|approach|model|architecture|experimental setup",
    "data": r"datasets?|data sources?|materials",
    "results": r"evaluation|experiments?|results?|discussion|conclusions?",
    "limitations": r"limitations?|future work|threats to validity",
    "other": r"appendix(?:\s+[a-z0-9]+)?|supplementary material|acknowledg(?:e)?ments",
}
_REFERENCES = r"references|bibliography|literature cited"
_YEAR = re.compile(r"\b(?:19|20)\d{2}[a-z]?\b")
_ENTRY = re.compile(r"(?m)^\s*(?:\[\d{1,3}\]|\d{1,3}[.)])\s+[A-Z]")
_AUTHOR = re.compile(r"(?m)(?:^|[.;])\s*[A-Z][\w'’-]+,\s+[A-Z]\.|\b[A-Z]\.\s*[A-Z][a-z]+")
_PUBLICATION = re.compile(r"\b(?:in proceedings of|arxiv preprint|arxiv:\d|doi:\s*10\.|university press|ph\.?d\.? thesis)", re.I)
_VENUE = re.compile(r"\b(?:proceedings|journal|transactions|conference|arxiv|workshop|symposium|press)\b", re.I)
_REFERENCE_TAIL = re.compile(r"(?:[,:]\s*|\b)(?:19|20)\d{2}[a-z]?\.?(?:\s*URL\b.*)?$", re.I)
_ENTRY_START = re.compile(r"^\[\d{1,3}\]\s+")
_AUTHOR_START = re.compile(r"^(?:[A-Z][\w'’-]+,\s+[A-Z]|(?:[A-Z][\w'’-]+\s+){1,3}[A-Z][\w'’-]+\.\s+(?:19|20)\d\d)")
_YEAR_START = re.compile(r"^(?:19|20)\d\d[a-z]?\.\s+[A-Z]")

FIELD_SECTIONS = {
    "problem": {"background"}, "methods": {"methods"}, "datasets": {"data", "methods"},
    "metrics": {"methods", "results"}, "findings": {"results"}, "limitations": {"limitations", "results"},
}


_BRACKET_CITATION = re.compile(r"\[\d{1,4}(?:\s*[,\-]\s*\d{1,4})*\]")
_ET_AL = re.compile(r"\bet al\.", re.I)
_PAREN_YEAR_TAIL = re.compile(r"\(\s*(?:19|20)\d{2}\s*\)\.?$")
_NUMBERED_AUTHOR = re.compile(r"^\[\d{1,4}\]\s+[A-Z][\w'-]+,\s+[A-Z]\.")
_RESULT_PROSE = re.compile(r"\b(?:we|our)\s+(?:find|found|show|report|observe|achieve|results|experiments)\b", re.I)


def citation_dense_chunk(text: str) -> bool:
    """Recognize reference-list chunks and fragments, subject to a location guard."""
    text = normalize("NFKC", text).strip()
    if _RESULT_PROSE.search(text):
        return False
    brackets = len(_BRACKET_CITATION.findall(text))
    years = len(_YEAR.findall(text))
    authors = len(_ET_AL.findall(text)) + len(_AUTHOR.findall(text))
    markers = brackets + years + authors
    words = max(1, len(text.split()))
    return bool(
        (markers >= 4 and markers * 20 >= words and (brackets > 0 or years >= 2) and authors > 0)
        or _NUMBERED_AUTHOR.search(text)
        or (words <= 45 and years and _VENUE.search(text) and _PAREN_YEAR_TAIL.search(text))
    )


@dataclass
class SectionCues:
    labels: dict[tuple[int, str], str]
    bibliography: set[tuple[int, str]]


def section_cues(source: DocumentRepresentation | None) -> SectionCues:
    cues = SectionCues({}, set())
    if source is None:
        return cues
    in_references = False
    for page in source.pages:
        heading = None
        for region in page.regions:
            text = normalize("NFKC", region.text).strip()
            first, _, rest = text.partition("\n")
            location = (page.number, region.id)
            if re.fullmatch(_NUMBER + f"(?:{_REFERENCES})", first.strip(), re.I):
                in_references = True
                heading = None
                if not rest.strip():
                    cues.bibliography.add(location)
                    continue
            else:
                section = next((name for name, pattern in _HEADINGS.items()
                                if re.fullmatch(_NUMBER + f"(?:{pattern})", first.strip(), re.I)), None)
                if section:
                    in_references = False
                    heading = (section, region.lines[0].box)
            entries = len(_ENTRY.findall(text))
            authors = len(_AUTHOR.findall(text))
            years = len(_YEAR.findall(text))
            publication = bool(_PUBLICATION.search(text))
            entry_start = bool(_ENTRY_START.match(text))
            citation_start = bool(_AUTHOR_START.match(text) or _YEAR_START.match(text))
            # A References heading alone does not justify excluding adjacent prose.
            reference_fragment = (publication or
                                  years and (_VENUE.search(text) or _REFERENCE_TAIL.search(text)))
            tail_fragment = bool((publication or years and _VENUE.search(text)) and
                                 (_REFERENCE_TAIL.search(text) or re.search(r"arxiv[.:/ ]|https?://", text, re.I))
                                 and len(text) < 500)
            author_list = bool(re.match(r"^(?:and\s+)?[A-Z](?:[a-z]+|\.)[^.!?]{0,45},", text) and
                               re.search(r"\b(?:et al\.|[A-Z]\.\s+[A-Z][a-z]+)", text))
            if ((in_references and (entries > 0 or authors > 0 and (years > 0 or publication)
                                    or reference_fragment))
                    or (page.number > len(source.pages) / 2
                        and ((entry_start and (authors or publication or citation_start))
                             or tail_fragment or (author_list and years and _REFERENCE_TAIL.search(text))
                             or (citation_start and years > 0 and reference_fragment)
                             or (entries >= 2 and authors >= 2 and publication)))):
                cues.bibliography.add(location)
                continue
            if heading:
                x0, _, x1, _ = region.lines[0].box
                hx0, _, hx1, _ = heading[1]
                if min(x1, hx1) > max(x0, hx0):
                    cues.labels[location] = heading[0]
        if page.status == "unavailable":
            in_references = False
    return cues
