"""Deterministic offline stand-ins for Engine 5 tests: clock, providers, ranker, models, PDFs, index."""

import functools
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


@functools.lru_cache(maxsize=None)
def pdf_bytes(text: str) -> bytes:
    """One byte string per text and process: a new PDF carries its creation time, so without the cache two
    jobs of one test would get different document IDs for the same page."""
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
        if isinstance(reply, InferenceReply):
            return reply
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return InferenceReply(content=content, served_model=self.settings.model, input_tokens=10, output_tokens=10)


class ScriptedCritic:
    """Answers critic calls from a scenario script. Revisions are recognised by their claim (refined claims
    get a prime per refinement), and evidence references by study title, field, quote and optional tier,
    so the reply uses the aliases of the payload it was sent."""

    def __init__(self, script: dict, *, strict: bool = True):
        """The script round is inferred from the payload (the latest first appearance of any of its revisions
        in the script), not from a call count, because a resumed run replays earlier calls without a call.
        `strict=False` drops a reference the payload does not show, as a model can only cite what it sees."""
        from verification import fixtures
        data = fixtures.load()
        self.script, self.strict = script, strict
        self.titles = {item["label"]: item["title"] for item in data["starting"]["studies"]}
        self.titles.update({item["label"]: item["record"]["title"] for item in data["pool"]["studies"]})
        self.claims = {item["claim"]: item["gap"] for item in data["candidates"]}
        for round_entry in script["rounds"]:
            for stage in ("plan", "reassess"):
                for entry in round_entry[stage]:
                    if entry.get("refined"):
                        self.claims[entry["refined"]["claim"]] = entry["gap"] + "'"

    def _alias(self, ref: dict, studies: list) -> str | None:
        if "alias" in ref:
            return ref["alias"]
        # Titles may repeat (S3's X is a title-only twin of F): search every study with the title.
        evidence = [item for study in studies if study["title"] == self.titles[ref["study"]]
                    for item in study["evidence"]]
        matches = [item["id"] for item in evidence if item["field"] == ref["field"]
                   and ref["quote_contains"] in item["quote"] and item["tier"] == ref.get("tier", item["tier"])]
        if len(matches) != 1:
            if not self.strict and not matches:
                return None
            raise LookupError(f"scripted reference matches {len(matches)} payload entries: {ref}")
        return matches[0]

    def _round(self, stage: str, labels: set[str]) -> int:
        first = {}
        for number, round_entry in enumerate(self.script["rounds"]):
            for entry in round_entry[stage]:
                first.setdefault(entry["gap"], number)
        return max((first[label] for label in labels if label in first), default=0)

    def __call__(self, stage: str, sent: dict) -> dict:
        labels = {self.claims.get(revision["claim"]) for revision in sent["revisions"]}
        round_number = self._round(stage, labels)
        entries = {entry["gap"]: entry for entry in self.script["rounds"][round_number][stage]}
        items = []
        for revision in sent["revisions"]:
            entry = entries.get(self.claims.get(revision["claim"]))
            if entry is None:
                continue
            refined = entry.get("refined") or {}
            items.append({"revision": revision["number"], "outcome": entry["outcome"],
                          "supporting": [alias for ref in entry["supporting"]
                                         if (alias := self._alias(ref, sent["studies"])) is not None],
                          "conflicting": [alias for ref in entry["conflicting"]
                                          if (alias := self._alias(ref, sent["studies"])) is not None],
                          "reason": entry["reason"], "refined_claim": refined.get("claim"),
                          "refined_rationale": refined.get("rationale"), "refined_question": refined.get("question"),
                          "queries": [{"side": query["side"], "terms": query["terms"], "facet": query["facet"]}
                                      for query in entry["queries"]]})
        return {"items": items}


