"""Requests, proposed claims, and checked results for paper analysis."""

from typing import Literal, Protocol

from pydantic import Field, model_validator

from ..contracts import Contract, Extraction, Passage, SourceDocument, Text


ResearchField = Literal["problem", "methods", "datasets", "metrics", "findings", "limitations"]
FIELDS: tuple[ResearchField, ...] = ("problem", "methods", "datasets", "metrics", "findings", "limitations")


FieldStatus = Literal["stated", "not_stated_in_abstract", "source_limited",
                      "not_found_in_full_text", "rejected_by_verifier"]
EvidenceLevel = Literal["none", "abstract", "full_text", "verified"]


class FieldEvidence(Contract):
    status: FieldStatus
    evidence_level: EvidenceLevel
    reason: str | None = None
    support_verdict: Literal["fully_supported", "partially_supported"] | None = None


class PrincipalResult(FieldEvidence):
    kind: Literal["quantitative", "qualitative", "none"]

    @model_validator(mode="before")
    @classmethod
    def classify_result(cls, raw):
        if not isinstance(raw, dict):
            return raw
        if not raw.get("value"):
            kind = "none"
        else:
            magnitude = raw.get("magnitude") or ""
            kind = "quantitative" if any(char.isdecimal() for char in magnitude) else "qualitative"
        return {**raw, "kind": kind}

    value: str | None = None
    comparator: str | None = None
    metric: str | None = None
    magnitude: str | None = None
    quote: str | None = None
    evidence_ids: tuple[str, ...] = ()


class AnalysisLimits(Contract):
    model_calls: int = Field(ge=0)
    token_budget: int = Field(ge=0)
    tokens_per_call: int = Field(ge=1)
    seconds: float = Field(gt=0, allow_inf_nan=False)
    initial_passages: int = Field(default=5, ge=1, le=5)
    expanded_passages: int = Field(default=5, ge=1, le=5)


class ClaimProposal(Contract):
    value: Text = Field(max_length=600)
    status: Literal["supported", "explicit_negative"] = "supported"
    evidence_ids: tuple[Text, ...] = Field(min_length=1, max_length=5)


class ModelReply(Contract):
    claim: ClaimProposal | None = None
    tokens: int | None = Field(default=None, ge=0)
    estimated_cost: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class ExtractionModel(Protocol):
    identity: str

    def propose(self, field: ResearchField, passages: tuple[Passage, ...], *,
                timeout: float, max_tokens: int) -> ModelReply: ...


class ClaimSupport(Protocol):
    identity: str

    def supports(self, field: ResearchField, claim: ClaimProposal, evidence: tuple[Passage, ...]) -> bool: ...


class CheckedField(Contract):
    extraction: Extraction
    diagnostics: tuple[str, ...] = ()
    expanded: bool = False
    evidence: FieldEvidence | None = None


class PaperProfile(Contract):
    session_id: Text
    job_id: Text
    study_id: Text
    version_id: Text
    document_id: Text
    corpus_id: Text
    model: Text
    support_checker: Text
    configuration: Text
    availability: Literal["full_text", "abstract_only", "metadata_only"]
    parsing: Literal["parsed", "partial", "failed", "not_attempted"]
    evidence_source: Literal["full_text", "partial_full_text", "abstract", "none"]
    evidence_level: EvidenceLevel
    status: Literal["complete", "partial", "unavailable"]
    fields: dict[ResearchField, CheckedField]
    source_reason: str | None = None
    representation_id: str | None = None
    unevaluated_pages: tuple[int, ...] = ()

    principal_result: PrincipalResult = Field(default_factory=lambda: PrincipalResult(
        status="source_limited", evidence_level="none", reason="principal_result_not_recorded"))

    @model_validator(mode="before")
    @classmethod
    def label_legacy_fields(cls, data):
        if not isinstance(data, dict):
            return data
        fields = {}
        for name, raw in data.get("fields", {}).items():
            field = raw if isinstance(raw, CheckedField) else CheckedField.model_validate(raw)
            if field.evidence is None:
                status = field.extraction.status
                if status in {"supported", "explicit_negative"}:
                    evidence = FieldEvidence(status="stated", evidence_level="verified")
                elif status == "unreported":
                    abstract = data.get("evidence_source") == "abstract"
                    evidence = FieldEvidence(status="not_stated_in_abstract" if abstract else "not_found_in_full_text",
                                             evidence_level="abstract" if abstract else "full_text", reason="unreported_in_examined_source")
                else:
                    rejected = "claim_not_supported" in field.diagnostics
                    evidence = FieldEvidence(status="rejected_by_verifier" if rejected else "source_limited",
                                             evidence_level="none", reason=next(iter(field.diagnostics), "insufficient_evidence"))
                field = field.model_copy(update={"evidence": evidence})
            fields[name] = field
        return {**data, "fields": fields}


def checked_evidence_level(source: str, has_verified_claim: bool) -> EvidenceLevel:
    if has_verified_claim:
        return "verified"
    return {"partial_full_text": "full_text", "full_text": "full_text", "abstract": "abstract"}.get(source, "none")


def load_saved_paper_profile(data: dict) -> PaperProfile:
    """Read older SQLite payloads through an explicit compatibility boundary."""
    data = dict(data)
    if "evidence_level" not in data:
        data["evidence_level"] = checked_evidence_level(
            data["evidence_source"], any(item["extraction"]["status"] in {"supported", "explicit_negative"}
                                         for item in data["fields"].values()))
    for item in [*(field.get("evidence") for field in data["fields"].values()), data.get("principal_result")]:
        if item and item.get("evidence_level") is None:
            item["evidence_level"] = "none"
    return PaperProfile.model_validate(data)


class AnalysisUsage(Contract):
    calls: int
    tokens_reported: int
    tokens_charged: int
    unresolved_calls: int
    estimated_cost: float | None = None
    seconds: float


def evidence_source(document: SourceDocument) -> Literal["full_text", "partial_full_text", "abstract", "none"]:
    if document.parsing == "partial":
        return "partial_full_text"
    if document.parsing == "parsed":
        return "full_text"
    return "abstract" if document.abstract else "none"

GapClaimKind = Literal["hypothesis", "scoped_absence", "universal_absence"]
GapEvidenceStrength = Literal["tentative", "verified_basis"]


def validate_gap_evidence(fields: tuple[FieldEvidence, ...], *, kind: GapClaimKind,
                          explicit_negative: CheckedField | None = None) -> GapEvidenceStrength:
    """Guard the Engine 3 handoff before evidence is used to support a gap."""
    if kind not in {"hypothesis", "scoped_absence", "universal_absence"}:
        raise ValueError("unknown gap claim kind")
    if not fields or any(item.status != "stated" or item.evidence_level == "none"
                         or item.support_verdict == "partially_supported" for item in fields):
        raise ValueError("gap evidence must come from stated fields")
    if kind == "universal_absence":
        raise ValueError("paper fields cannot establish universal absence")
    if kind == "scoped_absence":
        if (explicit_negative is None or explicit_negative.extraction.status != "explicit_negative"
                or explicit_negative.evidence not in fields
                or explicit_negative.evidence.evidence_level != "verified"
                or explicit_negative.evidence.support_verdict != "fully_supported"):
            raise ValueError("scoped absence requires a verified explicit negative")
    return ("verified_basis" if all(item.evidence_level == "verified"
                                    and item.support_verdict == "fully_supported" for item in fields) else "tentative")
