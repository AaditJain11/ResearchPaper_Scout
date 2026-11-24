"""Tests for candidate lanes, deduplication, exclusion, and graceful degradation."""

from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

from scout.candidates import (
    build_essentials_lane,
    deduplicate_candidates,
    filter_excluded_candidates,
    gather_candidates,
)
from scout.config import load_profile
from scout.models import Candidate
from scout.sources.arxiv import ArxivClient
from scout.sources.s2 import SemanticScholarClient

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class TestCandidates(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = load_profile(Path(__file__).resolve().parent.parent / "profile.yaml")
        self.now = datetime(2026, 11, 23, tzinfo=UTC)

    def test_deduplicate_by_arxiv_doi_and_title(self) -> None:
        c1 = Candidate(
            paper_id="arxiv:2611.01234",
            source="arxiv",
            title="Contrastive Learning!",
            authors=["A"],
            abstract="abs",
            published="2026-11-20",
            venue="arXiv",
            citation_count=0,
            url="https://arxiv.org/abs/2611.01234",
            doi="10.1000/abc",
            arxiv_id="2611.01234",
            lane="niche",
        )
        c2 = Candidate(
            paper_id="s2:xyz",
            source="s2",
            title="Different Title",
            authors=["A"],
            abstract="abs",
            published="2026-11-20",
            venue="Conf",
            citation_count=10,
            url="https://example.com",
            doi="10.1000/abc",
            lane="essential",
        )
        c3 = Candidate(
            paper_id="s2:title_dup",
            source="s2",
            title="contrastive learning",
            authors=["A"],
            abstract="abs",
            published="2026-11-20",
            venue="Conf",
            citation_count=5,
            url="https://example.com/2",
            lane="essential",
        )
        deduped = deduplicate_candidates([c1, c2, c3])
        self.assertEqual([c.paper_id for c in deduped], ["arxiv:2611.01234"])

    def test_seen_cooldown_and_queue_exclusion(self) -> None:
        cands = [
            Candidate("arxiv:1", "arxiv", "Read", ["A"], "x", "2026-11-20", "", 0, "u", lane="n"),
            Candidate("arxiv:2", "arxiv", "Skip", ["A"], "x", "2026-11-20", "", 0, "u", lane="n"),
            Candidate("arxiv:3", "arxiv", "Old", ["A"], "x", "2026-11-20", "", 0, "u", lane="n"),
            Candidate("arxiv:4", "arxiv", "Queue", ["A"], "x", "2026-11-20", "", 0, "u", lane="n"),
        ]
        seen = [
            {"paper_id": "arxiv:1", "status": "read", "date": "2020-01-01"},
            {"paper_id": "arxiv:2", "status": "skipped", "date": "2026-11-01"},
            {"paper_id": "arxiv:3", "status": "expired", "date": "2026-08-01"},
        ]
        queue = [{"paper_id": "arxiv:4"}]
        kept = filter_excluded_candidates(cands, seen, queue, self.profile, now=self.now)
        self.assertEqual([c.paper_id for c in kept], ["arxiv:3"])

    def test_gather_candidates_and_graceful_s2_degradation(self) -> None:
        xml_text = (FIXTURES / "arxiv_sample.xml").read_text(encoding="utf-8")
        arxiv_resp = MagicMock(status_code=200, text=xml_text)
        arxiv_resp.raise_for_status = MagicMock()
        arxiv_session = MagicMock()
        arxiv_session.get.return_value = arxiv_resp

        s2_session = MagicMock()
        s2_session.get.return_value = MagicMock(status_code=503)

        arxiv_client = ArxivClient(
            session=arxiv_session, min_interval_sec=0.0, sleep_fn=lambda _: None
        )
        s2_client = SemanticScholarClient(
            session=s2_session, min_interval_sec=0.0, max_retries=1, sleep_fn=lambda _: None
        )

        with tempfile.TemporaryDirectory() as tmp:
            notes_dir = Path(tmp)
            (notes_dir / "2026-11-20-2611.01234.md").write_text(
                "---\npaper_id: arxiv:2611.01234\n---\n## Understood\nTest\n",
                encoding="utf-8",
            )
            result = gather_candidates(
                profile=self.profile,
                seen_records=[],
                queue_records=[],
                arxiv_client=arxiv_client,
                s2_client=s2_client,
                notes_dir=notes_dir,
                now=self.now,
            )

        self.assertGreaterEqual(len(result.candidates), 2)
        self.assertTrue(any("citation (S2)" in f for f in result.failures))
        self.assertIn("niche", result.lane_counts)



    def test_essentials_classic_runs_sunday_only(self) -> None:
        s2_ok = MagicMock(status_code=200)
        s2_ok.raise_for_status = MagicMock()
        s2_ok.json.return_value = {"data": []}

        # Sunday 2026-11-22 -> trending + classic (2 S2 calls)
        s2_sun_sess = MagicMock()
        s2_sun_sess.get.return_value = s2_ok
        s2_sun = SemanticScholarClient(
            session=s2_sun_sess, min_interval_sec=0.0, sleep_fn=lambda _: None
        )
        arxiv = ArxivClient(session=MagicMock(), min_interval_sec=0.0, sleep_fn=lambda _: None)
        build_essentials_lane(
            self.profile, s2_sun, arxiv, now=datetime(2026, 11, 22, tzinfo=UTC)
        )
        self.assertEqual(s2_sun.calls_used, 2)

        # Monday 2026-11-23 -> trending only (1 S2 call)
        s2_mon_sess = MagicMock()
        s2_mon_sess.get.return_value = s2_ok
        s2_mon = SemanticScholarClient(
            session=s2_mon_sess, min_interval_sec=0.0, sleep_fn=lambda _: None
        )
        build_essentials_lane(
            self.profile, s2_mon, arxiv, now=datetime(2026, 11, 23, tzinfo=UTC)
        )
        self.assertEqual(s2_mon.calls_used, 1)


if __name__ == "__main__":
    unittest.main()
