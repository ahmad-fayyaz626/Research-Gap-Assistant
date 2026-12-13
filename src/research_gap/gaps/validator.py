"""Deterministic validation of the reasoner's decision (DF-06).

Every alias must resolve to evidence of the named study. A *not novel* verdict needs one
counterexample matching the idea's purpose, mechanism and evaluation. A gap statement must stay
scoped to the examined studies. Anything that fails is recorded with its reason and never used.
"""

import re
from dataclasses import dataclass, field

from .wording import incomplete
from .contracts import (FACETS, Candidate, Counterexample, DecisionBrief, DecisionReply, EvidenceRef,
                        VerificationCheck)

# Wording that asserts absence beyond the examined studies (worldwide novelty).
UNIVERSAL_WORDING = re.compile(
    r"\b(no (prior|previous|existing|other) (work|research|study|studies|paper|papers)"
    r"|no (one|research|study|studies|work) (has|have)"
    r"|(has|have) never been|never been (studied|explored|investigated|addressed|done)"
    r"|first (ever|to)|in the (entire |whole )?literature|worldwide|anywhere)\b", re.IGNORECASE)


@dataclass
class Draft:
    verdict: str
    counterexample: Counterexample | None = None
    candidates: list[Candidate] = field(default_factory=list)
    checks: list[VerificationCheck] = field(default_factory=list)
    rationale: str = ""
    rejected: list[str] = field(default_factory=list)


def scope_note(brief: DecisionBrief) -> str:
    return (f"Scoped to the {len(brief.titles)} screened studies of this job. Unscreened studies and the wider "
            "literature were not examined.")


def _resolve(brief: DecisionBrief, aliases, study_id: str | None, rejected: list[str], context: str):
    refs: list[EvidenceRef] = []
    for alias in dict.fromkeys(aliases):
        ref = brief.ref(alias)
        if ref is None:
            rejected.append(f"{context}:unknown_evidence:{alias}")
            return None
        if study_id is not None and ref.study_id != study_id:
            rejected.append(f"{context}:evidence_of_another_study:{alias}")
            return None
        refs.append(ref)
    return refs


def _version(brief: DecisionBrief, study_id: str, field_name: str) -> str | None:
    """The version a check reads: the version of the study's evidence in that field, else any."""
    same = [item for item in brief.evidence if item.study_id == study_id]
    preferred = [item for item in same if item.field == field_name] or same
    return preferred[0].version_id if preferred else None


def _check(brief, reply_check, purpose, allowed, rejected, context, index=None) -> VerificationCheck | None:
    if reply_check is None:
        return None
    if reply_check.study_id not in allowed:
        rejected.append(f"{context}:check_on_uncited_study:{reply_check.study_id}")
        return None
    return VerificationCheck(study_id=reply_check.study_id, version_id=_version(brief, reply_check.study_id,
                                                                                 reply_check.field),
                             field=reply_check.field, question=reply_check.question, purpose=purpose,
                             candidate_index=index)


def validate_reply(reply: DecisionReply, brief: DecisionBrief) -> Draft:
    draft = Draft(verdict="insufficient_evidence", rationale=reply.rationale)
    rejected = draft.rejected
    if reply.verdict == "not_novel":
        if reply.candidates:
            rejected.append("not_novel:candidates_ignored")
        item = reply.counterexample
        if item is None:
            rejected.append("not_novel:no_counterexample")
            return draft
        if item.study_id not in brief.titles:
            rejected.append(f"counterexample:study_not_examined:{item.study_id}")
            return draft
        if set(item.matched_facets) != set(FACETS):
            missing = sorted(set(FACETS) - set(item.matched_facets))
            rejected.append("counterexample:facets_not_all_matched:" + ",".join(missing))
            return draft
        refs = _resolve(brief, item.evidence, item.study_id, rejected, "counterexample")
        if not refs:
            return draft
        check = _check(brief, item.check, "counterexample", {item.study_id}, rejected, "counterexample")
        draft.counterexample = Counterexample(
            study_id=item.study_id, title=brief.titles.get(item.study_id), matched_facets=FACETS,
            explanation=item.explanation, evidence=tuple(refs),
            tier="verified" if all(ref.tier == "verified" for ref in refs) else "abstract")
        draft.checks = [check] if check else []
        draft.verdict = "not_novel"
        return draft
    if reply.counterexample is not None:
        rejected.append(f"{reply.verdict}:counterexample_ignored")
    if reply.verdict != "gap_candidates":
        if reply.candidates:
            rejected.append("insufficient_evidence:candidates_ignored")
        return draft
    note = scope_note(brief)
    for number, item in enumerate(reply.candidates):
        context = f"candidate{number + 1}"
        if brief.readable_versions is not None and (incomplete(item.statement) or incomplete(item.research_question)):
            rejected.append(f"{context}:incomplete_statement")
            continue
        if UNIVERSAL_WORDING.search(item.statement):
            rejected.append(f"{context}:universal_absence_wording")
            continue
        refs = _resolve(brief, item.evidence, None, rejected, context)
        if not refs:
            continue
        attribution = item.attribution
        if attribution == "author_reported" and not any(ref.field == "limitations" for ref in refs):
            rejected.append(f"{context}:attribution_downgraded:no_cited_limitation")
            attribution = "analyst_inference"
        index = len(draft.candidates)
        studies = {ref.study_id for ref in refs}
        for reply_check in item.checks:
            check = _check(brief, reply_check, "candidate", studies, rejected, context, index)
            if check:
                draft.checks.append(check)
        draft.candidates.append(Candidate(statement=item.statement, research_question=item.research_question,
                                          attribution=attribution, evidence=tuple(refs), scope_note=note))
    if draft.candidates:
        draft.verdict = "gap_candidates"
    return draft
