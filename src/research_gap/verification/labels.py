"""Brief-local labels in Engine 4 and Engine 5 text, and how to resolve them (EV-T13).

Model-written text can name studies and evidence by labels that exist only inside one request. They mean
different things in different places, so a reader (the future dashboard, an audit) must resolve a label
through the namespace of the text it appears in, never by guessing:

| Text | Label | Namespace | Resolved through |
| --- | --- | --- | --- |
| Engine 4 starting revision (rationale) | `S<n>` | `engine4_signal` | `GapDiscoveryResult.signals` (`signal_id`) |
| Engine 5 critic text: refined revision, critic decision reason | `S<n>` | `critic_study` | the critic call's `CallLabels.studies` |
| the same | `E<n>` | `critic_evidence` | the critic call's `CallLabels.evidence` |
| Adjudication `reason` | `S<n>` | `adjudicator_study` | the adjudicator call's `CallLabels.items[number].studies` |
| the same | `Q<n>` | `adjudicator_quote` | the adjudicator call's `CallLabels.items[number].quotes` |

The maps are stored with the round entries of runs under rule set `ev-t13` and carried in
`RoundOutcome.labels`. A run recorded earlier has none: its labels are reported `unresolved`
(`no_label_map`), never reconstructed. Since EV-T13, a new claim or research question never contains a
critic label (EV-H rule 6); rationales and reasons may, and resolve through these maps.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from ..gaps.contracts import GapSignal
from .contracts import CallLabels, VerificationResult

TOKEN = re.compile(r"(?<![\w-])([SEQ])([1-9]\d{0,2})(?![\w-])")
Namespace = Literal["engine4_signal", "critic_study", "critic_evidence", "adjudicator_study", "adjudicator_quote"]


@dataclass(frozen=True)
class LabelReference:
    label: str
    namespace: Namespace
    status: Literal["resolved", "unresolved"]
    study_ids: tuple[str, ...] = ()
    version_ids: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    reason: str | None = None          # why unresolved: no_label_map, unknown_label


def _tokens(text: str, letters: str) -> list[str]:
    return list(dict.fromkeys(match.group(0) for match in TOKEN.finditer(text or "") if match.group(1) in letters))


def _missing(label: str, namespace: Namespace, reason: str) -> LabelReference:
    return LabelReference(label, namespace, "unresolved", reason=reason)


def resolve_engine4(text: str, signals: Iterable[GapSignal]) -> list[LabelReference]:
    """`S<n>` in Engine 4 text is a signal ID: its basis studies and evidence."""
    known = {signal.signal_id: signal for signal in signals}
    found = []
    for label in _tokens(text, "S"):
        signal = known.get(label)
        found.append(_missing(label, "engine4_signal", "unknown_label") if signal is None else LabelReference(
            label, "engine4_signal", "resolved", study_ids=signal.basis_study_ids, evidence_ids=signal.evidence_ids))
    return found


def resolve_critic(text: str, labels: CallLabels | None) -> list[LabelReference]:
    """`S<n>` and `E<n>` in the text of one critic call."""
    found = []
    for label in _tokens(text, "SE"):
        namespace: Namespace = "critic_study" if label[0] == "S" else "critic_evidence"
        if labels is None:
            found.append(_missing(label, namespace, "no_label_map"))
            continue
        if label[0] == "S":
            study = labels.studies.get(label)
            found.append(_missing(label, namespace, "unknown_label") if study is None else LabelReference(
                label, namespace, "resolved", study_ids=(study.study_id,), version_ids=study.version_ids))
        else:
            evidence = labels.evidence.get(label)
            found.append(_missing(label, namespace, "unknown_label") if evidence is None else LabelReference(
                label, namespace, "resolved", study_ids=(evidence.study_id,), version_ids=evidence.version_ids,
                evidence_ids=evidence.evidence_ids))
    return found


def resolve_adjudication(text: str, labels: CallLabels | None, number: int) -> list[LabelReference]:
    """`S<n>` and `Q<n>` in the reason of item `number` of one adjudicator call."""
    item = labels.items.get(str(number)) if labels is not None else None
    found = []
    for label in _tokens(text, "SQ"):
        namespace: Namespace = "adjudicator_study" if label[0] == "S" else "adjudicator_quote"
        if item is None:
            found.append(_missing(label, namespace, "no_label_map" if labels is None else "unknown_label"))
            continue
        entry = (item.studies if label[0] == "S" else item.quotes).get(label)
        if entry is None:
            found.append(_missing(label, namespace, "unknown_label"))
        else:
            found.append(LabelReference(label, namespace, "resolved", study_ids=(entry.study_id,),
                                        version_ids=entry.version_ids,
                                        evidence_ids=getattr(entry, "evidence_ids", ())))
    return found


def call_map(result: VerificationResult, round_number: int, stage: str, call: str) -> CallLabels | None:
    """The stored label map of one call of a result (None for a run recorded before EV-T13)."""
    for outcome in result.rounds:
        if outcome.round_number == round_number:
            return next((item for item in outcome.labels if item.stage == stage and item.call == call), None)
    return None


def revision_source(result: VerificationResult, revision_id: str) -> tuple[str, int | None, str | None]:
    """Who wrote a revision's text: ("engine4", None, None) for a starting revision, else ("critic", round,
    stage) of the critic call whose `refine` created it. Use it to pick the namespace of its labels."""
    revision = next(item for item in result.revisions if item.id == revision_id)
    if revision.previous_revision_id is None:
        return "engine4", None, None
    for decision in result.decisions:
        if decision.decision.revision_id == revision.previous_revision_id and decision.decision.outcome == "refine":
            return "critic", decision.round_number, decision.stage
    return "critic", None, None
