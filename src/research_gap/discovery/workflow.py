"""LangGraph routes plans, bounded searches, ranking, and publication."""

from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import json
from time import sleep
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .contracts import Coverage, DiscoveryResult, Plan, Provider, Query, SearchAttempt, SOURCES
from .planner import (
    Model, ModelReply, ModelRouteMismatch, ModelUnavailable, RESERVED_TOKENS,
    fallback, terms_key, validate_proposal,
)
from .providers import SearchError
from .ranking import Ranker, arxiv_key, rank, study_groups
from .repository import Journal

# Pause before retrying an arXiv lookup refused with HTTP 429 and no Retry-After header. arXiv asks
# for at least 3 s between API requests; under load it refuses requests spaced only that far apart.
ARXIV_BACKOFF = 10.0


def operation(*parts) -> str:
    return json.dumps(parts, separators=(",", ":"))


class State(TypedDict, total=False):
    plans: tuple[Plan, ...]
    searches: tuple[SearchAttempt, ...]
    selected: tuple
    excluded: dict
    ambiguous: list
    pooled: int
    resolved: int
    ranking_failed: bool
    model_routing_failed: bool
    result: DiscoveryResult


@dataclass(frozen=True)
class SearchWork:
    provider: Provider
    query: Query
    cursor: str | None = None
    page_number: int = 1
    seen: tuple[str, ...] = ()
    attempt: int = 1
    available: float = 0


