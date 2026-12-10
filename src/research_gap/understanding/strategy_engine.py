"""Run retrieval-first, comprehensive, or combined analysis on one paper version."""

import json
from time import monotonic, time

from ..acquisition.contracts import AcquisitionOutcome
from ..acquisition.repository import stable_key
from ..contracts import Extraction, Passage
from ..rag.contracts import PaperScope, RetrievalQuery, RetrievedPassage
from ..rag.field_queries import terms
from ..rag.hybrid import POLICY_REVISION, HybridPolicy, HybridRetriever, rank_pool
from ..rag.provenance import resolve_hit
from ..rag.retrieval import LocalRetriever
from ..rag.store import PassageIndex
from .contracts import FIELDS, CheckedField, FieldEvidence, PaperProfile, PrincipalResult, checked_evidence_level, evidence_source
from .batch_verification import validate_assessments, verification_batches, verification_payload
from .claim_support import claim_clauses, clause_issues, complete_clause_qualifiers, missing_metrics, uncovered_terms
from .engine import FIELD_QUERIES
from .evidence import reviewed_all_text
from .strategy_batches import _regions, pack_slices, source_slices
from .strategy_contracts import (ACCEPTED_SUPPORT, BatchClaims, CheckedClaim, ClaimObservation,
                                 FieldBatchClaims, FullSupportReply, InferenceReply, Strategy,
                                 StrategyModel, StrategyProfile, StrategySettings, StrategySupport, SupportBatchReply,
                                 SupportReply)
from .strategy_model import build_payload, complete_reserved
from .strategy_store import StrategyStore

BATCH_PROMPT = (
    "Return all six field lists. An empty list means no claim was found in this request. "
    "Preserve scope, numeric units, comparators, direction and conditions. Attribute prior work separately. "
    "Use an explicit negative only when the study explicitly states it."
)
TERMINAL = {"served_model_mismatch", "usage_unavailable", "usage_limit_exceeded",
            "route_not_qualified", "context_limit", "time_limit", "provider_quota_or_rate_limit"}


