"""Deterministic offline stand-ins for Engine 5 tests: clock, providers, ranker, models, PDFs, index."""

import json
import threading

import httpx

from research_gap.discovery.contracts import Page
from research_gap.discovery.providers import SearchError
from research_gap.understanding.field_profiles import WireSizeBound
from research_gap.understanding.strategy_contracts import InferenceReply

from test_rag import FixtureEncoder


class Clock:
    """A fake clock. `wait` advances it and records each wait."""

    def __init__(self, now: float = 1_000_000.0):
        self.now = now
        self.waits: list[float] = []

    def __call__(self) -> float:
        return self.now

    def wait(self, seconds: float) -> None:
        self.waits.append(round(seconds, 6))
        self.now += seconds


class Crash(BaseException):
    """Simulates a worker killed between the reservation and the settlement of a call."""


class FrozenProvider:
    """Answers from frozen pages keyed by query terms. `script` holds per-call overrides in call order:
    an exception to raise, or None to answer from the pages."""

    MIN_INTERVAL = {"openalex": 0.0, "core": 6.0, "arxiv": 3.0}

    def __init__(self, source, pages=None, *, script=(), clock=None, before=None, key="test-key", tick=0.0):
        self.source = source
        self.min_interval = self.MIN_INTERVAL[source]
        self.pages = pages or {}
        self.script = list(script)
        self.clock, self.before, self.key, self.tick = clock, before, key, tick
        self.calls: list[tuple] = []

    def filters(self, request):
        start = request.session.date_from.isoformat() if request.session.date_from else ""
        return {k: v for k, v in (("from", start), ("language", request.language)) if v}

    def fetch(self, request, query, cursor, timeout):
        self.calls.append((query.terms, query.facet, cursor, request.session.idea, self.filters(request),
                           request.limits.page_size))
        if self.before:
            self.before(self, query)
        if self.clock and self.tick:
            self.clock.now += self.tick
        if self.script:
            step = self.script.pop(0)
            if step is not None:
                raise step
        return Page(records=tuple(self.pages.get(query.terms, ())))


def failing(source, reason="connection_error", retryable=True, **options):
    return FrozenProvider(source, script=[SearchError(reason, retryable)] * 10, **options)


class FakeRanker:
    identity = "fake-ranker"

    def __init__(self, scores=None):
        self.scores = scores or {}
        self.calls: list[tuple[str, list[str]]] = []

    def score(self, idea, texts):
        self.calls.append((idea, list(texts)))
        return [self.scores.get(text.split("\n")[0], 1.0) for text in texts]


# --- models, PDFs and indexes for ingestion tests --------------------------------------------------


class PinnedEncoder(FixtureEncoder):
    """The offline encoder under the seeded job's embedding identity, so new documents are indexed under
    the job's own `index_config_key` (`comparison.seed.index_key()`)."""
    identity = "engine3-seed:pinned-key"


class ScreeningModel:
    """Answers sentence-reference screening from scripted observations {quote: (field, value)}.
    `crash_on` raises `Crash` on that call number (1-based) to simulate a killed worker."""

    def __init__(self, settings, observations, *, burst=1, crash_on=None):
        self.route, self.identity, self.burst = settings.model, "critic-screen-fixture", burst
        self.settings, self.observations, self.crash_on = settings, observations, crash_on
        self.input_size = WireSizeBound().input_size
        self.calls, self.active, self.peak = [], 0, 0
        self.lock = threading.Lock()

    def complete(self, payload, timeout):
        with self.lock:
            self.calls.append(payload)
            number = len(self.calls)
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            if number == self.crash_on:
                raise Crash("worker killed during screening")
            sent = json.loads(payload["messages"][1]["content"])
            papers = []
            for paper in sent["papers"]:
                observations = []
                for sentence_id, text in paper["sentences"].items():
                    if text in self.observations:
                        field, value = self.observations[text]
                        observations.append({"field": field, "value": value, "sentences": [sentence_id]})
                papers.append({"study_id": paper["study_id"], "observations": observations, "principal_result": None})
            if self.burst > 1:
                threading.Event().wait(0.05)     # let concurrent batches overlap
            return InferenceReply(content=json.dumps({"papers": papers}), served_model=self.settings.model,
                                  input_tokens=1, output_tokens=1)
        finally:
            with self.lock:
                self.active -= 1


def pdf_bytes(text: str) -> bytes:
    import pymupdf
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((36, 62), text, fontsize=9)
        return pdf.tobytes()


class PdfServer:
    """A mock transport serving one-page PDFs by URL; other URLs are 404. Records every request."""

    def __init__(self, pages: dict[str, str]):
        self.pages, self.requests = pages, []

    def __call__(self, request):
        # The fetcher connects to the pinned IP address and sends the original host in the Host header.
        url = str(request.url.copy_with(host=request.headers.get("host", request.url.host)))
        self.requests.append(url)
        if url in self.pages:
            return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=pdf_bytes(self.pages[url]))
        return httpx.Response(404)

    def transport(self):
        return httpx.MockTransport(self)


class CriticModel:
    """Answers critic calls in order from `replies`: a dict (sent as JSON), a raw string (for invalid
    output) or a callable taking the sent payload. Records every payload."""

    def __init__(self, settings, replies=(), identity="critic-fixture"):
        self.route, self.identity, self.settings = settings.model, identity, settings
        self.input_size = WireSizeBound().input_size
        self.replies, self.payloads = list(replies), []

    def sent(self, number=-1) -> dict:
        return json.loads(self.payloads[number]["messages"][1]["content"])

    def complete(self, payload, timeout):
        self.payloads.append(payload)
        if not self.replies:
            raise AssertionError("unexpected critic call")
        reply = self.replies.pop(0)
        if callable(reply):
            reply = reply(json.loads(payload["messages"][1]["content"]))
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return InferenceReply(content=content, served_model=self.settings.model, input_tokens=10, output_tokens=10)