class Discovery:
    def __init__(self, journal: Journal, providers: tuple[Provider, ...],
                 ranker: Ranker, model: Model | None = None, wait=sleep):
        self.journal, self.providers, self.ranker, self.model = journal, providers, ranker, model
        self.request = journal.request
        self.wait = wait
        if {provider.source for provider in providers} != set(SOURCES) or len(providers) != len(SOURCES):
            raise ValueError("discovery requires exactly one adapter per source")

    def run(self) -> DiscoveryResult:
        graph = StateGraph(State)
        graph.add_node("plan", self.plan)
        graph.add_node("search", self.search)
        graph.add_node("rank", self.rank_pool)
        graph.add_node("preprints", self.preprints)
        graph.add_node("publish", self.finish)
        graph.add_edge(START, "plan")
        graph.add_conditional_edges(
            "plan", lambda state: "search" if state["plans"][-1].queries else "publish",
            {"search": "search", "publish": "publish"},
        )
        graph.add_edge("search", "rank")
        graph.add_conditional_edges(
            "rank", self.after_rank, {"plan": "plan", "publish": "preprints"},
        )
        graph.add_edge("preprints", "publish")
        graph.add_edge("publish", END)
        return graph.compile().invoke({"plans": (), "searches": ()})["result"]

    def plan(self, state: State) -> State:
        self.journal.stage("planning")
        plans = state["plans"]
        used = {terms_key(query.terms) for plan in plans for query in plan.queries}
        parent = len(plans) - 1 if plans else None
        reason = "sparse_or_low_relevance" if plans else "initial_plan"
        routing_failed = False
        session = self.request.session
        context = {
            "idea": session.idea[:2400],
            "clarification_answer": self.journal.answer,
            "date_from": session.date_from.isoformat() if session.date_from else None,
            "date_to": session.date_to.isoformat() if session.date_to else None,
            "language": self.request.language,
            "used_search_terms": sorted(used),
            "selected_studies": len(state.get("selected", ())),
            "reason": reason,
        }
        if plans:
            searches = state["searches"]
            context["search_summary"] = {
                "unique_studies": state.get("resolved", 0),
                "successful_pages": sum(event.page is not None for event in searches),
                "providers_with_errors": sorted({event.source for event in searches if event.status == "error"}),
            }
        if self.model is not None:
            answer_key = sha256((self.journal.answer or "").encode()).hexdigest()
            key = operation("plan", len(plans), answer_key)
            rows = self.journal.attempts(key)
            for attempt in range(1, self.request.limits.retries + 2):
                old = next((row for row in rows if row["number"] == attempt), None)
                reply = None
                if old is not None:
                    if old["payload"] == '"route_mismatch"':
                        routing_failed = True
                        break
                    if old["payload"] and old["payload"] != "null":
                        reply = ModelReply.model_validate_json(old["payload"])
                elif self.journal.remaining() > 3 and self.journal.reserve(
                    key, attempt, "model", tokens=RESERVED_TOKENS
                ):
                    try:
                        reply = self.model.propose(
                            context, min(12, self.journal.remaining() - 2), attempt=attempt
                        )
                    except ModelRouteMismatch:
                        self.journal.settle(key, attempt, '"route_mismatch"')
                        routing_failed = True
                        break
                    except ModelUnavailable:
                        self.journal.settle(key, attempt, "null")
                    else:
                        self.journal.settle(key, attempt, reply.model_dump_json(), reply.tokens)
                else:
                    break
                if reply is None:
                    continue
                proposal = validate_proposal(reply.proposal, used)
                # Clarification pauses only before the initial search, and is asked once.
                if proposal.clarification and (plans or self.journal.answer):
                    continue
                if proposal.queries or proposal.clarification:
                    accepted = Plan(
                        **proposal.model_dump(), parent=parent, reason=reason,
                        served_model=reply.served_model,
                    )
                    return {"plans": (*plans, accepted)}
        idea = f"{session.idea} {self.journal.answer}" if self.journal.answer else session.idea
        if routing_failed:
            reason += ":unexpected_model"
        return {
            "plans": (*plans, fallback(idea, used, f"{reason}:keyword_fallback", parent)),
            "model_routing_failed": routing_failed,
        }

    def _event(self, work: SearchWork, status, *, page=None, reason=None,
               retryable=False, retry_after=0) -> SearchAttempt:
        return SearchAttempt(
            source=work.provider.source, query=work.query, cursor=work.cursor,
            filters=work.provider.filters(self.request), retrieved_at=datetime.fromtimestamp(self.journal.clock(), UTC),
            status=status, page=page, reason=reason, retryable=retryable,
            retry_after=retry_after, attempt=work.attempt,
        )

    def _execute(self, work: SearchWork, key: str, old) -> SearchAttempt:
        if old is not None:
            if old["payload"]:
                return SearchAttempt.model_validate_json(old["payload"])
            return self._event(work, "error", reason="interrupted_attempt", retryable=True).model_copy(
                update={"retrieved_at": datetime.fromtimestamp(old["started"], UTC)}
            )
        if not self.journal.reserve(key, work.attempt, "provider", source=work.provider.source):
            return self._event(work, "unattempted", reason="search_budget_exhausted")
        try:
            page = work.provider.fetch(self.request, work.query, work.cursor, min(8, self.journal.remaining()))
            if any(record.source != work.provider.source for record in page.records):
                raise SearchError("provider_identity_mismatch")
            event = self._event(work, "success", page=page)
        except SearchError as error:
            event = self._event(work, "error", reason=str(error),
                                retryable=error.retryable, retry_after=error.delay)
        self.journal.settle(key, work.attempt, event.model_dump_json())
        return event

    def search(self, state: State) -> State:
        self.journal.stage("searching")
        searches = list(state["searches"])
        blocked = {
            event.source for event in searches
            if event.reason in {"authentication_rejected", "missing_api_key"}
        }
        limits = self.request.limits
        for query in state["plans"][-1].queries:
            queue = deque(SearchWork(provider, query) for provider in self.providers)
            while queue:
                now = self.journal.clock()
                earliest = None
                initial_pending = any(item.page_number == 1 and item.attempt == 1 for item in queue)
                for _ in range(len(queue)):
                    work = queue.popleft()
                    if initial_pending and (work.page_number != 1 or work.attempt != 1):
                        queue.append(work)
                        continue
                    source = work.provider.source
                    key = operation("search", source, query.terms, work.cursor)
                    old = next((row for row in self.journal.attempts(key)
                                if row["number"] == work.attempt), None)
                    due = max(work.available, self.journal.available_at(source, work.provider.min_interval))
                    if old is None and source not in blocked and now < due:
                        earliest = due if earliest is None else min(earliest, due)
                        queue.append(work)
                        continue
                    break
                else:
                    if earliest is not None and earliest - now < self.journal.remaining():
                        self.wait(earliest - now)
                        continue
                    postponed = [item for item in queue if item.page_number == 1 and item.attempt == 1]
                    if not postponed:
                        postponed = list(queue)
                    searches.extend(self._event(item, "unattempted", reason="provider_delay_exceeds_budget")
                                    for item in postponed)
                    queue = deque(item for item in queue if item not in postponed)
                    continue

                if source in blocked and old is None:
                    searches.append(self._event(work, "unattempted", reason="credential_error"))
                    continue
                event = self._execute(work, key, old)
                searches.append(event)
                if event.reason in {"authentication_rejected", "missing_api_key"}:
                    blocked.add(source)
                if event.retryable and work.attempt <= limits.retries:
                    delay = max(event.retry_after, 0.25 * 2 ** (work.attempt - 1))
                    queue.append(SearchWork(work.provider, query, work.cursor, work.page_number,
                                            work.seen, work.attempt + 1,
                                            event.retrieved_at.timestamp() + delay))
                if event.page is None or event.page.next_cursor is None:
                    continue
                cursor = event.page.next_cursor
                if cursor in (*work.seen, work.cursor):
                    searches.append(self._event(work, "limit", reason="repeated_cursor"))
                elif work.page_number >= limits.pages:
                    searches.append(self._event(work, "limit", reason="page_limit"))
                else:
                    queue.append(SearchWork(work.provider, query, cursor, work.page_number + 1,
                                            (*work.seen, cursor)))
        return {"searches": tuple(searches)}

    def rank_pool(self, state: State) -> State:
        self.journal.stage("ranking")
        records = [record for search in state["searches"] if search.page for record in search.page.records]
        groups, ambiguous = study_groups(records)
        summary: State = {
            "ambiguous": ambiguous,
            "pooled": len({record.version_id for record in records}),
            "resolved": len(groups),
        }
        try:
            selected, excluded = rank(self.request, groups, self.ranker)
        except (OSError, RuntimeError, ImportError, ValueError):
            summary["ranking_failed"] = True
            summary["selected"] = ()
        else:
            summary["selected"] = selected
            summary["excluded"] = excluded
        return summary

    def preprints(self, state: State) -> State:
        """RD-12: a shortlisted study whose records carry an arXiv ID but include no arXiv record gets
        arXiv's own record, fetched in one journaled `id_list` request. Only records whose arXiv ID
        was requested are kept, and they join a study only through the same RD-05 grouping, so a
        conflicting identifier stays separate. Ranks, scores and study IDs do not change; the study
        simply gains its preprint version, whose PDF route acquisition can use."""
        selected = state.get("selected", ())
        arxiv = next((provider for provider in self.providers if provider.source == "arxiv"), None)
        if not selected or state.get("ranking_failed") or not hasattr(arxiv, "lookup"):
            return {}
        wanted = sorted({key for study in selected if all(item.source != "arxiv" for item in study.versions)
                         for item in study.versions if (key := arxiv_key(item.arxiv_id))})
        if not wanted:
            return {}
        self.journal.stage("preprints")
        query = Query(terms="arxiv id lookup", facet="preprint versions of shortlisted studies")
        work = SearchWork(arxiv, query, ",".join(wanted))
        key = operation("arxiv_lookup", *wanted)
        rows = self.journal.attempts(key)
        events = []
        # Bounded like a search: one attempt plus `limits.retries` on a transient error. arXiv's
        # `id_list` answer took more than 8 s for nine IDs in a live run, so allow up to 20 s.
        for number in range(1, self.request.limits.retries + 2):
            old = next((row for row in rows if row["number"] == number), None)
            current = SearchWork(arxiv, query, work.cursor, attempt=number)
            if old is not None:
                event = (SearchAttempt.model_validate_json(old["payload"]) if old["payload"] else
                         self._event(current, "error", reason="interrupted_attempt", retryable=True))
            else:
                delay = self.journal.available_at("arxiv", arxiv.min_interval) - self.journal.clock()
                if delay > 0 and delay < self.journal.remaining() - 1:
                    self.wait(delay)
                if self.journal.remaining() <= 1:
                    event = self._event(current, "unattempted", reason="provider_delay_exceeds_budget")
                elif not self.journal.reserve(key, number, "provider", source="arxiv"):
                    event = self._event(current, "unattempted", reason="search_budget_exhausted")
                else:
                    try:
                        page = arxiv.lookup(tuple(wanted), min(20, self.journal.remaining() - 1))
                        if any(record.source != "arxiv" for record in page.records):
                            raise SearchError("provider_identity_mismatch")
                        event = self._event(current, "success", page=page)
                    except SearchError as error:
                        event = self._event(current, "error", reason=str(error), retryable=error.retryable,
                                            retry_after=error.delay)
                    self.journal.settle(key, number, event.model_dump_json())
            events.append(event)
            if not (event.status == "error" and event.retryable):
                break
            # Honour arXiv's Retry-After (HTTP 429 in live run 7); give up if it exceeds the budget. A 429
            # without one still needs a pause: in live run 10 the retry left 0.7 s after a 429 that took
            # 11 s to arrive (spacing counts from the start of the last request) and was refused again.
            pause = event.retry_after or (ARXIV_BACKOFF if event.reason == "rate_limited" else 0)
            if old is None and pause:
                if pause >= self.journal.remaining() - 1:
                    break
                self.wait(pause)
        searches = (*state["searches"], *events)
        event = events[-1]
        found = [record for record in (event.page.records if event.page else ())
                 if arxiv_key(record.arxiv_id) in set(wanted)]
        if not found:
            return {"searches": searches}
        records = [record for search in state["searches"] if search.page for record in search.page.records]
        groups, ambiguous = study_groups([*records, *found])
        regrouped = dict(groups)
        updated = []
        for study in selected:
            versions = regrouped.get(study.id)
            before = {item.version_id for item in study.versions}
            if versions is None or not before <= {item.version_id for item in versions}:
                updated.append(study)   # the grouping changed beyond this study: keep it as ranked
            else:
                updated.append(study.model_copy(update={"versions": versions}))
        return {"searches": searches, "selected": tuple(updated), "ambiguous": ambiguous,
                "pooled": len({record.version_id for record in (*records, *found)}),
                "resolved": len(groups)}

    def after_rank(self, state: State) -> str:
        successful_page = any(event.status == "success" for event in state["searches"])
        can_search = self.journal.usage()["provider_calls"] < self.request.limits.calls
        if (successful_page and can_search and self.journal.remaining() > 0
                and len(state.get("selected", ())) < self.request.target
                and len(state["plans"]) == 1 and not state.get("ranking_failed")
                and not state.get("model_routing_failed")):
            return "plan"
        return "publish"

    def finish(self, state: State) -> State:
        coverage = {}
        for source in SOURCES:
            events = [item for item in state["searches"] if item.source == source]
            pages = [event.page for event in events if event.page is not None]
            latest = {(event.query.terms, event.cursor): event for event in events}
            issues = tuple(dict.fromkeys(
                event.reason for event in latest.values() if event.reason is not None
            ))
            state_name = ("partial" if pages and issues else "complete" if pages else
                          "failed" if any(event.status == "error" for event in events) else "unattempted")
            coverage[source] = Coverage(
                status=state_name, reasons=issues, pages=len(pages),
                hits=sum(len(page.records) + page.skipped for page in pages),
            )
        selected = state.get("selected", ())
        question = state["plans"][0].clarification
        if question:
            status, stop = "clarification", "waiting_for_answer"
        elif state.get("ranking_failed"):
            status, stop = "failed", "ranker_unavailable"
        elif state["plans"][0].reason.endswith(":query_too_long"):
            status, stop = "failed", "keyword_query_too_long"
        elif not any(source.pages for source in coverage.values()):
            status, stop = "failed", "no_provider_page"
        else:
            status = "complete" if all(item.status == "complete" for item in coverage.values()) else "partial"
            if len(selected) >= self.request.target:
                stop = "target_met"
            elif self.journal.remaining() <= 0 or self.journal.usage()["provider_calls"] >= self.request.limits.calls:
                stop = "search_budget_exhausted"
            elif not state["plans"][-1].queries:
                stop = "no_new_query"
            else:
                stop = "shortfall_after_bounded_search"
        usage = self.journal.usage()
        usage.pop("charged_tokens")
        session = self.request.session
        return {"result": DiscoveryResult(
            session_id=session.id, job_id=self.request.job_id, idea=session.idea,
            date_from=session.date_from.isoformat() if session.date_from else None,
            date_to=session.date_to.isoformat() if session.date_to else None,
            language=self.request.language, plans=state["plans"], searches=state["searches"],
            coverage=coverage, status=status, question=question, selected=selected,
            pooled_records=state.get("pooled", 0), resolved_studies=state.get("resolved", 0),
            ambiguous_matches=state.get("ambiguous", ()), excluded=state.get("excluded", {}),
            shortfall=max(0, self.request.target - len(selected)), stop_reason=stop,
            ranker=self.ranker.identity, model=self.model.identity if self.model else "keyword_fallback",
            elapsed_seconds=round(self.journal.elapsed(), 3), **usage,
        )}
