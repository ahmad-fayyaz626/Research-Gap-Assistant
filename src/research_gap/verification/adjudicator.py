"""Evidence adjudication of reject and retain decisions (EV-T12, rule EV-O).

The critic's validator (EV-05/EV-H) checks citation identity, tier, corpus membership and the search
rules. It does not check that the quotes settle the decision. This layer sends every `reject` and
`retain` of one critic call to one batched adjudicator call. The adjudicator assesses the cited
evidence against the gap without seeing the proposed outcome or which side a quote was cited for.
Deterministic rules then decide whether the decision stands. Anything not upheld becomes `uncertain`
(fail closed): a failed reject never becomes a retain, and a failed retain never becomes a reject.

The pattern is DF-T8's `judge_answers` (`gaps/decide.py`): one reserved, journaled, replayable
`structured_call` in the shared ledger.

EV-T13: the rules are versioned per run (`RULE_SETS`). `ev-t12` is the EV-T12 adjudicator (v2) byte for
byte, so a run recorded before EV-T13 resumes with its own call keys. `ev-t13` (v3) adds the gap form
(a retain must state a gap, not restate a finding) and the consistency rule. Stored records are never
re-evaluated.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace

from ..acquisition.repository import AcquisitionRepository, stable_key
from ..comparison.contracts import ComparisonInput
from ..contracts import Decision
from ..gaps.brief import QUOTE_LADDER
from ..gaps.reasoner import structured_call
from ..understanding.strategy_contracts import StrategyModel, StrategySettings
from ..understanding.strategy_model import build_payload
from .contracts import (AdjudicatedQuote, Adjudication, AdjudicationItemReply, AdjudicationReply,
                        AdjudicationReplyV3, CallLabels, CriticDecision, LabelledEvidence, LabelledItem, LabelledStudy)
from .critic import REVISION, STRATEGY, CriticRound, Judgement

INSTRUCTION_V2 = (
    "You are an independent evidence adjudicator for research-gap claims. For each item you get a claimed "
    "research gap and numbered quotes from studies. First assess the quotes on their own, before reading the "
    "reviewer note. For each quote give its relevance to the claim (direct, partial or unrelated) and whether "
    "it concerns the same population, method and context as the claim itself (same, different or unclear); "
    "judge scope against the claim, and use the research question only as context. A quote marked "
    "quote_truncated was cut to fit: what is not shown is unknown, not absent. Then say what the quotes, "
    "read on their own, establish about the claimed gap: "
    "contradicted (they show the gap does not hold, for example the missing thing is in fact reported), "
    "confirmed (they show the gap as stated exists), or not_established. Give strength entails only when the "
    "quotes fully establish that status; give partial when a conclusion would go beyond them. Set "
    "extraction_error to true only if a quote marked source_study explicitly reports what the claim says is "
    "missing. Only then read the reviewer note and say what the note itself states about the claimed gap "
    "(contradicted, confirmed, not_established or mixed). A note that confirms the claim and adds that the "
    "research question is still open is confirmed; use mixed only when the note both supports and denies "
    "the claim. Judge only from the quotes given; absence of a quote is not evidence. Answer every item, "
    "using its number.")
# EV-T13 (v3): the v2 text with the gap form asked from the claim and quotes, before the note.
INSTRUCTION_V3 = (
    "You are an independent evidence adjudicator for research-gap claims. For each item you get a claimed "
    "research gap and numbered quotes from studies. First assess the quotes on their own, before reading the "
    "reviewer note. For each quote give its relevance to the claim (direct, partial or unrelated) and whether "
    "it concerns the same population, method and context as the claim itself (same, different or unclear); "
    "judge scope against the claim, and use the research question only as context. A quote marked "
    "quote_truncated was cut to fit: what is not shown is unknown, not absent. Then, still before the note, "
    "classify gap_form, the form of the claim, from the claim and the quotes: stated_limitation (the claim names a "
    "limitation, weakness, open issue or future work, and a quote has the authors state it, even when it is "
    "phrased as a result); missing_evaluation (the claim says a specific evaluation, measurement or comparison "
    "was not done); conflict (the claim says studies disagree and the quotes report incompatible results on "
    "the same question); reported_finding (the quotes report a result and the claim restates it without naming "
    "anything missing, limited or contested; a research question asking for more work does not change this); "
    "unclear (the quotes do not show which). Set stated_absence to true only if a quote explicitly says that "
    "what the claim names was not done, not reported or not addressed; silence, an unknown field or a missing "
    "quote is never absence. Then say what the quotes, read on their own, establish about the claimed gap: "
    "contradicted (they show the gap does not hold, for example the missing thing is in fact reported), "
    "confirmed (they show the gap as stated exists), or not_established. Give strength entails only when the "
    "quotes fully establish that status; give partial when a conclusion would go beyond them. Set "
    "extraction_error to true only if a quote marked source_study explicitly reports what the claim says is "
    "missing. Only then read the reviewer note and say what the note itself states about the claimed gap "
    "(contradicted, confirmed, not_established or mixed). A note that confirms the claim and adds that the "
    "research question is still open is confirmed; use mixed only when the note both supports and denies "
    "the claim. Judge only from the quotes given; absence of a quote is not evidence. Answer every item, "
    "using its number.")
INSTRUCTION = INSTRUCTION_V3                     # the current adjudicator
PHASE = "adjudicate"
QUOTE_CHARACTERS = 1500         # live finding (T12-17): decisive words came after character 600
QUOTE_STEPS = (QUOTE_CHARACTERS, 600, *QUOTE_LADDER)
ADJUDICATED = {"reject", "retain"}
GAP_FORMS = {"stated_limitation", "missing_evaluation", "conflict"}     # forms that state a gap


@dataclass(frozen=True)
class RuleSet:
    """One versioned set of Engine 5 decision rules (EV-T13)."""
    name: str
    instruction: str
    schema: type
    gap_form: bool          # v3 retain rules (gap form, stated absence, conflict studies)
    consistency: bool       # identical evidence must not get an incompatible verdict
    labels: bool            # study-label rule on refinements, and label maps in the round entries


RULE_SETS = {
    "ev-t12": RuleSet("ev-t12", INSTRUCTION_V2, AdjudicationReply, gap_form=False, consistency=False, labels=False),
    "ev-t13": RuleSet("ev-t13", INSTRUCTION_V3, AdjudicationReplyV3, gap_form=True, consistency=True, labels=True),
}
CURRENT_RULES = "ev-t13"
LEGACY_RULES = "ev-t12"            # a run with round entries but no stored rule set was recorded before EV-T13


# --- evidence ----------------------------------------------------------------------------------------

def evidence_studies(data: ComparisonInput) -> dict[str, str]:
    """Evidence ID -> study ID for every resolved claim citation and abstract span of the corpus."""
    found = {}
    for study in data.studies:
        for claim in study.claims:
            for span in claim.citations:
                if span.resolved:
                    found[span.evidence_id] = study.study_id
        for item in study.observations:
            if item.span.resolved:
                found[item.span.evidence_id] = study.study_id
    return found


def _quotes(judgement: Judgement, brief, source: set[str]) -> list[tuple[AdjudicatedQuote, object]]:
    """The decision's cited evidence, both sides merged in brief order, numbered Q1… The same quote text
    cited on the same side from the same study is one entry that keeps every evidence ID (T12-20)."""
    decision = judgement.decision.decision
    sides = {"supporting": set(decision.supporting_ids), "conflicting": set(decision.conflicting_ids)}
    quoted, seen = [], {}
    for ref in brief.evidence:
        side = next((name for name, ids in sides.items() if ids & set(ref.evidence_ids)), None)
        if side is None:
            continue
        key = (ref.study_id, side, tuple(ref.quotes))
        if key in seen:
            index = seen[key]
            quote, first = quoted[index]
            merged = tuple(dict.fromkeys((*quote.evidence_ids, *ref.evidence_ids)))
            quoted[index] = (quote.model_copy(update={"evidence_ids": merged}), first)
            continue
        seen[key] = len(quoted)
        quoted.append((AdjudicatedQuote(quote=f"Q{len(quoted) + 1}", study_id=ref.study_id,
                                        evidence_ids=tuple(ref.evidence_ids), source_study=ref.study_id in source,
                                        side=side), ref))
    return quoted


def _cut(ref, limit: int) -> tuple[str, bool]:
    text = " … ".join(ref.quotes)
    return text[:limit], len(text) > limit


def _item_labels(quoted) -> dict[str, str]:
    """Study ID -> its per-item label `S<n>`, in quote order."""
    labels = {}
    for _, ref in quoted:
        labels.setdefault(ref.study_id, f"S{len(labels) + 1}")
    return labels


def adjudication_payload(items: list[tuple[Judgement, list]], brief, quote_characters: int) -> dict:
    """What the adjudicator receives. No proposed outcome, side, tier of the decision, stop flag, reason
    code or raw identifier; the critic's reason comes last, as `reviewer_note`. (The same for v2 and v3.)"""
    payload = []
    for number, (judgement, quoted) in enumerate(items, 1):
        labels = _item_labels(quoted)
        revision = judgement.revision
        payload.append({
            "number": number,
            "gap": {"claim": revision.claim, "rationale": revision.rationale, "question": revision.question},
            "quotes": [{"id": quote.quote, "study": labels[ref.study_id], "title": brief.titles.get(ref.study_id),
                        "source_study": quote.source_study, "field": ref.field, "evidence_tier": ref.tier,
                        "location": ref.location, "quote": _cut(ref, quote_characters)[0],
                        "quote_truncated": _cut(ref, quote_characters)[1]}
                       for quote, ref in quoted],
            "reviewer_note": judgement.decision.decision.reason})
    return {"items": payload}