def _json_object(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate response property")
    return result


def _evidence(passages):
    return [{"id": part.id, "text": part.quote} for part in passages]


def _distinct_windows(passages):
    # Identical or enclosed ranges from overlapping RAG hits add no evidence.
    kept = []
    for p in passages:
        if not any((q.page, q.region_id, q.document_id) == (p.page, p.region_id, p.document_id)
                   and q.start <= p.start and p.end <= q.end for q in kept):
            kept.append(p)
    return tuple(kept)


def _verification_priority(claim):
    """Spend limited checks on specific study evidence before generic background."""
    assertion = claim.assertion
    context = " ".join((assertion.attribute, assertion.value,
                        *(q.value for q in assertion.qualifiers)))
    quantitative = any(character.isdigit() for character in context)
    comparison = any(q.name in {"comparator", "condition", "dataset", "split", "unit", "metric"}
                     for q in assertion.qualifiers)
    return (not bool(claim.principal), not quantitative, not comparison, not assertion.qualifiers)


def _field_identity(field, proposal):
    # Normalize wording only in descriptive labels. Preserve case in scientific values and units.
    labels = {"methodology": "method", "optimization approach": "optimization method",
              "dataset used": "dataset", "evaluation metric": "metric"}
    subject = " ".join(proposal.subject.split())
    attribute = " ".join(proposal.attribute.lower().split())
    return (field, subject, labels.get(attribute, attribute),
            tuple(sorted((q.name, " ".join(q.value.split())) for q in proposal.qualifiers)))


def _claim_scope(field, claim):
    # Case and scientific units are preserved. Only whitespace and qualifier order are normalized.
    clean = lambda value: " ".join(value.split())
    return (field, clean(claim.subject), clean(claim.attribute),
            tuple(sorted((q.name, clean(q.value)) for q in claim.qualifiers)))


class StrategyAnalyst:
    def __init__(self, index: PassageIndex, strategy: Strategy, model: StrategyModel,
                 settings: StrategySettings, support: StrategySupport | None, policy: HybridPolicy):
        if model.route != settings.model:
            raise ValueError("strategy model does not match configured route")
        self.strategy, self.model, self.settings, self.support = strategy, model, settings, support
        self.index = index
        self.policy = policy
        self.retriever = HybridRetriever(LocalRetriever(index), policy)
        support_id = support.identity if support else f"separate-support-request:{model.identity}"
        self.support_id = support_id
        mode_revision = "engine2-strategies-v1" if settings.verification_mode == "individual" else "engine2-batch-v2"
        settings_identity = (settings.model_dump_json(exclude={
            "verification_mode", "verification_calls", "verification_batch_size"
        }) if settings.verification_mode == "individual" else settings.model_dump_json())
        if settings.verification_mode == "field_individual":
            mode_revision = "field-centric-individual-v4"
        self.configuration = stable_key(mode_revision, POLICY_REVISION, strategy, index.config.key,
                                        model.identity, support_id, policy.model_dump_json(), settings_identity)
        self.store = StrategyStore(index.repository, strategy, self.configuration, settings)
        self.deadline = self.store.started + settings.seconds

    def _call(self, source, origin, passages, payload, schema, call_cap, field=None, *, phase=None,
              phase_cap=None, deadline=None, validate=None):
        doc = source.document.id
        request = stable_key(origin, source.acquired_version_id, json.dumps(payload, sort_keys=True))
        if phase:
            request = f"{phase}:{request}"
        saved = self.store.checkpoint(doc, request)
        if saved:
            return (schema.model_validate_json(saved.content), None) if not saved.error else (None, saved.error)
        inputs = self.model.input_size(payload)
        if inputs + self.settings.output_tokens > self.settings.context_tokens:
            return None, "context_limit"
        reason = "budget_exhausted"
        for _ in range(1 + self.settings.retries):
            remaining = (self.deadline if deadline is None else deadline) - time()
            if remaining <= 0:
                break
            verification_headroom = (0, 0)
            if (phase in {"reading", "targeted"} and self.settings.verification_calls
                    and self.settings.paper_calls > 1 and self.support is None):
                verification_headroom = (max(0, self.settings.context_tokens - self.settings.output_tokens),
                                         self.settings.output_tokens)
            attempt = self.store.reserve(doc, request, tuple(part.id for part in passages), inputs, call_cap, phase_cap,
                                         verification_headroom)
            if attempt is None:
                break
            started = monotonic()
            try:
                reply = complete_reserved(self.model, self.store, attempt, payload, min(self.settings.timeout, remaining))
            except Exception:
                reply = InferenceReply(error="inference_unavailable")
            if not reply.error and reply.served_model != self.model.route:
                reply = reply.model_copy(update={"error": "served_model_mismatch", "content": ""})
            if (self.settings.verification_mode == "field_individual" and not reply.error
                    and reply.output_tokens is not None and reply.output_tokens > self.settings.output_tokens
                    and reply.input_tokens is not None and reply.input_tokens <= inputs):
                # Charge actual usage. Only this response is invalid; aggregate budgets still apply.
                reply = reply.model_copy(update={"error": "oversized_response", "content": ""})
            elif ((reply.input_tokens is not None and reply.input_tokens > inputs)
                    or (reply.output_tokens is not None and reply.output_tokens > self.settings.output_tokens)):
                reply = reply.model_copy(update={"error": "usage_limit_exceeded", "content": ""})
            if not reply.error and (time() >= self.deadline or monotonic() - started > min(self.settings.timeout, remaining)):
                reply = reply.model_copy(update={"error": "time_limit", "content": ""})
            outcome = None
            if not reply.error:
                try:
                    if len(reply.content) > 1_000_000:
                        raise ValueError("oversized model response")
                    json.loads(reply.content, object_pairs_hook=_json_object)
                    outcome = schema.model_validate_json(reply.content)
                    if validate:
                        validate(outcome)
                    if field and (len(getattr(outcome, field)) > (1 if self.strategy == "A" else 12)
                                  or any(getattr(outcome, other) for other in FIELDS if other != field)):
                        raise ValueError("wrong field or claim count")
                except ValueError:
                    outcome = None
                    reply = reply.model_copy(update={"error": "invalid_output", "content": ""})
            reason = reply.error
            if reason:
                reply = reply.model_copy(update={"content": ""})
            self.store.settle(attempt, reply, monotonic() - started, retryable=bool(reason and reason not in TERMINAL and reason != "oversized_response"))
            if outcome is not None or reason in TERMINAL or reason == "oversized_response":
                return outcome, reason
        return None, reason

    def _payload(self, passages, field=None, focus=()):
        instruction = BATCH_PROMPT
        evidence = _evidence(passages)
        if self.settings.verification_mode == "field_individual":
            instruction += (" Read the supplied text as a whole. Lead findings with the main experimental "
                            "answer: what changed, by how much, against which baseline, and under what "
                            "conditions? Preserve paired costs and benefits at each operating point. "
                            "Return at most two central findings, ordered by importance, and one concise "
                            "entry for each other field. Cite the results passage for each outcome. "
                            "Prefer the study question and main method over implementation details. "
                            "Leave a field empty when this text gives no evidence.")
            instruction += (" Supply principal_result as one cited main outcome with comparator, metric and "
                            "magnitude. Use null for missing components or for the entire result when this "
                            "window lacks the principal outcome. Use null when only a different field was requested.")
            # Local references are expanded to immutable passage IDs before citation resolution.
            evidence = [{"id": str(i), "text": p.quote} for i, p in enumerate(passages, 1)]
        if field:
            instruction += f" Fill only {field}; return empty arrays for other fields."
            if self.strategy == "A":
                instruction += " Return at most one claim."
        if focus:
            instruction += " Investigate whether this evidence supports, qualifies, or contradicts the listed claims."
        return build_payload(self.settings, instruction, {"evidence": evidence, "focus": focus}, self._batch_schema())

    def _batch_schema(self):
        return FieldBatchClaims if self.settings.verification_mode == "field_individual" else BatchClaims

    def _resolve_proposal(self, source, proposal, passages):
        allowed = {part.id: part for part in passages}
        evidence = []
        for identifier in dict.fromkeys(proposal.evidence_ids):
            part = allowed.get(identifier)
            if part is None or not resolve_hit(source, RetrievedPassage(
                passage=part, score=0, rank=1, version_id=source.acquired_version_id,
            ), part):
                return ()
            evidence.append(part)
        return tuple(evidence)

    def _check(self, source, field, proposal, passages, origin, call_cap):
        claimed = self._resolve_proposal(source, proposal, passages)
        if not claimed:
            return (), "insufficient", "invalid_citation", ()
        strict = self.settings.verification_mode == "field_individual"
        clauses, proof = (), ()
        if strict:
            quotes = tuple(p.quote for p in claimed)
            qualified = tuple(f"versus {q.value}" if q.name == "comparator" else q.value
                              for q in proposal.qualifiers)
            statement = "; ".join((proposal.value, *qualified))
            metrics = missing_metrics(statement, quotes)
            if metrics:
                return claimed, "partially_supported", "uncited_metric_terms: " + ", ".join(metrics), ()
            missing = uncovered_terms(statement, quotes)
            if missing:
                return claimed, "insufficient", "uncited_claim_terms: " + "; ".join(missing), ()
            clauses = claim_clauses(statement)
        if self.support:
            key = stable_key("semantic-check", field, proposal.model_dump_json(), *[part.id for part in claimed])
            saved = self.store.plan(source.document.id, key)
            if saved is None:
                try:
                    saved = self.support.check(field, proposal, claimed)
                    SupportReply(verdict=saved)
                except Exception:
                    saved = "unavailable"
                self.store.plan(source.document.id, key, saved)
            verdict = saved
        else:
            payload = build_payload(
                self.settings, ("Independently check whether the cited evidence entails this exact claim and all "
                "qualifiers. A statement about one experiment cannot establish a study-wide result. "
                "Check that the cited text identifies the experiment, dataset and comparator. Return fully_supported "
                "only if every material clause is established by the citations, partially_supported if some clauses "
                "are established and others are missing, insufficient for ambiguous scope, contradicted for contrary "
                "evidence, or unavailable when evidence is missing. List all unsupported clauses in uncovered_parts "
                "for partial support and give an empty list for full support. Echo claim_clauses exactly and in "
                "order in clauses. Each clause requires exact source substrings with passage_id, quote and the "
                "qualifier inside that quote (null if absent). Keep each qualifier attached to its own result."
                if strict else
                "Independently check whether the cited evidence entails this exact claim and all "
                "qualifiers. Return contradicted, insufficient, or unavailable when support is absent."),
                {"field": field, "claim": proposal.model_dump(mode="json"), "evidence": _evidence(claimed),
                 **({"claim_clauses": clauses} if strict else {})},
                FullSupportReply if strict else SupportReply,
            )
            phase = "verification" if self.settings.verification_mode == "field_individual" else None
            # New verification gets its own operation key. Retain all prior budget charges and saved artifacts.
            operation = f"{origin}:clause-support-v3" if strict else f"{origin}:support"
            response, _ = self._call(source, operation, claimed, payload, FullSupportReply if strict else SupportReply, call_cap,
                                     phase=phase, phase_cap=self.settings.verification_calls if phase else None)
            verdict = response.verdict if response is not None else "unavailable"
            if strict and response:
                proof = complete_clause_qualifiers(response.clauses)
                if verdict == "fully_supported":
                    issues = clause_issues(clauses, claimed, proof)
                    if issues:
                        return claimed, "partially_supported", "; ".join(issues), proof
            if response and response.uncovered_parts:
                return claimed, verdict, "uncovered_parts: " + "; ".join(response.uncovered_parts), proof
        if strict and verdict == "supported":
            verdict = "unavailable"
        return claimed, verdict, None if verdict in ACCEPTED_SUPPORT else f"claim_{verdict}", proof

    @staticmethod
    def _validate_principal(field):
        def validate(reply):
            if field not in {None, "findings"} and getattr(reply, "principal_result", None):
                raise ValueError("principal result is outside the requested field")
        return validate

    def _extract(self, source, passages, origin, call_cap, diagnostics, field=None, focus=(), *,
                 phase=None, phase_cap=None, deadline=None):
        reply, reason = self._call(source, origin, passages, self._payload(passages, field, focus),
                                   self._batch_schema(), call_cap, field, phase=phase, phase_cap=phase_cap,
                                   deadline=deadline,
                                   validate=self._validate_principal(field))
        if reply is None:
            diagnostics.append(reason)
            return (), False
        claims = []
        principal = getattr(reply, "principal_result", None)
        for name in FIELDS:
            proposals = getattr(reply, name)
            if name == "findings" and principal is not None:
                proposals = (principal, *proposals)
            for proposal in proposals:
                is_principal = proposal is principal
                if self.settings.verification_mode == "field_individual":
                    aliases = {str(i): p.id for i, p in enumerate(passages, 1)}
                    proposal = proposal.model_copy(update={"evidence_ids": tuple(
                        aliases.get(identifier, "invalid") for identifier in proposal.evidence_ids)})
                if phase:
                    citations = self._resolve_proposal(source, proposal, passages)
                    verdict, warning = ("unavailable", None) if citations else ("insufficient", "invalid_citation")
                else:
                    citations, verdict, warning, _ = self._check(source, name, proposal, passages, origin, call_cap)
                if warning:
                    diagnostics.append(warning)
                scope = (_field_identity(name, proposal) if self.settings.verification_mode == "field_individual"
                         else _claim_scope(name, proposal))
                identity = stable_key(source.document.id, source.acquired_version_id, repr(scope),
                                      " ".join(proposal.value.split()), proposal.polarity)
                claims.append(CheckedClaim(id=identity, field=name, assertion=proposal, verdict=verdict,
                                           citations=citations, origins=(origin,),
                                           principal=proposal if is_principal else None, observations=(
                                               ClaimObservation(origin=origin, verdict=verdict,
                                                                evidence_ids=proposal.evidence_ids,
                                                                resolved_ids=tuple(part.id for part in citations)),
                                           )))
        return tuple(claims), True

    def _retrieve(self, source, corpus, field, title, abstract, *, focus=()):
        scope = RetrievalQuery(session_id=source.session_id, job_id=source.job_id, corpus_id=corpus,
                               paper=PaperScope(study_id=source.study_id, version_id=source.acquired_version_id,
                                               document_id=source.document.id),
                               query=FIELD_QUERIES[field], top_k=10)
        key = f"rag:{field}"
        saved = self.store.plan(source.document.id, key)
        if saved is None:
            pool = self.retriever.candidates(scope, source, field, title=title, abstract=abstract,
                                             deadline=monotonic() + max(0, self.deadline - time()))
            ranked = rank_pool(pool, self.policy, 20 if focus else 10)
            candidates = [pool.passages[pid] for pid, _ in ranked]
            if focus:
                keywords = set(terms(" ".join(item["value"] + " " + item["attribute"] for item in focus)))
                # Prioritize evidence about the focused claim within the existing hybrid candidates.
                candidates.sort(key=lambda part: -len(keywords.intersection(terms(part.quote))))
            saved = self.store.plan(source.document.id, key,
                                    {"ids": [part.id for part in candidates[:10]], "diagnostics": pool.diagnostics})
        passages = tuple(self.index.passage(source.document.id, pid) for pid in saved["ids"])
        if any(part is None or not resolve_hit(source, RetrievedPassage(
            passage=part, rank=1, score=0, version_id=source.acquired_version_id,
        ), part) for part in passages):
            return (), ("citation_scope_or_span_mismatch",)
        return passages, tuple(saved["diagnostics"])

    def analyze(self, source: AcquisitionOutcome, corpus: str, *, title: str = "", abstract: str | None = None):
        if self.index.repository.get(source.study_id) != source:
            raise ValueError("analysis requires the committed paper version in this job")
        with self.index.repository.jobs.connect() as db:
            row = db.execute("""SELECT document_ids FROM corpus_snapshots
                WHERE session_id=? AND job_id=? AND corpus_id=?""", (*self.index.repository.scope, corpus)).fetchone()
        if row is None or source.document.id not in json.loads(row[0]):
            raise ValueError("document is outside the selected corpus")
        doc = source.document.id
        saved_corpus = self.store.plan(doc, "corpus", corpus)
        if saved_corpus != corpus:
            raise ValueError("resume with the original corpus snapshot")
        saved = self.store.profile(doc, corpus)
        if saved:
            return saved
        if self.settings.verification_mode in {"batched", "field_individual"}:
            result = self._phased(source, corpus, title, abstract)
        elif self.strategy == "A":
            result = self._retrieval_first(source, corpus, title, abstract)
        else:
            result = self._document_first(source, corpus, title, abstract)
        self.store.save_profile(result)
        return result

    def _verified_batches(self, source, candidates, diagnostics, cap):
        checked = {}
        candidates = list(merge_claims(candidates))
        for batch in verification_batches(self.settings, self.model, candidates):
            if self.support:
                responses = []
                for claim in batch:
                    parts, verdict, _, _ = self._check(source, claim.field, claim.assertion,
                                                    claim.citations, "local-verification", cap)
                    responses.append((claim.id, verdict, tuple(part.id for part in parts)))
            else:
                passages = tuple({part.id: part for claim in batch for part in claim.citations}.values())
                response, reason = self._call(
                    source, "batch-verification", passages, verification_payload(self.settings, batch),
                    SupportBatchReply, self.settings.paper_calls, phase="verification", phase_cap=cap,
                    validate=lambda reply: validate_assessments(reply, batch),
                )
                if response is None:
                    diagnostics.append(f"verification_{reason}")
                    if reason == "budget_exhausted" or reason in TERMINAL - {"context_limit"}:
                        break
                    continue
                responses = [(item.claim_id, item.verdict, item.evidence_ids) for item in response.assessments]
            for identifier, verdict, ids in responses:
                checked[identifier] = verdict, ids
        output = []
        for claim in candidates:
            if claim.id in checked:
                verdict, ids = checked[claim.id]
                citations = tuple(p for p in claim.citations if p.id in ids)
                observation = ClaimObservation(origin="verification", verdict=verdict,
                                               evidence_ids=ids, resolved_ids=ids)
                claim = claim.model_copy(update={"verdict": verdict, "citations": citations,
                                                 "observations": (*claim.observations, observation)})
            output.append(claim)
        return output

    def _phased(self, source, corpus, title, abstract):
        settings = self.settings
        verification = min(settings.verification_calls, max(0, settings.paper_calls - 1))
        targeted = min(settings.followups, max(0, settings.paper_calls - verification - 1)) if self.strategy == "C" else 0
        reading = max(0, settings.paper_calls - verification - targeted)
        verification_start = self.deadline - min(50, settings.seconds * .30) if verification else self.deadline
        reading_stop = verification_start - min(25, settings.seconds * .15) if targeted else verification_start
        diagnostics, candidates, examined, reviewed = [], [], {}, []
        parts = ()
        if self.strategy != "A":
            def fits(window):
                return (sum(self.model.source_size(part.quote) for part in window) <= settings.source_tokens
                        and self.model.input_size(self._payload(window)) + settings.output_tokens <= settings.context_tokens)
            parts = source_slices(source, lambda part: fits((part,)))
            batches = tuple(pack_slices(parts, fits))
            manifest = [[part.id for part in batch] for batch in batches]
            if self.store.plan(source.document.id, "batches", manifest) != manifest:
                raise ValueError("canonical batch plan changed on restart")
            self.store.save_slices(source.document.id, parts)
            for number, batch in enumerate(batches, 1):
                proposals, complete = self._extract(source, batch, f"batch:{number}", settings.paper_calls, diagnostics,
                                                    phase="reading", phase_cap=reading, deadline=reading_stop)
                candidates.extend(proposals)
                if complete:
                    reviewed.extend(batch)
                elif (settings.verification_mode == "field_individual" and len(batch) > 1
                      and diagnostics[-1:] in (["oversized_response"], ["incomplete_output"])):
                    # Replay the same two smaller windows after an interrupted split.
                    middle = len(batch) // 2
                    for half, window in enumerate((batch[:middle], batch[middle:])):
                        recovered, ok = self._extract(source, window, f"batch:{number}:half:{half}",
                                                      settings.paper_calls, diagnostics, phase="reading",
                                                      phase_cap=reading, deadline=reading_stop)
                        candidates.extend(recovered)
                        if ok:
                            reviewed.extend(window)
            examined = {field: tuple(reviewed) for field in FIELDS}
        if self.strategy == "A" or (targeted and parts):
            rag_cap = reading if self.strategy == "A" else targeted
            found = {claim.field for claim in candidates if claim.citations}
            missing = [field for field in FIELDS if field not in found]
            grouped = {}
            for claim in merge_claims(candidates):
                if claim.citations:
                    grouped.setdefault(_claim_scope(claim.field, claim.assertion), []).append(claim)
            conflicts = {}
            for group in grouped.values():
                if len(group) > 1:
                    conflicts.setdefault(group[0].field, group)
            fields = tuple(dict.fromkeys((*conflicts, *missing)))
            for field in fields[:rag_cap]:
                focus = tuple(item.assertion.model_dump(mode="json", exclude={"evidence_ids"})
                              for item in conflicts.get(field, ())[:2])
                passages, warnings = self._retrieve(source, corpus, field, title, abstract, focus=focus)
                diagnostics.extend(warnings)
                if not passages:
                    continue
                if settings.verification_mode == "field_individual":
                    passages = _distinct_windows(passages)
                window = next(pack_slices(passages[:5], lambda window: self.model.input_size(
                    self._payload(window, field, focus)) + settings.output_tokens <= settings.context_tokens))
                proposals, reviewed_window = self._extract(
                    source, window, f"targeted:{field}", settings.paper_calls, diagnostics, field, focus,
                    phase="targeted", phase_cap=rag_cap, deadline=verification_start,
                )
                candidates.extend(proposals)
                if reviewed_window:
                    examined[field] = (*examined.get(field, ()), *window)
        if settings.verification_mode == "field_individual":
            claims = self._verify_final(source, candidates, diagnostics)
        else:
            claims = self._verified_batches(source, candidates, diagnostics, verification)
        return self._publish(source, corpus, claims, examined, parts, tuple(reviewed), diagnostics)

    def _verify_final(self, source, candidates, diagnostics):
        # Give each populated field a turn before checking additional details.
        groups = {field: [] for field in ("findings", "problem", "methods", "datasets", "metrics", "limitations")}
        for claim in merge_claims(candidates):
            groups[claim.field].append(claim)
        for group in groups.values():
            group.sort(key=_verification_priority)
        results = []
        for position in range(max(map(len, groups.values()), default=0)):
            for group in groups.values():
                if position >= len(group):
                    continue
                claim = group[position]
                if not claim.citations:
                    results.append(claim)
                    continue
                proposal = claim.assertion.model_copy(update={"evidence_ids": tuple(p.id for p in claim.citations)})
                evidence, verdict, warning, proof = self._check(source, claim.field, proposal, claim.citations,
                                                         claim.id, self.settings.paper_calls)
                observation = ClaimObservation(origin="final", verdict=verdict, evidence_ids=proposal.evidence_ids,
                                               resolved_ids=tuple(p.id for p in evidence))
                results.append(claim.model_copy(update={"verdict": verdict, "clause_support": proof,
                                                        "observations": (*claim.observations, observation)}))
                if warning:
                    diagnostics.append(warning)
        return results

    def _retrieval_first(self, source, corpus, title, abstract):
        claims, diagnostics, examined = [], [], {}
        for field in FIELDS:
            passages, warnings = self._retrieve(source, corpus, field, title, abstract)
            diagnostics.extend(warnings)
            for count in (5, 10):
                window = passages[:count]
                if not window or (count == 10 and len(window) <= 5):
                    break
                proposals, reviewed = self._extract(source, window, f"rag:{field}:{count}",
                                                    self.settings.paper_calls, diagnostics, field)
                claims.extend(proposals)
                if reviewed:
                    examined[field] = window
                if any(claim.verdict in ACCEPTED_SUPPORT for claim in proposals):
                    break
        return self._publish(source, corpus, claims, examined, (), (), diagnostics)

    def citation(self, source: AcquisitionOutcome, corpus: str, identifier: str) -> Passage | None:
        if (self.index.repository.get(source.study_id) != source
                or self.store.plan(source.document.id, "corpus") != corpus):
            return None
        part = self.store.slice(source.document.id, identifier) or self.index.passage(source.document.id, identifier)
        if part is None:
            return None
        hit = RetrievedPassage(passage=part, score=0, rank=1, version_id=source.acquired_version_id)
        return part if resolve_hit(source, hit, part) else None

    def _document_first(self, source, corpus, title, abstract):
        def fits(parts):
            return (sum(self.model.source_size(part.quote) for part in parts) <= self.settings.source_tokens
                    and self.model.input_size(self._payload(parts)) + self.settings.output_tokens
                    <= self.settings.context_tokens)

        parts = source_slices(source, lambda part: fits((part,)))
        batches = tuple(pack_slices(parts, fits))
        manifest = [[part.id for part in batch] for batch in batches]
        if self.store.plan(source.document.id, "batches", manifest) != manifest:
            raise ValueError("canonical batch plan changed on restart")
        self.store.save_slices(source.document.id, parts)
        claims, reviewed, diagnostics, examined = [], [], [], {}
        reserve = min(self.settings.followups, max(0, self.settings.paper_calls - 1)) if self.strategy == "C" else 0
        base_cap = self.settings.paper_calls - reserve
        for index, batch in enumerate(batches, 1):
            proposals, complete = self._extract(source, batch, f"batch:{index}", base_cap, diagnostics)
            claims.extend(proposals)
            if complete:
                reviewed.extend(batch)
        for field in FIELDS:
            examined[field] = tuple(reviewed)
        if reserve and parts:
            self._followup(source, corpus, title, abstract, reserve, claims, examined, diagnostics)
        return self._publish(source, corpus, claims, examined, parts, tuple(reviewed), diagnostics)

    def _followup(self, source, corpus, title, abstract, reserve, claims, examined, diagnostics):
        pending = []
        merged = merge_claims(claims)
        for field in FIELDS:
            related = [claim for claim in merged if claim.field == field]
            uncertain = [claim for claim in related if claim.verdict not in ACCEPTED_SUPPORT or claim.possible_conflicts]
            if uncertain or not any(claim.verdict in ACCEPTED_SUPPORT for claim in related):
                pending.append((field, tuple(claim.assertion.model_dump(mode="json", exclude={"evidence_ids"})
                                             for claim in uncertain[:2])))
        # Investigate existing conflicting or underspecified claims before empty fields.
        pending.sort(key=lambda item: not item[1])
        cap = self.store.plan(source.document.id, "followup_cap",
                              min(self.settings.paper_calls, self.store.usage(source.document.id).calls + reserve))
        for field, focus in pending[:reserve]:
            passages, warnings = self._retrieve(source, corpus, field, title, abstract, focus=focus)
            diagnostics.extend(warnings)
            if not passages:
                continue
            selected = tuple(pack_slices(passages, lambda parts: self.model.input_size(
                self._payload(parts, field, focus)) + self.settings.output_tokens <= self.settings.context_tokens))[0]
            proposals, reviewed = self._extract(source, selected, f"targeted:{field}", cap, diagnostics, field, focus)
            claims.extend(proposals)
            if reviewed:
                examined[field] = (*examined[field], *selected)

    def _publish(self, source, corpus, claims, examined, parts, reviewed, diagnostics):
        merged = merge_claims(claims)
        complete = bool(parts) and len(parts) == len(reviewed) and source.document.parsing not in {"partial", "failed"}
        fields = {}
        for field in FIELDS:
            field_text = examined.get(field, ())
            ids = tuple(dict.fromkeys(part.id for part in field_text))
            related = [claim for claim in merged if claim.field == field]
            supported = [claim for claim in related if claim.verdict in ACCEPTED_SUPPORT and not claim.possible_conflicts]
            chosen = supported[0] if supported else None
            field_complete = complete or (self.strategy == "A" and not diagnostics
                                          and reviewed_all_text(source, field_text))
            if chosen:
                status = "explicit_negative" if chosen.assertion.polarity == "explicit_negative" else "supported"
            else:
                status = "unreported" if field_complete and not related else "insufficient_evidence"
            rejected = any(claim.citations and any(
                (item.origin == "final" or self.settings.verification_mode != "field_individual")
                and item.verdict in {"partially_supported", "insufficient", "contradicted"} for item in claim.observations
            ) for claim in related)
            if chosen:
                label = FieldEvidence(status="stated", evidence_level="verified",
                                      support_verdict="fully_supported" if chosen.verdict == "fully_supported" else None)
            elif rejected:
                label = FieldEvidence(status="rejected_by_verifier", evidence_level="none", reason="no_candidate_passed_support")
            elif status == "unreported":
                label = (FieldEvidence(status="not_stated_in_abstract", evidence_level="abstract",
                                       reason="no_observation_in_examined_abstract")
                         if evidence_source(source.document) == "abstract" else
                         FieldEvidence(status="not_found_in_full_text", evidence_level="full_text",
                                       reason="no_observation_in_examined_full_text"))
            else:
                reason = "candidate_unresolved" if related else "source_or_reading_incomplete"
                label = FieldEvidence(status="source_limited", evidence_level="none", reason=reason)
            fields[field] = CheckedField(evidence=label, extraction=Extraction(
                study_id=source.study_id, field=field, status=status, examined_passage_ids=ids,
                value=chosen.assertion.value if chosen else None,
                evidence_ids=tuple(part.id for part in chosen.citations) if chosen else (),
            ))
        principal_claim = next((c for c in merged if c.principal and c.citations), None)
        principal = PrincipalResult(status="source_limited", evidence_level="none", reason="no_cited_principal_result")
        if principal_claim:
            claim = principal_claim
            supported = claim.verdict in ACCEPTED_SUPPORT and not claim.possible_conflicts
            rejected = claim.verdict in {"partially_supported", "contradicted", "insufficient"}
            assertion_text = " ".join((claim.assertion.value, *(q.value for q in claim.assertion.qualifiers)))
            # A verified verdict applies to the assertion, not additional model metadata.
            def verified_component(value):
                return value if supported and value and value in assertion_text else None

            principal = PrincipalResult(
                status="stated" if supported else "rejected_by_verifier" if rejected else "source_limited",
                reason=None if supported else "principal_result_support_unresolved",
                evidence_level="verified" if supported else
                "abstract" if claim.citations[0].page is None else "full_text",
                value=claim.assertion.value if supported else None,
                comparator=verified_component(claim.principal.comparator),
                metric=verified_component(claim.principal.metric), magnitude=verified_component(claim.principal.magnitude),
                quote=claim.citations[0].quote, evidence_ids=tuple(p.id for p in claim.citations))
        fact_count = sum(field.extraction.value is not None for field in fields.values())
        profile = PaperProfile(session_id=source.session_id, job_id=source.job_id, study_id=source.study_id,
                               version_id=source.acquired_version_id, document_id=source.document.id, corpus_id=corpus,
                               model=self.model.identity, support_checker=self.support_id, configuration=self.configuration, principal_result=principal,
                               availability=source.document.availability, parsing=source.document.parsing,
                               evidence_source=evidence_source(source.document), fields=fields,
                               evidence_level=checked_evidence_level(evidence_source(source.document), bool(fact_count)),
                               status="complete" if fact_count == 6 and source.document.parsing != "partial"
                               and (self.strategy == "A" or complete) else "partial" if fact_count else "unavailable",
                               source_reason=source.failure_reason, representation_id=source.document.representation_id,
                               unevaluated_pages=tuple(page.number for page in source.representation.pages
                                                       if page.status in {"partial", "unavailable"})
                               if source.representation else ())
        reviewed_ids = {part.id for part in reviewed}
        return StrategyProfile(strategy=self.strategy, profile=profile, claims=merged,
                               planned_source_slices=tuple(part.id for part in parts),
                               examined_source_slices=tuple(part.id for part in reviewed),
                               unexamined_source_slices=tuple(part.id for part in parts if part.id not in reviewed_ids),
                               diagnostics=tuple(dict.fromkeys(diagnostics)),
                               canonical_characters=sum(len(text) for _, _, text in _regions(source)),
                               examined_characters=_covered(p for window in examined.values() for p in window),
                               document_read_characters=_covered(reviewed),
                               unverified_claims=sum(claim.verdict == "unavailable" for claim in merged))


def _covered(passages):
    positions = {}
    for passage in passages:
        positions.setdefault((passage.page, passage.region_id), []).append((passage.start, passage.end))
    covered = 0
    for spans in positions.values():
        end = 0
        for start, stop in sorted(spans):
            covered += max(0, stop - max(start, end))
            end = max(end, stop)
    return covered


def merge_claims(claims: list[CheckedClaim]) -> tuple[CheckedClaim, ...]:
    unique = {}
    for claim in claims:
        old = unique.get(claim.id)
        if old is None:
            unique[claim.id] = claim
            continue
        # Keep citations supporting the retained verdict, including independent supporting spans.
        observations = (*old.observations, *claim.observations)
        verdicts = {item.verdict for item in observations}
        if verdicts & ACCEPTED_SUPPORT and "contradicted" in verdicts:
            winner = old.model_copy(update={"verdict": "insufficient",
                                            "citations": tuple({p.id: p for p in (*old.citations, *claim.citations)}.values())})
        elif claim.verdict == old.verdict:
            winner = old.model_copy(update={"citations": tuple({p.id: p for p in (*old.citations, *claim.citations)}.values())})
        else:
            winner = claim if claim.verdict in ACCEPTED_SUPPORT or (not old.citations and claim.citations) else old
        unique[claim.id] = winner.model_copy(update={"origins": tuple(dict.fromkeys((*old.origins, *claim.origins))),
                                                       "observations": observations, "principal": winner.principal or old.principal or claim.principal})
    result = []
    for claim in unique.values():
        conflicts = tuple(other.id for other in unique.values() if other.id != claim.id
                          and other.verdict in ACCEPTED_SUPPORT and claim.verdict in ACCEPTED_SUPPORT
                          and _claim_scope(other.field, other.assertion) == _claim_scope(claim.field, claim.assertion))
        result.append(claim.model_copy(update={"possible_conflicts": conflicts}))
    return tuple(result)
