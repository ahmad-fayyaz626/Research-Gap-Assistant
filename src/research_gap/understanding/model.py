"""Deterministic mock adapters for explicitly labeled offline evidence."""

from pydantic import Field

from ..acquisition.repository import stable_key
from ..contracts import Contract, Passage, Text
from .contracts import ClaimProposal, ModelReply, ResearchField


class FixtureFact(Contract):
    field: ResearchField
    value: Text = Field(max_length=600)
    source_text: Text
    negative: bool = False


class OfflineFixture(Contract):
    proposals: tuple[FixtureFact, ...]
    supported: tuple[FixtureFact, ...]


class FixtureModel:
    def __init__(self, fixture: OfflineFixture):
        self.proposals = fixture.proposals
        self.identity = "fixture:" + stable_key(fixture.model_dump_json())

    def propose(self, field: ResearchField, passages: tuple[Passage, ...], *,
                timeout: float, max_tokens: int) -> ModelReply:
        for expected in self.proposals:
            if expected.field != field:
                continue
            for passage in passages:
                if expected.source_text in passage.quote:
                    return ModelReply(tokens=0, claim=ClaimProposal(
                        value=expected.value, evidence_ids=(passage.id,),
                        status="explicit_negative" if expected.negative else "supported",
                    ))
        return ModelReply(tokens=0)


class FixtureSupport:
    def __init__(self, fixture: OfflineFixture):
        self.supported = fixture.supported
        self.identity = "labeled-evidence:" + stable_key(fixture.model_dump_json())

    def supports(self, field: ResearchField, claim: ClaimProposal, evidence: tuple[Passage, ...]) -> bool:
        # This checker uses independent offline labels. A matching quotation alone
        # cannot establish that an arbitrary claim follows from that quotation.
        return any(expected.field == field and expected.value == claim.value
                   and expected.negative == (claim.status == "explicit_negative")
                   and all(expected.source_text in passage.quote for passage in evidence)
                   for expected in self.supported)