def adjudication_labels(items: list[tuple[Judgement, list]], *, round_number: int, stage: str, document: str,
                        operation: str) -> CallLabels:
    """EV-T13: the call's label map: per item, its `S<n>` -> study and `Q<n>` -> evidence."""
    labelled = {}
    for number, (judgement, quoted) in enumerate(items, 1):
        labels = _item_labels(quoted)
        versions = {}
        for quote, ref in quoted:
            versions.setdefault(ref.study_id, []).append(ref.version_id)
        labelled[str(number)] = LabelledItem(
            revision_id=judgement.revision.id,
            studies={label: LabelledStudy(study_id=study, version_ids=tuple(dict.fromkeys(versions[study])))
                     for study, label in labels.items()},
            quotes={quote.quote: LabelledEvidence(study_id=quote.study_id, version_ids=(ref.version_id,),
                                                  evidence_ids=quote.evidence_ids) for quote, ref in quoted})
    return CallLabels(call="adjudicator", round_number=round_number, stage=stage, document=document,
                      operation=operation, revisions={key: item.revision_id for key, item in labelled.items()},
                      items=labelled)


def evidence_key(revision_id: str, shown: list[dict]) -> str:
    """EV-T13 consistency identity: the revision (its claim, rationale and question) and the quotes as shown,
    sorted and de-duplicated, without the side they were cited for. `shown` holds payload quotes plus their
    `study_id`."""
    fields = ("study_id", "field", "evidence_tier", "location", "source_study", "quote", "quote_truncated")
    quotes = sorted({tuple(str(item.get(name)) for name in fields) for item in shown})
    return stable_key("adjudication-evidence", revision_id, *("\x1f".join(quote) for quote in quotes))


