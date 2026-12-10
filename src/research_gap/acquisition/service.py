"""Turn a ranked discovery shortlist into durable, versioned source documents."""

import json
from math import isfinite
import os
import re
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time

from ..contracts import PaperVersion, ProviderReference, SourceDocument
from ..discovery.contracts import DiscoveryResult, RankedStudy, Record
from ..jobs.worker import worker_slot
from .contracts import AcquisitionBatchResult, AcquisitionConfig, AcquisitionOutcome
from .fetcher import FetchError, PdfFetcher
from .parser import ParseError
from .processing import process_pdf
from .repository import AcquisitionRepository, stable_key


def _pdf_locations(record: Record) -> tuple[str, ...]:
    # Only arXiv's own versioned PDF route can be reconstructed from legacy rows.
    if record.source == "arxiv" and re.fullmatch(r"(?:[\w.-]+/)?\d+(?:\.\d+)?v\d+", record.work_id):
        return (f"https://arxiv.org/pdf/{record.work_id}",)
    return record.open_pdf_locations


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class AcquisitionService:
    def __init__(self, repository: AcquisitionRepository, config: AcquisitionConfig, fetcher: PdfFetcher):
        self.repository = repository
        self.config = config
        self.fetcher = fetcher

    def run(self, discovery: DiscoveryResult, *, seconds: float) -> AcquisitionBatchResult:
        if (discovery.session_id, discovery.job_id) != self.repository.scope:
            raise ValueError("the shortlist belongs to another session or job")
        if discovery.status not in {"complete", "partial"} or not isfinite(seconds) or seconds <= 0:
            raise ValueError("acquisition requires a published shortlist and a positive time budget")
        if any(study.scored_version_id not in {record.version_id for record in study.versions}
               for study in discovery.selected):
            raise ValueError("a scored version is absent from its study")
        deadline = self.fetcher.clock() + seconds
        outcomes = {}
        cap_reached = False
        time_limit_reached = False
        with worker_slot(self.repository.jobs.path):
            for study in discovery.selected:
                if study.id in outcomes:
                    continue
                saved = self.repository.get(study.id)
                if saved is None:
                    if self.fetcher.clock() >= deadline:
                        time_limit_reached = True
                        break
                    # Initial acquisition shares the 45-study ledger but is limited to 25.
                    if not self.repository.admit(study.id, stable_key(study.model_dump_json()), 25):
                        cap_reached = True
                        continue
                    saved = self._acquire(study, deadline)
                    if saved is None:
                        time_limit_reached = True
                        break
                    self.repository.commit(saved)
                outcomes[study.id] = saved
            corpus, attempted, failures = self.repository.summary()
        documents = [outcome.document for outcome in outcomes.values()]
        return AcquisitionBatchResult(
            session_id=discovery.session_id, job_id=discovery.job_id, corpus=corpus,
            outcomes=tuple(outcomes.values()), attempted_studies=attempted, failed_fetches=failures,
            full_text_parsed=sum(doc.parsing == "parsed" for doc in documents),
            full_text_partial=sum(doc.parsing == "partial" for doc in documents),
            full_text_failed_with_abstract=sum(doc.parsing == "failed" and bool(doc.abstract) for doc in documents),
            abstract_only=sum(doc.availability == "abstract_only" for doc in documents),
            metadata_only=sum(doc.availability == "metadata_only" for doc in documents),
            cap_reached=cap_reached, time_limit_reached=time_limit_reached,
        )

    def _acquire(self, study: RankedStudy, deadline: float) -> AcquisitionOutcome | None:
        versions = sorted(study.versions, key=lambda record: record.version_id != study.scored_version_id)
        failed_parse = None
        reason = "no_open_pdf"
        for record in versions:
            for location in _pdf_locations(record):
                if self.fetcher.clock() >= deadline:
                    return None
                downloaded, reason = self._download(study.id, record.version_id, location, deadline)
                if downloaded is None:
                    if reason == "acquisition_deadline":
                        return None
                    continue
                data, source_url = downloaded
                remaining = deadline - self.fetcher.clock()
                if remaining <= 0:
                    return None
                try:
                    representation = process_pdf(data, repository=self.repository, config=self.config,
                                                 study_id=study.id, version_id=record.version_id, seconds=remaining)
                except ParseError as error:
                    failed = self._outcome(study, record, data, source_url, reason=str(error), failed_page=error.page)
                    if failed_parse is None or (record.abstract and not failed_parse.document.abstract):
                        failed_parse = failed
                    continue
                outcome = self._outcome(study, record, data, source_url, representation=representation,
                                        reason=None if representation.has_text else "no_verified_page_text")
                if representation.has_text:
                    return outcome
                if failed_parse is None or (record.abstract and not failed_parse.document.abstract):
                    failed_parse = outcome
        if failed_parse:
            return failed_parse
        fallback = next((record for record in versions if record.abstract and record.abstract.strip()), versions[0])
        return self._outcome(study, fallback, reason=reason)

    def _attempt_path(self, attempt_id: int) -> Path:
        return self.config.storage_root / stable_key(*self.repository.scope) / "downloads" / f"{attempt_id}.pdf"

    def _download(self, study_id: str, version_id: str, url: str, deadline: float):
        location_key = stable_key(url)
        attempts = self.repository.attempts(study_id, version_id, location_key)
        reason = "download_interrupted"
        for attempt in reversed(attempts):
            path = self._attempt_path(attempt["id"])
            if attempt["status"] in {"downloaded", "unresolved"} and path.is_file():
                data = path.read_bytes()
                digest = sha256(data).hexdigest()
                if attempt["digest"] and attempt["digest"] != digest:
                    return None, "stored_pdf_checksum_mismatch"
                if attempt["status"] == "unresolved":
                    self.repository.settle(attempt["id"], "downloaded", digest=digest)
                return (data, attempt["source_url"]), None
        if attempts:
            last = attempts[-1]
            reason = last["reason"] or reason
            if last["status"] == "downloaded":
                return None, "stored_pdf_missing"
            if last["status"] == "failed" and not last["retryable"]:
                return None, reason
            delay = max(0, (last["retry_at"] or 0) - time())
            if len(attempts) <= self.config.retries:
                if self.fetcher.clock() + delay >= deadline:
                    return None, "acquisition_deadline"
                if delay:
                    self.fetcher.wait(delay)
        for retry in range(len(attempts), self.config.retries + 1):
            if self.fetcher.clock() >= deadline:
                return None, "acquisition_deadline"
            attempt_id = self.repository.reserve(study_id, version_id, location_key)
            try:
                data, source_url = self.fetcher.fetch(url, deadline)
            except FetchError as error:
                reason = str(error)
                self.repository.settle(attempt_id, "failed", reason=reason, retryable=error.retryable,
                                       retry_at=time() + error.delay)
                if not error.retryable or retry == self.config.retries:
                    break
                if self.fetcher.clock() + error.delay >= deadline:
                    return None, "acquisition_deadline"
                if error.delay:
                    self.fetcher.wait(error.delay)
            else:
                _write_atomic(self._attempt_path(attempt_id), data)
                self.repository.settle(attempt_id, "downloaded", digest=sha256(data).hexdigest(), source_url=source_url)
                return (data, source_url), None
        return None, reason

    def _outcome(self, study: RankedStudy, record: Record, data=None, source_url=None, *, representation=None,
                 reason=None, failed_page=None):
        session_id, job_id = self.repository.scope
        abstract = record.abstract if record.abstract and record.abstract.strip() else None
        digest = sha256(data).hexdigest() if data is not None else None
        representation_id = representation.id if representation else None
        parsing = ("parsed" if representation.complete else "partial") if representation and representation.has_text else (
            "failed" if digest else "not_attempted"
        )
        document_id = stable_key(session_id, study.id, record.version_id, digest or "",
                                 json.dumps((representation_id, abstract), ensure_ascii=False))
        if data is not None:
            directory = self.config.storage_root / stable_key(session_id) / document_id
            _write_atomic(directory / "source.pdf", data)
            if representation:
                _write_atomic(directory / "representation.json", representation.model_dump_json().encode())
        return AcquisitionOutcome(
            session_id=session_id, job_id=job_id, study_id=study.id, scored_version_id=study.scored_version_id,
            acquired_version_id=record.version_id, failure_reason=reason, sha256=digest,
            source_url=source_url, failed_page=failed_page, representation=representation,
            paper_version=PaperVersion(
                id=record.version_id, study_id=study.id, peer_reviewed=record.peer_reviewed,
                kind="preprint" if record.kind in {"preprint", "posted-content"} else
                "published" if record.kind in {"published", "journal-article", "proceedings-article"} else "unknown",
                providers=(ProviderReference(provider=record.source, work_id=record.work_id),),
            ),
            document=SourceDocument(
                id=document_id, session_id=session_id, version_id=record.version_id,
                availability="full_text" if digest else "abstract_only" if abstract else "metadata_only",
                parsing=parsing, abstract=abstract, representation_id=representation_id,
            ),
        )
