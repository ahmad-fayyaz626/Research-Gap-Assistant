"""Critic search and study-slot selection (EV-T05).

One round's validated queries are searched with write-ahead reservations in the discovery attempt
journal (`discovery_attempts`, operation `["critic", round, source, terms, cursor]`), coverage is
recorded per source and per revision, hits are split into existing and new studies by the RD-05
identity keys (EV-K), and at most `min(10, 45 - attempted)` new studies are chosen round-robin across
the revisions. The selection and the registry entry are written together before any admission, so a
replayed round neither searches nor ranks again.
"""

import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from time import sleep, time

from pydantic import Field

from ..acquisition.repository import AcquisitionRepository
from ..contracts import Contract, Text
from ..discovery.contracts import (SOURCES, Coverage, DiscoveryRequest, Limits, Provider, Query, RankedStudy,
                                   Record, SearchAttempt, Source)
from ..discovery.providers import SearchError
from ..discovery.ranking import Ranker, arxiv_key, author_key, doi_key, eligibility, study_groups
from ..discovery.repository import SCHEMA as DISCOVERY_SCHEMA
from ..discovery.workflow import ARXIV_BACKOFF, operation
from ..understanding.preliminary import job_studies
from . import registry
from .contracts import CriticQuery, VerificationLimits
from .store import DOCUMENT, VerificationLedger

BLOCKING = {"authentication_rejected", "missing_api_key"}
REQUIRES_KEY = {"core"}   # checked before dispatch, so a missing key uses no reservation
SelectionReason = str


class SearchRound(Contract):
    round_number: int = Field(ge=1, le=2)
    attempts: tuple[SearchAttempt, ...] = ()
    coverage: dict[Source, Coverage]
    provider_calls: int = Field(ge=0)
    counter_searched: tuple[Text, ...] = ()        # revision IDs whose counter query got a provider page
    searched: tuple[Text, ...] = ()                # revision IDs with any provider page
    hits: dict[str, tuple[str, ...]] = Field(default_factory=dict)   # study ID -> "revision_id:side"
    existing: dict[str, str] = Field(default_factory=dict)          # hit version ID -> existing study ID
    ambiguous: tuple[tuple[str, str], ...] = ()    # (new study ID, existing study ID): a title-only match
    excluded: dict[str, str] = Field(default_factory=dict)          # version ID -> reason
    selected: tuple[RankedStudy, ...] = ()
    selection_reason: dict[str, SelectionReason] = Field(default_factory=dict)   # "revision_id:side" -> reason
    attempted_before: int = Field(ge=0, le=45)
    slots: int = Field(ge=0, le=10)


def title_key(text: str | None) -> str:
    return " ".join(re.findall(r"\w+", (text or "").casefold()))


def attempted_studies(repo: AcquisitionRepository) -> int:
    with repo.jobs.connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='study_attempts'").fetchone():
            return 0
        return db.execute("SELECT count(*) FROM study_attempts WHERE session_id=? AND job_id=?",
                          repo.scope).fetchone()[0]


class CriticSearchJournal:
    """Write-ahead provider attempts of one critic round in `discovery_attempts` (F5: no running job needed)."""

    def __init__(self, repo: AcquisitionRepository, round_number: int, *, call_cap: int, seconds: float,
                 clock: Callable[[], float] = time):
        self.repo, self.jobs, self.job_id = repo, repo.jobs, repo.scope[1]
        self.round_number, self.call_cap, self.clock = round_number, call_cap, clock
        self.deadline = clock() + seconds
        self.prefix = operation("critic", round_number)[:-1] + ","
        with self.jobs.connect() as db:
            db.executescript(DISCOVERY_SCHEMA)
            if not db.execute("SELECT 1 FROM discovery_runs WHERE job_id=?", (self.job_id,)).fetchone():
                raise ValueError("the critic search needs the job's discovery run")

    def key(self, source: str, terms: str, cursor: str | None) -> str:
        return operation("critic", self.round_number, source, terms, cursor)

    def attempts(self, key: str):
        with self.jobs.connect() as db:
            return db.execute("SELECT * FROM discovery_attempts WHERE job_id=? AND operation=? ORDER BY number",
                              (self.job_id, key)).fetchall()

    def calls(self, db=None) -> int:
        if db is None:
            with self.jobs.connect() as connection:
                return self.calls(connection)
        return db.execute("""SELECT count(*) FROM discovery_attempts WHERE job_id=? AND kind='provider'
            AND substr(operation, 1, ?)=?""", (self.job_id, len(self.prefix), self.prefix)).fetchone()[0]

    def remaining(self) -> float:
        return max(0.0, self.deadline - self.clock())

    def available_at(self, source: str, spacing: float) -> float:
        # The same rule as the discovery journal: spacing from the last start for that source.
        with self.jobs.connect() as db:
            last = db.execute("SELECT max(started) FROM discovery_attempts WHERE source=?", (source,)).fetchone()[0]
        return (last + spacing) if last is not None else 0.0

    def reserve(self, key: str, number: int, source: str) -> bool:
        with self.jobs.write() as db:
            if self.remaining() <= 0 or self.calls(db) >= self.call_cap:
                return False
            db.execute("""INSERT INTO discovery_attempts (job_id, operation, number, kind, source, reserved_tokens,
                started) VALUES (?, ?, ?, 'provider', ?, 0, ?)""", (self.job_id, key, number, source, self.clock()))
        return True

    def settle(self, key: str, number: int, payload: str) -> None:
        with self.jobs.write() as db:
            changed = db.execute("""UPDATE discovery_attempts SET payload=? WHERE job_id=? AND operation=?
                AND number=? AND payload IS NULL""", (payload, self.job_id, key, number)).rowcount
        if changed != 1:
            raise ValueError("attempt already settled or unreserved")


