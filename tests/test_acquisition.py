"""Offline document-processing acceptance checks with generated research layouts."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import pymupdf

from research_gap.acquisition.contracts import AcquisitionConfig
from research_gap.acquisition.fetcher import FetchError, PdfFetcher
from research_gap.acquisition.parser import ParseError, parse_pdf
from research_gap.acquisition.repository import AcquisitionRepository, stable_key
from research_gap.acquisition.service import AcquisitionService
from research_gap.discovery.contracts import DiscoveryRequest, DiscoveryResult, RankedStudy, Record
from research_gap.discovery.repository import Journal
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository


def research_pdf(*, blank_second_page=False, encrypted=False):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=750)
        # Deliberately draw the right column first and alternate block heights.
        page.insert_text((330, 108), "Right methods paragraph")
        page.insert_text((330, 175), "Right experiments paragraph")
        page.insert_text((40, 108), "Left introduction paragraph")
        page.insert_text((40, 166), "Left background paragraph")
        page.insert_text((130, 42), "A full-width research paper title", fontsize=24)
        page.insert_text((135, 235), "A full-width heading across the columns", fontsize=20)
        page.insert_text((40, 277), "Left results paragraph")
        page.insert_text((330, 268), "Right limitations paragraph")
        page.insert_text((20, 400), "Rotated margin stamp", rotate=90)
        second = pdf.new_page()
        if not blank_second_page:
            second.insert_text((30, 50), "Second page: replication details")
        options = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": "test"} if encrypted else {}
        return pdf.tobytes(**options)


def candidate(work_id, *, source="core", abstract=None, url=None):
    return Record(source=source, work_id=work_id, abstract=abstract, title="Edge inference",
                  open_pdf_locations=(url,) if url else ())


def ranked(study_id, *versions, rank=1):
    return RankedStudy(id=study_id, versions=versions, scored_version_id=versions[0].version_id,
                       rank=rank, score=1, fields=("title",))


class ParserTests(unittest.TestCase):
    def test_two_column_order_and_offsets_on_both_pages(self):
        parsed = parse_pdf(research_pdf(), max_pages=5, max_characters=10_000)
        expected = [
            "A full-width research paper title", "Left introduction paragraph", "Left background paragraph",
            "Right methods paragraph", "Right experiments paragraph", "A full-width heading across the columns",
            "Left results paragraph", "Right limitations paragraph", "Rotated margin stamp",
            "Second page: replication details",
        ]
        self.assertEqual([parsed.pages[b.page - 1][b.start:b.end] for b in parsed.blocks], expected)
        self.assertEqual(parsed.blocks[-1].page, 2)
        self.assertTrue(parsed.blocks[-2].rotated)

    def test_unusable_or_incomplete_pdf_is_rejected(self):
        cases = ((b"%PDF- corrupt", "corrupt_pdf"), (research_pdf(encrypted=True), "encrypted_pdf"),
                 (research_pdf(blank_second_page=True), "empty_extracted_page"),
                 (research_pdf().split(b"startxref")[0], "repaired_pdf"))
        for data, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(ParseError, reason):
                parse_pdf(data, max_pages=5, max_characters=10_000)

    def test_image_only_page_is_reported_with_its_page_number(self):
        with pymupdf.open(stream=research_pdf(), filetype="pdf") as paper:
            image = paper[1].get_pixmap().tobytes("png")
            paper.delete_page(1)
            scanned = paper.new_page()
            scanned.insert_image(scanned.rect, stream=image)
            data = paper.tobytes()
        with self.assertRaisesRegex(ParseError, "empty_extracted_page") as captured:
            parse_pdf(data, max_pages=5, max_characters=10_000)
        self.assertEqual(captured.exception.page, 2)


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.jobs = JobRepository(folder / "jobs.sqlite")
        self.jobs.initialize()
        self.ids = self.jobs.submit(SubmitResearch(idea="edge inference"))
        self.config = AcquisitionConfig(storage_root=folder / "sources", per_host_interval=0)
        self.repository = AcquisitionRepository(self.jobs, self.ids)

    def shortlist(self, *studies):
        return DiscoveryResult(**self.ids.model_dump(), idea="edge inference", selected=studies,
                               coverage={}, status="complete", shortfall=0, stop_reason="fixture",
                               ranker="fixture", model="fixture", provider_calls=0, model_calls=0,
                               model_tokens=0, unresolved_calls=0, elapsed_seconds=0)

    def service(self, handler):
        fetcher = PdfFetcher(self.config, transport=httpx.MockTransport(handler),
                             resolver=lambda host, _: ("127.0.0.1",) if host == "private.test" else ("8.8.8.8",))
        return AcquisitionService(self.repository, self.config, fetcher)

    def test_live_timeout_moves_to_next_location_but_transient_errors_retry(self):
        self.config = self.config.model_copy(update={"retry_deadlines": False})
        calls = []

        def handler(request):
            calls.append(request.url.path)
            if request.url.path == "/slow.pdf":
                raise httpx.ReadTimeout("stalled")
            if len(calls) == 2:
                return httpx.Response(503)
            return httpx.Response(200, content=research_pdf(), headers={"Content-Type": "application/pdf"})

        record = candidate("paper", abstract="abstract").model_copy(update={
            "open_pdf_locations": ("https://papers.test/slow.pdf", "https://papers.test/other.pdf")})
        discovery = self.shortlist(ranked("study", record))
        service = self.service(handler)
        batch = service.run(discovery, seconds=60)
        self.assertEqual(batch.outcomes[0].document.availability, "full_text")
        self.assertEqual(batch.failed_fetches, 2)
        self.assertEqual(service.run(discovery, seconds=60).outcomes, batch.outcomes)
        self.assertEqual(calls, ["/slow.pdf", "/other.pdf", "/other.pdf"])

    def test_sibling_version_failed_parse_retry_and_replay(self):
        calls = []

        def handler(request):
            calls.append(request.url.path)
            self.assertEqual(request.url.host, "8.8.8.8")
            if request.url.path == "/missing.pdf":
                return httpx.Response(403)
            if request.url.path == "/scan.pdf":
                data = research_pdf(blank_second_page=True)
            else:
                if calls.count(request.url.path) == 1:
                    return httpx.Response(429)
                data = research_pdf()
            return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=data)

        discovery = self.shortlist(
            ranked("paired", candidate("publisher", url="https://paper.test/missing.pdf"),
                   candidate("2410.01234v2", source="arxiv")),
            ranked("scan", candidate("scan", url="https://paper.test/scan.pdf", abstract="Exact abstract."), rank=2),
            ranked("meta", candidate("metadata"), rank=3),
        )
        original = self.service(handler).run(discovery, seconds=30)
        self.assertEqual((original.attempted_studies, original.full_text_partial,
                          original.full_text_failed_with_abstract, original.metadata_only,
                          original.failed_fetches), (3, 2, 0, 1, 2))
        self.assertEqual(original.outcomes[0].acquired_version_id, "arxiv:2410.01234v2")
        self.assertEqual(original.outcomes[0].scored_version_id, "core:publisher")
        self.assertEqual(original.outcomes[1].document.abstract, "Exact abstract.")
        self.assertEqual(original.outcomes[1].document.pages, ())
        self.assertTrue(original.outcomes[1].representation.pages[0].regions)
        self.assertEqual(original.outcomes[1].representation.pages[1].status, "verified_blank")
        self.assertEqual(len(calls), 4)
        self.assertEqual(original, self.service(lambda _: self.fail("replayed HTTP")).run(discovery, seconds=30))

    def test_a_link_shared_by_several_versions_is_tried_once(self):
        calls = []

        def handler(request):
            calls.append(request.url.path)
            return httpx.Response(403)

        shared = "https://paper.test/shared.pdf"
        discovery = self.shortlist(ranked("copies", *(candidate(f"c{index}", url=shared, abstract="Abstract.")
                                                      for index in range(4))))
        result = self.service(handler).run(discovery, seconds=30)
        self.assertEqual(calls, ["/shared.pdf"])
        self.assertEqual((result.failed_fetches, result.outcomes[0].document.availability), (1, "abstract_only"))
        self.assertEqual(result.outcomes[0].failure_reason, "http_403")

    def test_private_redirect_and_payload_bounds(self):
        def handler(request):
            if request.url.path == "/redirect":
                return httpx.Response(302, headers={"Location": "https://private.test/internal"})
            return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=b"not pdf")

        fetcher = self.service(handler).fetcher
        for url, reason in (("file:///test.pdf", "blocked_url"), ("https://private.test/doc", "blocked_address"),
                            ("https://public.test/redirect", "blocked_address"),
                            ("https://public.test/fake", "non_pdf_payload")):
            with self.subTest(url=url), self.assertRaisesRegex(FetchError, reason):
                fetcher.fetch(url, fetcher.clock() + 5)
        config = self.config.model_copy(update={"max_bytes": 5})
        fetcher = PdfFetcher(config, transport=httpx.MockTransport(lambda _: httpx.Response(
            200, headers={"Content-Type": "application/pdf"}, content=b"%PDF-oversized")),
            resolver=lambda *_: ("8.8.8.8",))
        with self.assertRaisesRegex(FetchError, "pdf_too_large"):
            fetcher.fetch("https://public.test/large", fetcher.clock() + 5)
        self.assertFalse(self.config.storage_root.exists())

    def test_core_download_links_use_the_api_key_only_on_the_api_host(self):
        seen = []

        def handler(request):
            seen.append((request.headers["Host"], request.url.path, request.headers.get("Authorization")))
            if request.headers["Host"] == "api.core.ac.uk" and request.url.path.endswith("/7/download"):
                return httpx.Response(302, headers={"Location": "https://files.example.org/7.pdf"})
            return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=b"%PDF-1.7 body")

        def fetcher(key):
            return PdfFetcher(self.config, transport=httpx.MockTransport(handler), resolver=lambda *_: ("8.8.8.8",),
                              core_key=key, wait=lambda _: None)

        data, final = fetcher("secret").fetch("https://core.ac.uk/download/530230895.pdf", 1e12)
        self.assertEqual(data[:5], b"%PDF-")
        self.assertEqual(final, "https://api.core.ac.uk/v3/outputs/530230895/download")
        self.assertEqual(seen[-1], ("api.core.ac.uk", "/v3/outputs/530230895/download", "Bearer secret"))
        # A redirect to another host never carries the key.
        fetcher("secret").fetch("https://core.ac.uk/download/pdf/7.pdf", 1e12)
        self.assertEqual(seen[-2:], [("api.core.ac.uk", "/v3/outputs/7/download", "Bearer secret"),
                                     ("files.example.org", "/7.pdf", None)])
        # CORE answers arXiv-sourced outputs with an HTTP arXiv abstract page: follow the HTTPS PDF, keyless.
        def arxiv_handler(request):
            seen.append((request.headers["Host"], request.url.path, request.headers.get("Authorization")))
            if request.headers["Host"] == "api.core.ac.uk":
                return httpx.Response(302, headers={"Location": "http://arxiv.org/abs/2206.07269"})
            return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=b"%PDF-1.7 body")

        arxiv = PdfFetcher(self.config, transport=httpx.MockTransport(arxiv_handler),
                           resolver=lambda *_: ("8.8.8.8",), core_key="secret", wait=lambda _: None)
        self.assertEqual(arxiv.fetch("https://core.ac.uk/download/1.pdf", 1e12)[1], "https://arxiv.org/pdf/2206.07269")
        self.assertEqual(seen[-1], ("arxiv.org", "/pdf/2206.07269", None))
        # Any other HTTP downgrade is still blocked.
        with self.assertRaisesRegex(FetchError, "blocked_redirect"):
            PdfFetcher(self.config, resolver=lambda *_: ("8.8.8.8",), core_key="secret", wait=lambda _: None,
                       transport=httpx.MockTransport(lambda r: httpx.Response(
                           302, headers={"Location": "http://example.org/a.pdf"}))).fetch(
                "https://core.ac.uk/download/2.pdf", 1e12)
        # Without a key, or for any other link, the request is unchanged and unauthenticated.
        fetcher(None).fetch("https://core.ac.uk/download/530230895.pdf", 1e12)
        fetcher("secret").fetch("https://core.ac.uk/reader/530230895", 1e12)
        self.assertEqual(seen[-2:], [("core.ac.uk", "/download/530230895.pdf", None),
                                     ("core.ac.uk", "/reader/530230895", None)])

    def test_unresolved_reservation_is_visible_and_budgeted_on_restart(self):
        url = "https://paper.test/test.pdf"
        discovery = self.shortlist(ranked("paper", candidate("test", url=url)))

        def interrupted(_):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.service(interrupted).run(discovery, seconds=30)
        result = self.service(lambda _: httpx.Response(404)).run(discovery, seconds=30)
        self.assertEqual(result.attempted_studies, 1)
        rows = self.repository.attempts("paper", "core:test", stable_key(url))
        self.assertEqual([row["status"] for row in rows], ["unresolved", "failed"])

    def test_existing_database_copy_scope_and_shared_slot_cap(self):
        # Build and copy a populated Engine 1 schema before acquisition is initialized.
        old = JobRepository(self.jobs.path.with_name("old.sqlite"))
        old.initialize()
        old_ids = old.submit(SubmitResearch(idea="existing session"))
        migrated = JobRepository(self.jobs.path.with_name("copy.sqlite"))
        with old.connect() as source, migrated.connect() as destination:
            source.backup(destination)
        repo = AcquisitionRepository(migrated, old_ids)
        for number in range(45):
            self.assertTrue(repo.admit(str(number), "target", 45))
        self.assertFalse(repo.admit("46th", "target", 45))
        self.assertEqual(repo.summary()[1], 45)
        with self.assertRaisesRegex(ValueError, "unknown session"):
            AcquisitionRepository(migrated, self.ids)
        with migrated.connect() as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_cli_consumes_a_persisted_discovery_result(self):
        discovery = self.shortlist(ranked("abstract", candidate("abstract", abstract="Paper abstract.")))
        self.jobs.claim()
        request = DiscoveryRequest(session=self.jobs.session(self.ids), job_id=self.ids.job_id)
        Journal(self.jobs, self.ids, request).publish(discovery)
        command = [sys.executable, "-m", "research_gap.acquisition", "--database", str(self.jobs.path),
                   "--session-id", self.ids.session_id, "--job-id", self.ids.job_id,
                   "--storage", str(self.config.storage_root), "--seconds", "10"]
        completed = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(completed.stdout)["abstract_only"], 1)
        self.assertEqual(self.jobs.view(self.ids).discovery, discovery)