class RoutedModel:
    """One model identity for every Engine 5 call, as in the live CLI: critic calls go to `critic`,
    screening to a `ScreeningModel`, and on-demand reading and verification answer with the first
    `sentences` entry found in the ranked passages (fully supported)."""

    def __init__(self, settings, critic, observations, sentences=(), *, identity="critic-fixture", burst=1,
                 fail=None, adjudicator=None):
        self.route, self.identity, self.burst, self.settings = settings.model, identity, burst, settings
        self.input_size = WireSizeBound().input_size
        self.critic, self.sentences, self.fail = critic, tuple(sentences), fail
        self.adjudicator = adjudicator          # EV-T12; without one, an adjudication call is a test failure
        self.screening = ScreeningModel(settings, observations)
        self.log: list[tuple[str, dict]] = []
        self.lock = threading.Lock()

    def kinds(self) -> list[str]:
        return [kind for kind, _ in self.log]

    def complete(self, payload, timeout):
        sent = json.loads(payload["messages"][1]["content"])
        system = payload["messages"][0]["content"]
        kind = ("screen" if "papers" in sent else "read" if "ranked_passages" in sent
                else "verify" if "claim_clauses" in sent
                else "adjudicate" if "independent evidence adjudicator" in system
                else "plan" if "Never return retain" in system else "reassess")
        with self.lock:
            self.log.append((kind, sent))
        if self.fail is not None and (reply := self.fail(kind, sent)) is not None:
            return reply
        if kind == "screen":
            return self.screening.complete(payload, timeout)
        if kind == "adjudicate":
            if self.adjudicator is None:
                raise AssertionError("unexpected adjudication call")
            answer = self.adjudicator(sent, system=system)
        elif kind in {"plan", "reassess"}:
            answer = self.critic(kind, sent)
        elif kind == "read":
            hit, sentence = next(((item, text) for item in sent["ranked_passages"] for text in self.sentences
                                  if text in item["text"]), (sent["ranked_passages"][0], None))
            answer = {"claim": sentence or hit["text"], "evidence_ids": [hit["id"]], "follow_up": None}
        else:
            spans = []
            for passage in sent["evidence"]:
                quote = next((text for text in self.sentences if text in passage["text"]), passage["text"])
                spans.append({"passage_id": passage["id"], "quote": quote, "qualifier": None})
            answer = {"verdict": "fully_supported", "reason": "Quoted.", "scope_qualifiers": [], "uncovered_parts": [],
                      "narrower_claim": None, "narrowing_quote": None,
                      "clauses": [{"claim": clause, "spans": spans} for clause in sent["claim_clauses"]]}
        return InferenceReply(content=json.dumps(answer), served_model=self.settings.model, input_tokens=10,
                              output_tokens=10)


def script_stances(script: dict) -> dict[str, str]:
    """Gap label (refined labels primed) -> the evidence stance an upholding adjudicator reports for the
    scripted reject (`contradicted`) or retain (`confirmed`)."""
    stances = {}
    for round_entry in script["rounds"]:
        for stage in ("plan", "reassess"):
            for entry in round_entry[stage]:
                if entry["outcome"] in {"reject", "retain"}:
                    stances[entry["gap"]] = "contradicted" if entry["outcome"] == "reject" else "confirmed"
    return stances


class ScriptedAdjudicator:
    """EV-T12: answers adjudication calls. It is blind, as the real one: it sees only the gap, the quotes and
    the reviewer note. Revisions are recognised by claim (as `ScriptedCritic`). `stances` gives each label's
    evidence stance (default: what an upholding adjudicator says); `overrides[label]` replaces any reply
    field, and `quote_rule(label, quote)` gives a quote's (relevance, scope) (default: direct, same).
    EV-T13: a v3 call (its instruction asks for `stated_absence`) also gets `gap_form` (`forms[label]`, default
    `stated_limitation`) and `stated_absence` (default false)."""

    def __init__(self, claims: dict[str, str], stances: dict[str, str], *, overrides=None, quote_rule=None,
                 skip=(), forms=None):
        self.claims, self.stances = claims, stances
        self.overrides, self.quote_rule, self.skip = overrides or {}, quote_rule, set(skip)
        self.forms = forms or {}
        self.payloads: list[dict] = []
        self.systems: list[str] = []

    def __call__(self, sent: dict, system: str = "") -> dict:
        self.payloads.append(sent)
        self.systems.append(system)
        v3 = "stated_absence" in system
        items = []
        for item in sent["items"]:
            label = self.claims.get(item["gap"]["claim"], item["gap"]["claim"])
            if label in self.skip:
                continue
            stance = self.stances.get(label, "not_established")
            reply = {"number": item["number"],
                     "quotes": [{"id": quote["id"], **dict(zip(("relevance", "scope"),
                                 self.quote_rule(label, quote) if self.quote_rule else ("direct", "same")))}
                                for quote in item["quotes"]],
                     "gap_status": stance, "strength": "entails", "extraction_error": False,
                     "note_stance": stance, "reason": f"Scripted adjudication of {label}."}
            if v3:
                reply = {"number": reply["number"], "quotes": reply["quotes"],
                         "gap_form": self.forms.get(label, "stated_limitation"), "stated_absence": False,
                         **{key: value for key, value in reply.items() if key not in {"number", "quotes"}}}
            reply.update(self.overrides.get(label, {}))
            items.append(reply)
        return {"items": items}