def signature(record) -> tuple:
    """The verdict an assessment gives, for the consistency rule: status, strength and whether the form
    states a gap."""
    return (record.gap_status, record.strength, record.gap_form in GAP_FORMS)


# --- verdict rules (deterministic) ---------------------------------------------------------------------

def verdict(proposed: str, reply: AdjudicationItemReply, quotes: list[AdjudicatedQuote]) -> tuple[bool, tuple]:
    """EV-O: whether the proposed reject or retain stands, and the codes of every rule it fails. Under
    `ev-t13` a v3 reply also passes the gap-form rules (retain only; rejects are unchanged)."""
    side = "conflicting" if proposed == "reject" else "supporting"
    assessed = {item.id: item for item in reply.quotes}
    decisive = [quote for quote in quotes if quote.side == side]
    direct = [quote for quote in decisive if assessed.get(quote.quote) is not None
              and assessed[quote.quote].relevance == "direct"]
    grounded = [quote for quote in direct if assessed[quote.quote].scope == "same"]
    wanted = "contradicted" if proposed == "reject" else "confirmed"
    codes = []
    if reply.gap_status != wanted:
        codes.append("evidence_does_not_contradict" if proposed == "reject" else "evidence_does_not_confirm")
    if reply.strength != "entails":
        codes.append("exceeds_evidence")
    if not direct:
        codes.append("irrelevant_evidence")
    elif not grounded:
        codes.append("scope_mismatch")
    if reply.note_stance not in {wanted, "mixed"}:          # the note contradicts the decision (T12-19)
        codes.append("critic_reason_contradicts")
    if (proposed == "reject" and decisive and all(quote.source_study for quote in (grounded or decisive))
            and not reply.extraction_error):
        codes.append("self_source_only")
    if proposed == "retain" and hasattr(reply, "gap_form"):                  # EV-T13 (v3)
        if reply.gap_form == "reported_finding":
            codes.append("not_a_gap_statement")
        elif reply.gap_form == "unclear":
            codes.append("gap_form_unclear")
        elif reply.gap_form == "missing_evaluation" and not reply.stated_absence:
            codes.append("absence_not_stated")
        elif reply.gap_form == "conflict" and len({quote.study_id for quote in grounded}) < 2:
            codes.append("conflict_not_shown")
    return not codes, tuple(codes)


