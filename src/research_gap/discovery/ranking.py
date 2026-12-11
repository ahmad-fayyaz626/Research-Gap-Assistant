"""Group study versions, enforce eligibility, and rank the resulting studies."""

# Ranking Documentation: 
# the purpose of this file?

# [ranking.py] turns raw search results into one ranked shortlist for your teammate to process.

from datetime import date
from itertools import combinations
import re
from typing import Protocol
from urllib.parse import unquote
from uuid import NAMESPACE_URL, uuid5

from ..embeddings import LocalSentenceEncoder
from .contracts import DiscoveryRequest, RankedStudy, Record


class Ranker(Protocol):
    identity: str

    def score(self, idea: str, texts: list[str]) -> list[float]: ...


class LocalEmbeddings(LocalSentenceEncoder):
    def score(self, idea: str, texts: list[str]) -> list[float]:
        vectors = self.encode([idea, *texts])
        return (vectors[1:] @ vectors[0]).tolist()


def doi_key(raw: str | None) -> str | None:
    value = unquote(raw or "").strip().casefold()
    value = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", value)
    return value if re.fullmatch(r"10\.\d{4,9}/\S+", value) else None


def arxiv_key(raw: str | None) -> str | None:
    value = re.sub(r"^(?:https?://arxiv\.org/abs/|arxiv:\s*)", "", (raw or "").strip().casefold())
    value = re.sub(r"v\d+$", "", value)
    return value if re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z.-]+/\d{7})", value) else None


def eligibility(record: Record, request: DiscoveryRequest) -> str | None:
    if not (record.title or record.abstract):
        return "missing_rankable_text"
    if request.language and (record.language or "").casefold() != request.language.casefold():
        return "language_mismatch" if record.language else "language_unverified"
    start, end = request.session.date_from, request.session.date_to
    if not (start or end):
        return None
    try:
        published = record.published or ""
        if re.fullmatch(r"\d{4}", published):
            first, last = date(int(published), 1, 1), date(int(published), 12, 31)
        else:
            first = last = date.fromisoformat(published)
    except ValueError:
        return "date_unverified"
    if (start and last < start) or (end and first > end):
        return "outside_date_range"
    if (start and first < start) or (end and last > end):
        return "date_precision_insufficient"
    return None


def surname(author: str) -> str:
    """`Mao, Yuyi` and `Yuyi Mao` both give `mao`."""
    name = author.split(",")[0] if "," in author else (author.split() or [""])[-1]
    return " ".join(re.findall(r"\w+", name.casefold()))


def author_key(record: Record) -> frozenset[str]:
    return frozenset(filter(None, map(surname, record.authors)))


def normalized(record: Record) -> Record:
    return record.model_copy(update={"doi": doi_key(record.doi)})


