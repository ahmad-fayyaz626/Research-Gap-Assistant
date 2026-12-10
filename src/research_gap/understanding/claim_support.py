"""Check surface evidence before asking a model to judge entailment."""

import re
import unicodedata

from pydantic import Field

from ..contracts import Contract, Text


_NUMBER = re.compile(
    r"(?<!\w)[+−-]?\d+(?:[.,]\d+)*(?:\s*(?:percentage points?|points?\b|percent\b|%|×|x\b))?"
    r"(?=\W|$)", re.IGNORECASE)
_SCOPE = re.compile(
    r"\b(?:only|all|both|never|every|exactly|at least|at most|on the test set)\b", re.IGNORECASE)
_COMPARATOR = re.compile(
    r"\b(?:compared (?:with|to)|relative to|versus|vs\.?|against|than|over)\s+"
    r"((?:the\s+)?[\w-]+(?:[ \t]+[\w-]+){0,6})", re.IGNORECASE)
_BOUNDARY = re.compile(r"\b(?:at|by|for|on|under|while|with|and|but|using|achieves?|which|only|across)\b")
_METRIC = re.compile(
    r"\b(?:inference cost|training cost|computational cost|inference time|training time|"
    r"inference speed|training speed|time to decision|percentage points?|"
    r"speed ?ups?|accuracy|flops?|macs?|latenc(?:y|ies)|throughput|"
    r"costs?|compute|runtime|memory|energy|power|overhead|parameters?|"
    r"hits(?:@| )\d+|mrr|f1(?: score)?|precision|recall|error rates?|"
    r"coverage|efficiency|predictive uncertainty|auc|perplexity)\b")


def normalize_quote(text: str) -> str:
    # PDF line-break hyphenation is a presentation detail. Keep the original quote in the citation.
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _number_key(number: str) -> str:
    return re.sub(r"\s+", "", number).replace("−", "-").replace("×", "x").replace(
        "percentage", "").replace("points", "pp").replace("point", "pp").replace("percent", "%")


def uncovered_terms(claim: str, quotes: tuple[str, ...]) -> tuple[str, ...]:
    """Return uncited numbers, units, explicit comparator names and scope phrases."""
    claim = normalize_quote(re.sub(r"\[[a-f0-9]{64}\]", "", claim))
    spans = tuple(normalize_quote(quote) for quote in quotes)
    evidence_numbers = {_number_key(m[0]) for span in spans for m in _NUMBER.finditer(span)}
    missing = [f"number or unit: {m[0]}" for m in _NUMBER.finditer(claim)
               if _number_key(m[0]) not in evidence_numbers]
    for match in _SCOPE.finditer(claim):
        if not any(re.search(rf"(?<!\w){re.escape(match[0])}(?!\w)", span) for span in spans):
            missing.append(f"scope: {match[0]}")
    span_words = tuple(set(re.findall(r"\w+", span)) for span in spans)
    for match in _COMPARATOR.finditer(claim):
        name = _BOUNDARY.split(match[1], maxsplit=1)[0].strip().removeprefix("the ")
        words = set(re.findall(r"\w+", name))
        # "More than 2x" is a magnitude, not the name of a comparator.
        if words and not name[0].isdecimal() and not any(words <= span for span in span_words):
            missing.append(f"comparator: {name}")
    return tuple(dict.fromkeys(missing))


def missing_metrics(claim: str, quotes: tuple[str, ...]) -> tuple[str, ...]:
    """Check measurement names without equating speed, work, and cost."""
    def terms(text):
        normalized = re.sub(r"[-–—]", " ", normalize_quote(text))
        normalized = " ".join(normalized.split())
        return {match[0].replace("speed up", "speedup").removesuffix("s")
                for match in _METRIC.finditer(normalized)}

    cited = set().union(*(terms(quote) for quote in quotes))
    return tuple(sorted(terms(claim) - cited))


class ClauseSpan(Contract):
    passage_id: Text
    quote: Text
    qualifier: Text | None


class ClauseSupport(Contract):
    claim: Text
    spans: tuple[ClauseSpan, ...] = Field(max_length=5)


def claim_clauses(claim: str) -> tuple[str, ...]:
    claim = re.sub(r"\s*\[[a-f0-9]{64}\]", "", claim)
    return tuple(part.strip() for part in re.split(r"(?<=[.!?])\s+(?=[A-Z])|\s*;\s*", claim) if part.strip())


def _dependent_qualifier(claim: str) -> tuple[str, str]:
    head, _, tail = normalize_quote(claim).partition(" while ")
    return head, tail.strip(" .!?").replace(" the ", " ") if re.match(r"\w+ing\b", tail) else ""


def complete_clause_qualifiers(assessments: tuple[ClauseSupport, ...]) -> tuple[ClauseSupport, ...]:
    """Recover a contiguous while qualifier when the model quoted it but left the slot blank."""
    completed = []
    for item in assessments:
        _, qualifier = _dependent_qualifier(item.claim)
        spans = []
        for span in item.spans:
            if qualifier and span.qualifier is None:
                for sentence in re.split(r"(?<=[.!?])\s+", span.quote):
                    match = re.search(r"\bwhile\s+.+", sentence, re.I | re.S)
                    if match and qualifier in normalize_quote(match[0]).replace(" the ", " "):
                        span = span.model_copy(update={"qualifier": match[0].rstrip(" .!?")})
                        break
            spans.append(span)
        completed.append(item.model_copy(update={"spans": tuple(spans)}))
    return tuple(completed)


def clause_issues(clauses, citations, assessments) -> tuple[str, ...]:
    """Check exact clause inventory, source substrings and attached while qualifiers."""
    quotes = {p.id: p.quote for p in citations}
    if tuple(item.claim for item in assessments) != clauses:
        return ("clause inventory did not match the original wording and order",)
    issues = []
    for item in assessments:
        if not item.spans or any(
            span.quote not in quotes.get(span.passage_id, "")
            or (span.qualifier is not None and span.qualifier not in span.quote)
            for span in item.spans
        ):
            issues.append(f"no valid exact span for: {item.claim}")
            continue
        head, qualifier = _dependent_qualifier(item.claim)
        if qualifier:
            # Both sides of a dependent qualifier must be in the same cited sentence.
            # This prevents supplying a preceding experiment's qualifier as separate proof.
            if not any(
                span.qualifier
                and qualifier in normalize_quote(span.qualifier).replace(" the ", " ")
                and any(
                    qualifier in sentence.replace(" the ", " ") and not missing_metrics(head, (sentence,))
                    for sentence in re.split(r"(?<=[.!?])\s+", normalize_quote(span.quote))
                )
                for span in item.spans
            ):
                issues.append(f"while qualifier is not tied to its result: {item.claim}")
    return tuple(issues)
