"""Check surface evidence before asking a model to judge entailment."""

import re
import unicodedata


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
