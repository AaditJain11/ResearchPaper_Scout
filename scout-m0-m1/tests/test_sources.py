"""Tests for arXiv and Semantic Scholar API clients."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

from scout.sources.arxiv import ArxivClient, extract_arxiv_id, parse_arxiv_feed
from scout.sources.s2 import SemanticScholarBudgetExceeded, SemanticScholarClient

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class TestArxivClient(unittest.TestCase):
    def test_extract_arxiv_id_strips_version(self) -> None:
        self.assertEqual(extract_arxiv_id("http://arxiv.org/abs/2611.01234v2"), "2611.01234")
        self.assertEqual(extract_arxiv_id("arxiv:2002.05709v1"), "2002.05709")

    def test_parse_arxiv_feed_and_recent_filter(self) -> None:
        xml_text = (FIXTURES / "arxiv_sample.xml").read_text(encoding="utf-8")
        cands = parse_arxiv_feed(xml_text, lane="niche")
        self.assertEqual(len(cands), 3)
        self.assertEqual(cands[0].paper_id, "arxiv:2611.01234")
        self.assertEqual(cands[0].doi, "10.1000/test.2611.01234")

        mock_resp = MagicMock(status_code=200, text=xml_text)
        mock_resp.raise_for_status = MagicMock()
        session = MagicMock()
        session.get.return_value = mock_resp

        client = ArxivClient(session=session, min_interval_sec=0.0, sleep_fn=lambda _: None)
        now = datetime(2026, 11, 23, tzinfo=timezone.utc)
        recent = client.search_recent(
            categories=["cs.LG"],
            keywords=["representation learning", "portfolio optimization"],
            days=7,
            now=now,
        )
        self.assertEqual([c.paper_id for c in recent], ["arxiv:2611.01234", "arxiv:2611.00999"])
        # Second identical call hits per-run cache
        client.search_recent(
            categories=["cs.LG"],
            keywords=["representation learning", "portfolio optimization"],
            days=7,
            now=now,
        )
        self.assertEqual(session.get.call_count, 1)


class TestS2Client(unittest.TestCase):
    def test_s2_key_cap_and_429_retry(self) -> None:
        payload = json.loads((FIXTURES / "s2_search_sample.json").read_text(encoding="utf-8"))
        rate_limited = MagicMock(status_code=429)
        ok = MagicMock(status_code=200)
        ok.json.return_value = payload
        ok.raise_for_status = MagicMock()

        session = MagicMock()
        session.get.side_effect = [rate_limited, ok]

        client = SemanticScholarClient(
            api_key=None, session=session, min_interval_sec=0.0, sleep_fn=lambda _: None
        )
        self.assertEqual(client.max_calls, 30)
        res = client.search_papers("contrastive", lane="essential")
        self.assertEqual(len(res), 2)
        self.assertEqual(client.calls_used, 2)

        client_with_key = SemanticScholarClient(api_key="test-key", min_interval_sec=0.0)
        self.assertEqual(client_with_key.max_calls, 60)

    def test_s2_budget_exceeded_raises(self) -> None:
        client = SemanticScholarClient(api_key=None, min_interval_sec=0.0)
        client.calls_used = 30
        with self.assertRaises(SemanticScholarBudgetExceeded):
            client.search_papers("anything")
        self.assertEqual(client.calls_skipped, 1)


if __name__ == "__main__":
    unittest.main()
