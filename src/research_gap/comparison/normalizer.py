"""Label normalization for Engine 3 (final plan §7.2, decision C, R1, R4).

Normalization is conservative: it only removes formatting. It never stems, never drops a digit,
unit, version or size token, and never uses fuzzy, phonetic or embedding similarity. Two labels
merge only when their canonical keys are equal or an alias-table entry maps one to the other.
A missed merge is a recall loss; a false merge would create false entities and conflicts.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, get_args

from ..acquisition.repository import stable_key
from ..understanding.claim_support import normalize_quote
from .contracts import ClaimRecord, LabelDimension, NormalizedLabel

if TYPE_CHECKING:
    from .aliases import AliasTable

NORMALIZER_REVISION = "normalizer-v1"
DIMENSIONS: tuple[str, ...] = get_args(LabelDimension)

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—−"), "-")
_SYMBOLS = frozenset("%+#<>≤≥≈~±")
_BETWEEN_DIGITS = frozenset("/×")
_NUMBER = re.compile(r"-?(?:\d+(?:\.\d+)*|\.\d+)(?:e[+-]?\d+)?")
_NUMBER_TOKEN = re.compile(rf"^{_NUMBER.pattern}$")


def _separate_scripts(text: str) -> str:
    # NFKC folds superscript and subscript digits into plain digits, which would turn "10³" into
    # "103". Separate them first so the digits are kept but never fuse with their neighbours.
    out = []
    for char in text:
        folded = unicodedata.normalize("NFKC", char)
        if folded != char and unicodedata.name(char, "").startswith(("SUPERSCRIPT", "SUBSCRIPT")):
            out.append(f" {folded} ")
        else:
            out.append(char)
    return "".join(out)


def _prepare(raw: str) -> str:
    return unicodedata.normalize("NFKC", _separate_scripts(raw)).casefold().translate(_DASHES)


def _is_digit(text: str, index: int) -> bool:
    return 0 <= index < len(text) and text[index].isdigit()


def tokens(raw: str) -> tuple[str, ...]:
    """Split a label into the R4 tokens: numbers, letter runs and the listed symbols."""
    text = _prepare(raw)
    found, index = [], 0
    while index < len(text):
        char = text[index]
        starts_number = char.isdigit() or (char == "." and _is_digit(text, index + 1))
        signed = (char == "-" and (_is_digit(text, index + 1)
                                   or (text[index + 1:index + 2] == "." and _is_digit(text, index + 2)))
                  and (index == 0 or not text[index - 1].isalnum()))
        if starts_number or signed:
            match = _NUMBER.match(text, index)
            found.append(match[0])
            index = match.end()
        elif char.isalpha():
            end = index
            while end < len(text) and text[end].isalpha():
                end += 1
            found.append(text[index:end])
            index = end
        else:
            if char in _SYMBOLS or (char in _BETWEEN_DIGITS and _is_digit(text, index - 1)
                                    and _is_digit(text, index + 1)):
                found.append(char)
            index += 1
    return tuple(found)


def canonical_key(raw: str) -> str:
    """The R4 canonical key. Surrounding quotes, brackets and trailing punctuation separate tokens,
    so they never reach the key."""
    return " ".join(tokens(raw))


def number_tokens(raw: str) -> Counter:
    """The multiset of number tokens, including sign and exponent, used by the numeric guard."""
    return Counter(token for token in tokens(raw) if _NUMBER_TOKEN.match(token))


def numeric_guard(alias: str, canonical: str) -> bool:
    return number_tokens(alias) == number_tokens(canonical)


@dataclass(frozen=True)
class Normalization:
    canonical: str
    rule: str
    alias_entry_id: str | None = None


def normalize(raw: str, dimension: str, table: AliasTable) -> Normalization:
    """Canonical key, then the alias table of the same dimension. Aliases never cross dimensions."""
    if dimension not in DIMENSIONS:
        raise ValueError(f"unknown label dimension: {dimension}")
    key = canonical_key(raw)
    entry = table.lookup(dimension, key)
    if entry is None:
        return Normalization(key, "deterministic")
    return Normalization(entry.canonical, "alias_table", entry.entry_id)


# Characters that continue a name or a number when they sit between two letters or digits:
# "ResNet-50", "BERT-base", "0.5:0.95", "1,000", "4/8", "mAP@0.5".
_JOINERS = frozenset("-‐‑‒–—−.,/×:@_+'’")
_UNIT_AFTER_NUMBER = frozenset("%‰°")


def bounded_occurrence(label: str, quote: str) -> bool:
    """True when `normalize_quote(label)` occurs in `normalize_quote(quote)` as a whole phrase.

    A plain substring test would anchor "mAP@0.5" inside "mAP@0.5:0.95", "Raspberry Pi 4" inside
    "Raspberry Pi 400", "20 °C" inside "-20 °C" and "BERT" inside "BERT-base". Each of those would
    give the claim an entity it does not report, so they are rejected.
    """
    needle, haystack = normalize_quote(label), normalize_quote(quote)
    if not needle:
        return False
    start = haystack.find(needle)
    while start != -1:
        end = start + len(needle)
        if _left_bounded(needle, haystack, start) and _right_bounded(needle, haystack, end):
            return True
        start = haystack.find(needle, start + 1)
    return False


def _left_bounded(needle: str, haystack: str, start: int) -> bool:
    if start == 0:
        return True
    before = haystack[start - 1]
    if before.isalnum():
        return False
    if before in _JOINERS:
        numeric = needle[0].isdigit() or needle[0] == "."
        # A sign or decimal point before a number, or a joiner inside a compound name.
        if numeric or (start >= 2 and haystack[start - 2].isalnum()):
            return False
    return True


def _right_bounded(needle: str, haystack: str, end: int) -> bool:
    if end == len(haystack):
        return True
    after = haystack[end]
    if after.isalnum():
        return False
    if after in _JOINERS and end + 1 < len(haystack) and haystack[end + 1].isalnum():
        return False
    if needle[-1].isdigit() and after in _UNIT_AFTER_NUMBER:
        return False
    return True


@dataclass(frozen=True)
class AnchoredLabels:
    labels: tuple[NormalizedLabel, ...]
    rejected: tuple[str, ...]


def anchored_labels(claim: ClaimRecord, table: AliasTable) -> AnchoredLabels:
    """Entity labels of one claim (§7.2, R1).

    A label comes only from a qualifier named method, dataset, metric or condition of a verified
    claim, never from its subject or free-text value. It must occur as a whole phrase in a span of
    the clause equal to the qualifier text, and that span must lie inside one of the claim's
    resolved citations. Anything else is rejected with a reason and gives no entity.
    """
    if claim.tier != "verified":
        return AnchoredLabels((), ())
    cited = {item.evidence_id: item.quote for item in claim.citations
             if item.resolved and item.kind in ("analysis_slice", "index_passage")}
    labels, rejected = [], []
    for qualifier in claim.qualifiers:
        if qualifier.name not in DIMENSIONS:
            continue
        reason = None
        normalized = normalize(qualifier.value, qualifier.name, table)
        if not normalized.canonical:
            reason = "empty_canonical"
        else:
            clauses = [item for item in claim.clause_support if item.claim == qualifier.value]
            if not clauses:
                reason = "no_qualifier_clause"
            else:
                anchor = next((span.passage_id for clause in clauses for span in clause.spans
                               if span.passage_id in cited and span.quote in cited[span.passage_id]
                               and bounded_occurrence(qualifier.value, span.quote)), None)
                if anchor is None:
                    reason = "not_in_cited_span"
        if reason:
            rejected.append(f"label_unanchored:{claim.claim_id}:{qualifier.name}:{reason}")
            continue
        labels.append(NormalizedLabel(
            label_id=stable_key("label", claim.claim_id, qualifier.name, qualifier.value),
            raw=qualifier.value, canonical=normalized.canonical, dimension=qualifier.name,
            rule=normalized.rule, alias_entry_id=normalized.alias_entry_id,
            anchor_claim_id=claim.claim_id, anchor_evidence_id=anchor))
    labels.sort(key=lambda item: (DIMENSIONS.index(item.dimension), item.canonical, item.label_id))
    return AnchoredLabels(tuple(labels), tuple(sorted(rejected)))


@dataclass(frozen=True)
class AliasProposal:
    dimension: str
    canonical: str
    alias: str
    rationale: str


class LabelNormalizer(Protocol):
    """A future model-backed alias proposer. Proposals pass the same guard as the alias table."""

    identity: str

    def propose(self, dimension: str, canonical_keys: tuple[str, ...]) -> tuple[AliasProposal, ...]: ...


class DisabledNormalizer:
    """The v1 normalizer: it proposes nothing and never calls a model."""

    identity = "disabled"
    calls = 0

    def propose(self, dimension: str, canonical_keys: tuple[str, ...]) -> tuple[AliasProposal, ...]:
        return ()


@dataclass(frozen=True)
class ProposalReview:
    accepted: tuple[AliasProposal, ...]
    rejected: tuple[tuple[AliasProposal, str], ...]


def review_proposals(normalizer: LabelNormalizer, dimension: str, canonical_keys: tuple[str, ...],
                     table: AliasTable) -> ProposalReview:
    """Ask the normalizer for alias proposals and keep only those that pass the alias guard.

    `DisabledNormalizer` is never asked. A proposal may only relate keys it was given, so a
    proposer cannot introduce a label that no verified claim anchors.
    """
    if dimension not in DIMENSIONS:
        raise ValueError(f"unknown label dimension: {dimension}")
    if isinstance(normalizer, DisabledNormalizer):
        return ProposalReview((), ())
    keys = frozenset(canonical_keys)
    accepted, rejected, claimed = [], [], {}
    for proposal in normalizer.propose(dimension, tuple(sorted(keys))):
        reason = _proposal_issue(proposal, dimension, keys, table, claimed)
        if reason:
            rejected.append((proposal, reason))
        else:
            claimed[proposal.alias] = proposal.canonical
            accepted.append(proposal)
    return ProposalReview(tuple(accepted), tuple(rejected))


def _proposal_issue(proposal, dimension, keys, table, claimed) -> str | None:
    if proposal.dimension != dimension:
        return "wrong_dimension"
    if not proposal.canonical or not proposal.alias or proposal.canonical == proposal.alias:
        return "empty_or_identical"
    if canonical_key(proposal.canonical) != proposal.canonical or canonical_key(proposal.alias) != proposal.alias:
        return "not_canonical_form"
    if proposal.canonical not in keys or proposal.alias not in keys:
        return "unknown_label"
    if not numeric_guard(proposal.alias, proposal.canonical):
        return "numeric_guard"
    if not proposal.rationale.strip():
        return "missing_rationale"
    # The same one-canonical-per-alias rule as the alias table, across the table and the
    # proposals accepted so far. No chains: an alias is never also a canonical.
    if table.lookup(dimension, proposal.alias) is not None or proposal.alias in claimed:
        return "alias_already_mapped"
    if proposal.alias in table.canonicals(dimension) or proposal.alias in claimed.values():
        return "alias_is_canonical"
    if table.lookup(dimension, proposal.canonical) is not None or proposal.canonical in claimed:
        return "canonical_is_alias"
    return None