def search_request(stored: DiscoveryRequest, terms: str) -> DiscoveryRequest:
    """What a provider receives: the stored date and language filters, one page of 25, and the query terms.
    The idea text is replaced by the terms, so neither the idea nor a gap claim can reach a provider."""
    session = stored.session.model_copy(update={"idea": terms})
    return stored.model_copy(update={"session": session, "limits": Limits(page_size=25, pages=1,
                                                                          retries=stored.limits.retries)})


class CriticSearch:
    def __init__(self, repo: AcquisitionRepository, ledger: VerificationLedger, request: DiscoveryRequest,
                 providers: Sequence[Provider], ranker: Ranker, limits: VerificationLimits = VerificationLimits(), *,
                 clock: Callable[[], float] = time, wait: Callable[[float], None] = sleep):
        if (request.session.id, request.job_id) != repo.scope:
            raise ValueError("the discovery request belongs to another session or job")
        self.repo, self.ledger, self.request = repo, ledger, request
        self.providers, self.ranker, self.limits = tuple(providers), ranker, limits
        self.clock, self.wait = clock, wait

    @staticmethod
    def selection_key(round_number: int) -> str:
        return f"round:{round_number}:selection"

    def stored(self, round_number: int) -> SearchRound | None:
        saved = self.ledger.get(DOCUMENT, self.selection_key(round_number))
        return SearchRound.model_validate(saved) if saved is not None else None

    def run(self, round_number: int, queries: tuple[CriticQuery, ...], revisions: dict, *,
            seconds: float) -> SearchRound:
        """`revisions` maps each active revision ID to its `CandidateRevision`, in plan order."""
        saved = self.stored(round_number)
        if saved is not None:
            return saved
        unknown = {query.revision_id for query in queries} - set(revisions)
        if unknown:
            raise ValueError(f"a query names an inactive revision: {sorted(unknown)}")
        if len(queries) > self.limits.max_queries_per_round:
            raise ValueError("too many critic queries for one round")
        journal = CriticSearchJournal(self.repo, round_number, call_cap=self.limits.max_provider_calls_per_round,
                                      seconds=seconds, clock=self.clock)
        attempts = self._search(journal, queries)
        result = self._select(round_number, queries, revisions, attempts, journal.calls())
        stored = self.ledger.put_many([
            (DOCUMENT, self.selection_key(round_number), result.model_dump(mode="json")),
            registry.entry(self.repo, round_number, result.selected)])[0]
        return SearchRound.model_validate(stored)

    # --- provider calls ------------------------------------------------------------------------------

    def _event(self, request, provider, query: Query, status, *, page=None, reason=None, retryable=False,
               retry_after=0.0, attempt=1, at=None) -> SearchAttempt:
        return SearchAttempt(source=provider.source, query=query, cursor=None, filters=provider.filters(request),
                             retrieved_at=datetime.fromtimestamp(self.clock() if at is None else at, UTC),
                             status=status, page=page, reason=reason, retryable=retryable,
                             retry_after=retry_after, attempt=attempt)

    def _search(self, journal: CriticSearchJournal, queries) -> list[SearchAttempt]:
        events: list[SearchAttempt] = []
        blocked: set[str] = set()
        terms = list(dict.fromkeys(query.terms for query in queries))   # one search per distinct terms
        facets = {query.terms: query.facet for query in reversed(queries)}
        for text in terms:
            query = Query(terms=text, facet=facets[text])
            request = search_request(self.request, text)
            for provider in self.providers:
                events.extend(self._one(journal, request, provider, query, blocked))
        return events

    def _one(self, journal, request, provider, query, blocked) -> list[SearchAttempt]:
        source = provider.source
        key = journal.key(source, query.terms, None)
        events, due_after = [], 0.0
        if source in REQUIRES_KEY and not getattr(provider, "key", True):
            blocked.add(source)
        for number in range(1, request.limits.retries + 2):
            old = next((row for row in journal.attempts(key) if row["number"] == number), None)
            if old is not None and old["payload"]:
                event = SearchAttempt.model_validate_json(old["payload"])
            elif old is not None:
                # Reserved before a crash and never settled: counted as a call, retried once within the cap.
                event = self._event(request, provider, query, "error", reason="interrupted_attempt",
                                    retryable=True, attempt=number, at=old["started"])
            elif source in blocked:
                events.append(self._event(request, provider, query, "unattempted", reason="credential_error",
                                          attempt=number))
                break
            else:
                due = max(due_after, journal.available_at(source, provider.min_interval))
                now = self.clock()
                if due - now >= journal.remaining():
                    events.append(self._event(request, provider, query, "unattempted",
                                              reason="provider_delay_exceeds_budget", attempt=number))
                    break
                if due > now:
                    self.wait(due - now)
                if not journal.reserve(key, number, source):
                    events.append(self._event(request, provider, query, "unattempted",
                                              reason="search_budget_exhausted", attempt=number))
                    break
                try:
                    page = provider.fetch(request, query, None, min(8.0, journal.remaining()))
                    if any(record.source != source for record in page.records):
                        raise SearchError("provider_identity_mismatch")
                    page = page.model_copy(update={"next_cursor": None})   # one page per provider per query
                    event = self._event(request, provider, query, "success", page=page, attempt=number)
                except SearchError as error:
                    event = self._event(request, provider, query, "error", reason=str(error),
                                        retryable=error.retryable, retry_after=error.delay, attempt=number)
                journal.settle(key, number, event.model_dump_json())
            events.append(event)
            if event.reason in BLOCKING:
                blocked.add(source)
            if not event.retryable:
                break
            pause = event.retry_after or (ARXIV_BACKOFF if source == "arxiv" and event.reason == "rate_limited"
                                          else 0.25 * 2 ** (number - 1))
            due_after = event.retrieved_at.timestamp() + pause
        return events

    # --- selection -----------------------------------------------------------------------------------

    def _select(self, round_number, queries, revisions, attempts, provider_calls) -> SearchRound:
        coverage = {}
        for source in SOURCES:
            events = [item for item in attempts if item.source == source]
            pages = [event.page for event in events if event.page is not None]
            latest = {event.query.terms: event for event in events}
            issues = tuple(dict.fromkeys(event.reason for event in latest.values() if event.reason is not None))
            status = ("partial" if pages and issues else "complete" if pages else
                      "failed" if any(event.status == "error" for event in events) else "unattempted")
            coverage[source] = Coverage(status=status, reasons=issues, pages=len(pages),
                                        hits=sum(len(page.records) + page.skipped for page in pages))
        paged_terms = {event.query.terms for event in attempts if event.page is not None}
        origins: dict[str, set[str]] = {}
        for query in queries:
            for event in attempts:
                if event.page is not None and event.query.terms == query.terms:
                    for record in event.page.records:
                        origins.setdefault(record.version_id, set()).add(f"{query.revision_id}:{query.side}")
        counter = tuple(dict.fromkeys(q.revision_id for q in queries if q.side == "counter" and q.terms in paged_terms))
        searched = tuple(dict.fromkeys(q.revision_id for q in queries if q.terms in paged_terms))

        records, excluded = [], {}
        for event in attempts:
            for record in (event.page.records if event.page else ()):
                if reason := eligibility(record, self.request):
                    excluded[record.version_id] = reason
                else:
                    records.append(record)
        groups, _ = study_groups(records)

        known = job_studies(self.repo)
        strong: dict[tuple, str] = {}
        titles: dict[str, set[str]] = {}
        for study in known:
            for version in study.versions:
                strong[("version", version.version_id)] = study.id
                if key := doi_key(version.doi):
                    strong[("doi", key)] = study.id
                if key := arxiv_key(version.arxiv_id):
                    strong[("arxiv", key)] = study.id
                if (title := title_key(version.title)) and (names := author_key(version)):
                    strong[("work", title, names)] = study.id
                if title:
                    titles.setdefault(title, set()).add(study.id)
        known_ids = {study.id for study in known}

        hits: dict[str, set[str]] = {}
        existing: dict[str, str] = {}
        ambiguous: set[tuple[str, str]] = set()
        fresh: list[tuple[str, tuple[Record, ...], set[str]]] = []
        for study_id, versions in groups:
            provenance = set().union(*(origins.get(version.version_id, set()) for version in versions))
            matches = set()
            for version in versions:
                keys = [("version", version.version_id), ("doi", doi_key(version.doi)),
                        ("arxiv", arxiv_key(version.arxiv_id)),
                        ("work", title_key(version.title), author_key(version))]
                matches |= {strong[key] for key in keys if key in strong}
            if study_id in known_ids:
                matches.add(study_id)
            if len(matches) > 1:
                for version in versions:
                    excluded[version.version_id] = "matches_several_existing_studies"
                continue
            if matches:
                match = matches.pop()
                for version in versions:
                    existing[version.version_id] = match
                hits.setdefault(match, set()).update(provenance)
                continue
            for version in versions:
                for other in titles.get(title_key(version.title), ()) if version.title else ():
                    ambiguous.add((study_id, other))
            hits.setdefault(study_id, set()).update(provenance)
            fresh.append((study_id, versions, provenance))

        attempted = attempted_studies(self.repo)
        cap_left = max(0, min(self.limits.max_total_studies, 45) - attempted)
        slots = min(self.limits.max_new_studies_per_round, cap_left)
        order = list(dict.fromkeys(query.revision_id for query in queries))
        queues: dict[str, list] = {revision_id: [] for revision_id in order}
        for revision_id in order:
            revision = revisions[revision_id]
            pool = [(study_id, versions, provenance) for study_id, versions, provenance in fresh
                    if any(item.startswith(revision_id + ":") for item in provenance)]
            inputs = [(study_id, version, provenance) for study_id, versions, provenance in pool
                      for version in versions]
            if not inputs:
                continue
            texts = ["\n".join(text for text in (version.title, version.abstract) if text) for _, version, _ in inputs]
            scores = self.ranker.score(f"{revision.claim} {revision.question}", texts)
            if len(scores) != len(inputs):
                raise ValueError("ranker returned invalid scores")
            best: dict[str, tuple] = {}
            for (study_id, version, provenance), score in zip(inputs, scores, strict=True):
                if score <= 0:
                    excluded.setdefault(version.version_id, "no_positive_relevance")
                    continue
                candidate = (-score, version.version_id, version, provenance)
                if study_id not in best or candidate[:2] < best[study_id][:2]:
                    best[study_id] = candidate
            countered = f"{revision_id}:counter"
            queues[revision_id] = sorted(
                ((study_id, *item) for study_id, item in best.items()),
                key=lambda row: (countered not in row[4], row[1], row[0]))

        chosen: list[tuple[str, str, float, Record]] = []
        taken: set[str] = set()
        while len(chosen) < slots and any(queues.values()):
            for revision_id in order:
                queue = queues[revision_id]
                while queue and queue[0][0] in taken:
                    queue.pop(0)
                if queue and len(chosen) < slots:
                    study_id, negative, _, version, _ = queue.pop(0)
                    chosen.append((revision_id, study_id, -negative, version))
                    taken.add(study_id)
        groups_by_id = {study_id: versions for study_id, versions, _ in fresh}
        top = max((study.rank for study in known), default=0)
        selected = tuple(
            RankedStudy(id=study_id, versions=groups_by_id[study_id], scored_version_id=version.version_id,
                        rank=top + position, score=score,
                        fields=tuple(field for field in ("title", "abstract") if getattr(version, field)))
            for position, (_, study_id, score, version) in enumerate(chosen, 1))

        reasons: dict[str, str] = {}
        left_over = {study_id for queue in queues.values() for study_id, *_ in queue if study_id not in taken}
        for query in queries:
            label = f"{query.revision_id}:{query.side}"
            found = {study_id for study_id, _, provenance in fresh if label in provenance}
            if query.terms not in paged_terms:
                reason = "no_provider_page"
            elif found & left_over:    # some of its new hits did not fit in the slots
                reason = "global_cap" if cap_left < self.limits.max_new_studies_per_round else "round_cap"
            elif found & taken:
                reason = "selected"
            else:
                reason = "no_new_hits"
            reasons[label] = reason
        return SearchRound(round_number=round_number, attempts=tuple(attempts), coverage=coverage,
                           provider_calls=provider_calls, counter_searched=counter, searched=searched,
                           hits={key: tuple(sorted(value)) for key, value in sorted(hits.items())},
                           existing=dict(sorted(existing.items())), ambiguous=tuple(sorted(ambiguous)),
                           excluded=dict(sorted(excluded.items())), selected=selected, selection_reason=reasons,
                           attempted_before=attempted, slots=slots)
