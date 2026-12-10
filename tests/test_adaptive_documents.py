"""Checks for accepted source mapping and containment across parser boundaries."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from research_gap.acquisition.adaptive_parser import _fallback, _region
from research_gap.acquisition.contracts import AcquisitionConfig
from research_gap.acquisition.processing import process_pdf
from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.contracts import SourceDocument
from research_gap.document import DocumentPage, DocumentRepresentation, RegionGap
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.rag.chunker import chunk_document
from research_gap.rag.contracts import ChunkConfig
from test_rag import FixtureTokenizer


def page(*regions):
    return DocumentPage(number=2, width=600, height=750, rotation=0, crop_box=(0, 0, 600, 750),
                        status="partial", regions=regions, gaps=(RegionGap(reason="formula_not_resolved"),))


class AdaptiveDocumentTests(unittest.TestCase):
    def test_duplicate_line_cannot_publish_twice(self):
        line = ((20, 10, 300, 20), "A paragraph with valid evidence.")
        first = _region(2, [line], "native")
        second = _region(2, [line, ((20, 24, 300, 34), "Another line of valid prose.")], "fallback")
        with self.assertRaisesRegex(ValidationError, "more than one region"):
            page(first, second)

    def test_chunks_preserve_physical_page_and_do_not_cross_region_gap(self):
        first = _region(2, [((20, 10, 300, 20), "We tested on controlled data.")], "native")
        second = _region(2, [((20, 100, 300, 110), "Other experiments were independent.")], "native")
        manifest = DocumentRepresentation(id="rep", source_id="pdf", pdf_sha256=sha256(b"pdf").hexdigest(),
                                         policy_revision="policy", pages=(
            DocumentPage(number=1, status="unavailable", gaps=(RegionGap(reason="timeout"),)), page(first, second),
        ))
        document = SourceDocument(id="doc", session_id="session", version_id="v2", availability="full_text",
                                  parsing="partial", representation_id="rep")
        passages = chunk_document(document, "study", ChunkConfig(embedding_identity="fixture"), FixtureTokenizer(), manifest)
        self.assertEqual([(item.page, item.region_id, item.quote) for item in passages],
                         [(2, first.id, first.text), (2, second.id, second.text)])

    def test_fallback_rejects_changed_negation_and_duplicate_sources(self):
        line = ((20, 10, 300, 20), "The result was not statistically significant.")
        def test_output(value, used):
            response = [{"text": value, "page_boxes": [{"class": "text", "pos": (0, len(value)), "bbox": line[0]}]}]
            with patch.dict("sys.modules", {"pymupdf4llm": SimpleNamespace(to_markdown=lambda *a, **k: response)}):
                with patch("research_gap.acquisition.adaptive_parser._fingerprint", return_value="fixture"):
                    return _fallback(None, SimpleNamespace(number=1), [line], used, ())
        self.assertEqual(test_output("The result was statistically significant.", set()), [])
        self.assertEqual(test_output(line[1], {line}), [])
        self.assertEqual(test_output(line[1], set())[0].text, line[1])

    def test_resume_reuses_settled_parser_unit_before_new_dispatch(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            jobs = JobRepository(path / "jobs.sqlite")
            jobs.initialize()
            repo = AcquisitionRepository(jobs, jobs.submit(SubmitResearch(idea="fixture")))
            repo.admit("study", "target", 25)
            settings = AcquisitionConfig(storage_root=path, fallback_pages=0)
            region = _region(1, [((10, 10, 80, 20), "A verified native paragraph.")], "native")
            parsed = DocumentPage(number=1, width=600, height=750, rotation=0, crop_box=(0, 0, 600, 750),
                                  status="complete", regions=(region,))
            emitted = json.dumps({"total": 1, "pages": [parsed.model_dump()], "cpu_seconds": .01}).encode()
            with patch("research_gap.acquisition.processing.subprocess.run", return_value=SimpleNamespace(stdout=emitted)) as child:
                values = dict(repository=repo, config=settings, study_id="study", version_id="v1", seconds=30)
                first = process_pdf(b"fixture", **values)
                replay = process_pdf(b"fixture", **values)
            self.assertEqual(first, replay)
            self.assertEqual(child.call_count, 1)
            self.assertEqual(repo.summary()[1], 1)