def _failed(judgement: Judgement, codes: Iterable[str], explanation: str, queries=()) -> Judgement:
    """Fail closed: the gap stays open as `uncertain`, with the cited IDs kept for the audit."""
    old = judgement.decision
    decision = old.decision
    reason = f"Not upheld by the evidence adjudicator ({', '.join(codes)}). {explanation}".strip()[:1200]
    new = CriticDecision(
        decision=Decision(revision_id=decision.revision_id, corpus_id=decision.corpus_id, outcome="uncertain",
                          supporting_ids=decision.supporting_ids, conflicting_ids=decision.conflicting_ids,
                          reason=reason),
        gap_id=old.gap_id, round_number=old.round_number, stage=old.stage, evidence_tier=None,
        reason_codes=(*old.reason_codes, "adjudication_failed", *codes), stops_search=False)
    return replace(judgement, decision=new, queries=tuple(queries))


def _upheld(judgement: Judgement) -> Judgement:
    old = judgement.decision
    codes = (*old.reason_codes, "adjudicated")
    retention = None
    if old.decision.outcome == "retain":
        codes = (*codes, "counter_search_bounded")
        retention = "verified" if old.evidence_tier == "verified" else "provisional"
    return replace(judgement, decision=old.model_copy(update={"reason_codes": codes, "retention": retention}))


# --- the call ------------------------------------------------------------------------------------------

