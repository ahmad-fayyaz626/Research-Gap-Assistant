"""Build search inputs from the paper metadata available to the worker."""

import re
from collections import Counter
from typing import Literal
from unicodedata import normalize

from ..acquisition.contracts import AcquisitionOutcome

FieldName = Literal["problem", "methods", "datasets", "metrics", "findings", "limitations"]

FIELD_TERMS = {
    "problem": "research question motivation objective challenge gap problem task",
    "methods": "method algorithm model design architecture procedure protocol framework",
    "datasets": "dataset corpus benchmark population sample participants data source",
    "metrics": "metric accuracy error score precision recall latency throughput measurement",
    "findings": "result findings achieved improved comparison performance conclusion",
    "limitations": "limitation caveat assumption restricted tradeoff future work threat validity",
}

QUESTIONS = {
    "problem": "What task, gap, or scientific question motivated this study?",
    "methods": "What method, experimental design, mathematical approach, or model did this study use?",
    "datasets": "What data sources, populations, observations, samples, or benchmarks did this study use?",
    "metrics": "How did the study measure outcomes, performance, accuracy, or efficiency?",
    "findings": "What outcomes, comparisons, improvements, or conclusions did the authors report?",
    "limitations": "What assumptions, constraints, caveats, or open questions did the authors report?",
}

STOP = frozenset(
    "a an and are as at be by can did do does for from how in into is it may of on or our "
    "paper research study that the their then these this through to use used using was we were "
    "what when where which who will with work you".split()
)


def terms(text: str) -> tuple[str, ...]:
    words = re.findall(r"[^\W_]+", normalize("NFKC", text).casefold())
    return tuple(word for word in words if 1 < len(word) <= 40 and word not in STOP)


def field_queries(source: AcquisitionOutcome, field: FieldName, title: str = "",
                  abstract: str | None = None) -> tuple[str, ...]:
    title = " ".join(title[:600].split())[:180]
    title_terms = set(terms(title))
    abstract = abstract or source.document.abstract or ""
    cues = set(FIELD_TERMS[field].split())
    excerpt = abstract[:3500]
    frequency = Counter(terms(excerpt))
    for sentence in re.split(r"(?<=[.!?])\s+", excerpt):
        words = set(terms(sentence))
        if words & cues:
            # Favor terms from the paper's own sentences about this field.
            frequency.update(sorted(words - cues))
    topic = " ".join(word for word, _ in frequency.most_common(24)
                     if word not in title_terms and word not in cues)
    topic = " ".join(topic.split()[:6])
    question = QUESTIONS[field]
    # Keep a field-only query so that title vocabulary cannot dominate all candidates.
    variants = (question, f"{question} {title}", f"{FIELD_TERMS[field]} {topic}")
    return tuple(dict.fromkeys(query.strip() for query in variants))
