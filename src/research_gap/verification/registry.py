"""Critic study registry (EV-T04).

Studies found by the critic search are stored per round under `@critic_studies / round:<r>` in the
Engine 5 ledger. `understanding.preliminary.job_studies` reads them back after the discovery shortlist, so
that screening spans, on-demand reading and the Engine 3 adapter see them. Nothing here calls a model.
"""

from ..acquisition.repository import AcquisitionRepository
from ..discovery.contracts import RankedStudy
from ..understanding.preliminary import CRITIC_STUDIES, _shortlist, critic_studies, job_studies
from .store import VerificationLedger

__all__ = ["CRITIC_STUDIES", "critic_studies", "job_studies", "entry", "register"]


def entry(repo: AcquisitionRepository, round_number: int, studies: tuple[RankedStudy, ...]):
    """The ledger entry that registers one round's studies, for a caller's `put_many` (write-ahead with the
    selection). Raises when a study ID is already on the shortlist or registered by another round."""
    if round_number < 1:
        raise ValueError("critic rounds start at 1")
    ids = [study.id for study in studies]
    if len(set(ids)) != len(ids):
        raise ValueError("a critic round registers a study twice")
    taken = {study.id for study in _shortlist(repo).selected}
    if taken & set(ids):
        raise ValueError(f"a critic study is already on the shortlist: {sorted(taken & set(ids))}")
    operation = f"round:{round_number}"
    earlier = {study.id for study in critic_studies(repo, before=round_number)}
    if earlier & set(ids):
        raise ValueError(f"a critic study is already registered by an earlier round: {sorted(earlier & set(ids))}")
    for study in studies:
        if study.scored_version_id not in {record.version_id for record in study.versions}:
            raise ValueError("a scored version is absent from its study")
    payload = [study.model_dump(mode="json") for study in sorted(studies, key=lambda item: (item.rank, item.id))]
    return CRITIC_STUDIES, operation, payload


def register(repo: AcquisitionRepository, round_number: int, studies: tuple[RankedStudy, ...],
             ledger: VerificationLedger) -> tuple[RankedStudy, ...]:
    """Register one round's studies (idempotent: a replay returns the first stored list)."""
    if ledger.scope != repo.scope:
        raise ValueError("the ledger belongs to another session or job")
    stored = ledger.put(*entry(repo, round_number, studies))
    return tuple(RankedStudy.model_validate(item) for item in stored)