def adjudicate(repo: AcquisitionRepository, model: StrategyModel, settings: StrategySettings, critic: CriticRound,
               *, data: ComparisonInput, chains: Mapping[str, Iterable[str]], max_calls: int,
               counter_query=None, snapshot_id: str, rules: str = CURRENT_RULES,
               history: Iterable[Adjudication] = ()) -> CriticRound:
    """Adjudicate every reject and retain of `critic` in one batched call (at most `max_calls` dispatches;
    a settled call replays with zero). `chains` maps a revision ID to the evidence IDs of its gap's
    revision chain (its source studies). `counter_query(revision)` gives the counter query of a plan
    reject that is not upheld, so the gap is still searched in this round. `rules` is the run's rule set;
    `history` holds this run's earlier adjudications (the consistency rule, `ev-t13`)."""
    rule_set = RULE_SETS[rules]
    targets = [index for index, item in enumerate(critic.judgements)
               if item.decision.decision.outcome in ADJUDICATED]
    if not targets:
        return critic
    if critic.brief is None:
        raise ValueError("an adjudicated critic round needs the brief it was judged on")
    studies = evidence_studies(data)
    items = []
    for index in targets:
        judgement = critic.judgements[index]
        source = {studies[evidence] for evidence in chains.get(judgement.revision.id, ()) if evidence in studies}
        items.append((judgement, _quotes(judgement, critic.brief, source)))

    payload = None
    for limit in QUOTE_STEPS:                            # the longest cut that fits; else context_limit
        payload = adjudication_payload(items, critic.brief, limit)
        size = model.input_size(build_payload(settings, rule_set.instruction, payload, rule_set.schema))
        if size + settings.output_tokens <= settings.context_tokens:
            break
    document = f"@verification:adjudicate:{critic.stage}:r{critic.round_number}"
    # The operation key `structured_call` gives this call (its call record).
    operation = f"{PHASE}:" + stable_key(str(build_payload(settings, rule_set.instruction, payload, rule_set.schema)))
    outcome = structured_call(repo, model, settings, strategy=STRATEGY, document=document, phase=PHASE,
                              revision=REVISION, instruction=rule_set.instruction, evidence=payload,
                              schema=rule_set.schema, evidence_ids=(snapshot_id,),
                              attempts=max(0, min(1 + settings.retries, max_calls)))
    replies = {}
    if outcome.reply is not None:
        for item in outcome.reply.items:
            replies.setdefault(item.number, item)
    error = None if outcome.reply is not None else (outcome.error or "adjudicator_unavailable")

    judgements = list(critic.judgements)
    earlier = [item for item in history if rule_set.consistency and item.rules == rule_set.name
               and item.evidence_key is not None and item.gap_status is not None]
    records = []
    for number, (index, (judgement, quoted)) in enumerate(zip(targets, items), 1):
        proposed = judgement.decision.decision.outcome
        reply = replies.get(number)
        quotes = [quote for quote, _ in quoted]
        key = None
        if rule_set.gap_form:
            shown = [{**entry, "study_id": ref.study_id}
                     for entry, (_, ref) in zip(payload["items"][number - 1]["quotes"], quoted)]
            key = evidence_key(judgement.revision.id, shown)
        clash = None
        if reply is not None:
            assessed = {item.id: item for item in reply.quotes}
            quotes = [quote.model_copy(update={"relevance": assessed[quote.quote].relevance,
                                               "scope": assessed[quote.quote].scope})
                      if quote.quote in assessed else quote for quote in quotes]
            upheld, codes = verdict(proposed, reply, quotes)
            clash = next((item for item in earlier if item.evidence_key == key
                          and signature(item) != signature(reply)), None)
            if clash is not None:                     # EV-T13: identical evidence, incompatible verdict
                upheld, codes = False, (*codes, "adjudication_inconsistent")
        else:
            upheld = False
            codes = ("adjudication_unavailable", error) if error else ("adjudication_missing_item",)
        queries = ()
        if upheld:
            judgements[index] = _upheld(judgement)
        else:
            if critic.stage == "plan" and counter_query is not None:
                queries = (counter_query(judgement.revision),)
            explanation = reply.reason if reply is not None else f"No adjudication ({error or 'missing item'})."
            judgements[index] = _failed(judgement, codes, explanation, queries)
        v3 = {}
        if rule_set.gap_form:
            v3 = dict(rules=rule_set.name, evidence_key=key,
                      gap_form=reply.gap_form if reply else None,
                      stated_absence=reply.stated_absence if reply else None,
                      inconsistent_with=f"r{clash.round_number}:{clash.stage}" if clash is not None else None)
        records.append(Adjudication(
            gap_id=judgement.decision.gap_id, revision_id=judgement.revision.id, round_number=critic.round_number,
            stage=critic.stage, proposed=proposed, upheld=upheld, reason_codes=judgements[index].decision.reason_codes,
            retention=judgements[index].decision.retention, quotes=tuple(quotes),
            gap_status=reply.gap_status if reply else None, strength=reply.strength if reply else None,
            extraction_error=reply.extraction_error if reply else None,
            note_stance=reply.note_stance if reply else None, reason=reply.reason if reply else None,
            error=error, **v3))
        if rule_set.consistency and reply is not None:
            earlier.append(records[-1])
    labels = critic.labels
    if rule_set.labels:
        labels = (*labels, adjudication_labels(items, round_number=critic.round_number, stage=critic.stage,
                                                document=document, operation=operation))
    return replace(critic, judgements=tuple(judgements), adjudications=tuple(records),
                   proposed=tuple(critic.judgements[index].decision for index in targets),
                   adjudication_calls=outcome.calls, adjudication_error=error, labels=labels)
