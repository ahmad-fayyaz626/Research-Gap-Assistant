"""Pack deduplicated claims and require a scoped verdict for each one."""

from .strategy_contracts import SupportBatchReply
from .strategy_model import build_payload


def verification_payload(settings, claims):
    passages = {part.id: part for claim in claims for part in claim.citations}
    return build_payload(
        settings,
        "Check each claim independently against only its allowed evidence. Preserve polarity, qualifiers, "
        "and attribution. Return exactly one verdict per claim ID. For supported or contradicted, cite "
        "the evidence IDs establishing that verdict. Use insufficient if the evidence does not establish it.",
        {"claims": [{"id": claim.id, "field": claim.field,
                     "assertion": claim.assertion.model_dump(mode="json", exclude={"evidence_ids"}),
                     "allowed_evidence_ids": [part.id for part in claim.citations]} for claim in claims],
         "evidence": [{"id": part.id, "text": part.quote} for part in passages.values()]},
        SupportBatchReply,
    )


def validate_assessments(reply, claims):
    allowed = {claim.id: {part.id for part in claim.citations} for claim in claims}
    seen = set()
    for result in reply.assessments:
        ids = set(result.evidence_ids)
        if (result.claim_id not in allowed or result.claim_id in seen
                or ids - allowed[result.claim_id]
                or (result.verdict in {"supported", "contradicted"} and not ids)):
            raise ValueError("batch verdict has an invalid claim or citation")
        seen.add(result.claim_id)
    if seen != set(allowed):
        raise ValueError("batch verdict is missing a claim")


def verification_batches(settings, model, claims):
    batch = ()
    for claim in claims:
        if not claim.citations:
            continue
        candidate = (*batch, claim)
        if batch and (len(candidate) > settings.verification_batch_size
                      or model.input_size(verification_payload(settings, candidate))
                      + settings.output_tokens > settings.context_tokens):
            yield batch
            batch = ()
        batch = (*batch, claim)
    if batch:
        yield batch