def study_groups(records: list[Record]) -> tuple[list[tuple[str, tuple[Record, ...]]], list[tuple[str, str]]]:
    unique: dict[str, Record] = {}
    ambiguous = set()
    for raw in records:
        record = normalized(raw)
        previous = unique.get(record.version_id)
        if previous and previous.doi and record.doi and previous.doi != record.doi:
            ambiguous.add((record.version_id, record.version_id))
        if previous is None:
            unique[record.version_id] = record
        else:
            updates = {
                field: getattr(record, field) for field in type(record).model_fields
                if not getattr(previous, field) and getattr(record, field)
                and getattr(previous, field) is not False
            }
            updates["locations"] = tuple(dict.fromkeys((*previous.locations, *record.locations)))
            unique[record.version_id] = previous.model_copy(update=updates)

    groups = {identity: {identity} for identity in unique}
    representatives = {identity: identity for identity in unique}
    by_alias: dict[str, list[str]] = {}
    by_title: dict[str, list[str]] = {}
    for identity, record in sorted(unique.items()):
        if record.doi:
            by_alias.setdefault(f"doi:{record.doi}", []).append(identity)
        if key := arxiv_key(record.arxiv_id):
            by_alias.setdefault(f"arxiv:{key}", []).append(identity)
        if record.title:
            by_title.setdefault(" ".join(re.findall(r"\w+", record.title.casefold())), []).append(identity)

    def join(left: str, right: str) -> bool:
        """Merge the groups of two versions unless their identifiers conflict."""
        a, b = sorted((representatives[left], representatives[right]))
        if a == b:
            return True
        combined = groups[a] | groups[b]
        dois = {doi for key in combined if (doi := unique[key].doi)
                and not doi.startswith("10.48550/arxiv.")}
        arxiv_ids = {key for item in combined if (key := arxiv_key(unique[item].arxiv_id))}
        if len(dois) > 1 or len(arxiv_ids) > 1:
            return False
        groups[a] = combined
        del groups[b]
        for identity in combined:
            representatives[identity] = a
        return True

    for members in (members for _, members in sorted(by_alias.items())):
        for left, right in combinations(members, 2):
            if not join(left, right):
                ambiguous.add((left, right))

    # RD-05 (amended 2026-12-11): an exact normalized title with exactly the same set of author
    # surnames is one work (for example a CORE copy without DOI of an arXiv paper), unless the
    # identifiers conflict. A title match with other or missing authors is only flagged.
    for title, members in sorted(by_title.items()):
        for left, right in combinations(members, 2):
            if representatives[left] == representatives[right]:
                continue
            names = author_key(unique[left])
            if not (names and names == author_key(unique[right]) and join(left, right)):
                ambiguous.add((left, right))

    result = []
    for members in groups.values():
        versions = tuple(unique[key] for key in sorted(members))
        family = next((key for item in versions if (key := arxiv_key(item.arxiv_id))), None)
        doi = next((item.doi for item in versions if item.doi), None)
        identity = f"arxiv:{family}" if family else f"doi:{doi}" if doi else versions[0].version_id
        # Conflicting groups with a shared alias must remain separately addressable.
        if family and sum(representatives[key] == representatives[versions[0].version_id]
                          for key in by_alias[f"arxiv:{family}"]) != len(by_alias[f"arxiv:{family}"]):
            identity += f":{versions[0].version_id}"
        elif not family and doi and len({representatives[key] for key in by_alias[f"doi:{doi}"]}) > 1:
            identity += f":{versions[0].version_id}"
        result.append((uuid5(NAMESPACE_URL, identity).hex, versions))
    return result, sorted(ambiguous)


def rank(request: DiscoveryRequest, groups, ranker: Ranker):
    from math import isfinite

    excluded = {}
    inputs = []
    for study_id, versions in groups:
        for version in versions:
            if reason := eligibility(version, request):
                excluded[version.version_id] = reason
            else:
                fields = tuple(field for field in ("title", "abstract") if getattr(version, field))
                inputs.append((study_id, versions, version, fields))
    if not inputs:
        return (), excluded
    texts = ["\n".join(getattr(version, field) for field in fields)
             for _, _, version, fields in inputs]
    scores = ranker.score(request.session.idea, texts)
    if len(scores) != len(inputs) or any(not isfinite(score) for score in scores):
        raise ValueError("ranker returned invalid scores")
    best = {}
    for (study_id, versions, version, fields), score in zip(inputs, scores, strict=True):
        if score <= 0:
            excluded[version.version_id] = "no_positive_relevance"
            continue
        candidate = (-score, version.version_id, versions, fields)
        if study_id not in best or candidate[:2] < best[study_id][:2]:
            best[study_id] = candidate
    selected = sorted(best, key=lambda key: (best[key][0], key))[:request.target]
    return tuple(
        RankedStudy(id=key, rank=position, score=-best[key][0], scored_version_id=best[key][1],
                    versions=best[key][2], fields=best[key][3])
        for position, key in enumerate(selected, 1)
    ), excluded
