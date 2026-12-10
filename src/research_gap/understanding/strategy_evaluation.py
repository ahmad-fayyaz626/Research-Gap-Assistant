"""Score independently adjudicated extraction results on the same paper reference."""

from typing import Literal

from pydantic import Field

from ..contracts import Contract, Text
from .contracts import FIELDS, ResearchField
from .strategy_contracts import StrategyProfile


class ReferenceClaim(Contract):
    id: Text
    indexed_text_available: bool


class FieldReference(Contract):
    field: ResearchField
    claims: tuple[ReferenceClaim, ...] = ()
    unknown: Literal["unreported", "insufficient_evidence"] | None = None


class ClaimReview(Contract):
    claim_id: Text
    verdict: Literal["supported", "unsupported", "contradicted", "unresolved"]
    reference_ids: tuple[Text, ...] = ()
    correct_citations: int = Field(ge=0)
    citations_support_claim: bool


def score_paper(result: StrategyProfile, references: tuple[FieldReference, ...],
                reviews: tuple[ClaimReview, ...]) -> dict:
    """Return counts with denominators so aggregation does not hide partial results."""
    by_field = {reference.field: reference for reference in references}
    by_claim = {review.claim_id: review for review in reviews}
    if (len(references) != len(FIELDS) or set(by_field) != set(FIELDS)
            or len(by_claim) != len(reviews) or set(by_claim) != {claim.id for claim in result.claims}):
        raise ValueError("supply one field reference and one blind review per proposed claim")
    fields = {}
    for field in FIELDS:
        reference = by_field[field]
        expected = {item.id for item in reference.claims}
        available = {item.id for item in reference.claims if item.indexed_text_available}
        proposed = [claim for claim in result.claims if claim.field == field]
        published = [claim for claim in proposed if claim.verdict == "supported" and not claim.possible_conflicts]
        recovered = set()
        unsupported_proposals = unsupported_publications = unresolved = valid_citations = citations = support = 0
        for claim in proposed:
            review = by_claim[claim.id]
            resolved = {pid for observation in claim.observations for pid in observation.resolved_ids}
            supplied = {pid for observation in claim.observations for pid in observation.evidence_ids}
            if not set(review.reference_ids) <= expected or review.correct_citations > len(resolved):
                raise ValueError("review is outside its field or citation inventory")
            wrong = review.verdict in {"unsupported", "contradicted"}
            unsupported_proposals += wrong
            unresolved += review.verdict == "unresolved"
            valid_citations += review.correct_citations
            citations += len(supplied)
            support += review.citations_support_claim
            if claim in published:
                unsupported_publications += wrong
                if review.verdict == "supported" and review.citations_support_claim:
                    recovered.update(review.reference_ids)
        status = result.profile.fields[field].extraction.status
        correct = (recovered == expected and unsupported_publications == 0
                   and all(by_claim[claim.id].verdict == "supported" and
                           by_claim[claim.id].citations_support_claim for claim in published))
        if not expected:
            correct = correct and not published and status == reference.unknown
        fields[field] = {
            "correct": correct, "decided": status != "insufficient_evidence", "expected_claims": len(expected),
            "recovered_claims": len(recovered), "available_claims": len(available),
            "recovered_available_claims": len(recovered & available), "proposed_claims": len(proposed),
            "published_claims": len(published), "unsupported_proposals": unsupported_proposals,
            "unsupported_publications": unsupported_publications, "unresolved_reviews": unresolved,
            "citations": citations, "correct_citations": valid_citations, "claims_with_supportive_citations": support,
        }
    return fields
