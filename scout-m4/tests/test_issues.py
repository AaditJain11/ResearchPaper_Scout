"""Tests for scout.issues and scout.prompts_pack."""

from __future__ import annotations

import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

from scout.config import load_profile
from scout.issues import (
    GitHubClient,
    build_issue_labels,
    build_issue_title,
    create_pick_issues_idempotent,
    parse_issue_metadata,
    render_pick_issue_body,
)
from scout.models import Candidate
from scout.ranker import Pick


class TestIssues(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = load_profile(Path(__file__).resolve().parent.parent / "profile.yaml")
        self.cand = Candidate(
            paper_id="arxiv:2611.27978",
            source="arxiv",
            title="Benchmark of LSTM for S&P 500 Forecasting",
            authors=["Alice Researcher", "Bob Quant"],
            abstract="We benchmark linear regression, RNN, and LSTM on S&P 500 returns.",
            published="2026-11-20",
            venue="arXiv",
            citation_count=0,
            url="https://arxiv.org/abs/2611.27978",
            categories=["cs.LG", "q-fin.ST"],
            lane="niche",
        )
        self.pick = Pick(
            candidate=self.cand,
            role="deep",
            score=88.5,
            why_picked="Strong quant + ML benchmark matching your time-series interest.",
            gap_ids=["g_1"],
        )

    def test_issue_render_and_metadata_roundtrip(self) -> None:
        title = build_issue_title(self.pick)
        self.assertEqual(title, "[deep] Benchmark of LSTM for S&P 500 Forecasting")
        labels = build_issue_labels(self.pick)
        self.assertEqual(labels, ["scout", "pick", "deep", "lane:niche"])

        body = render_pick_issue_body(
            self.pick,
            pick_date=date(2026, 11, 24),
            profile=self.profile,
            open_gaps=[
                {
                    "id": "g_1",
                    "concept": "backtest leakage",
                    "text": "Why LSTM overfits",
                    "status": "open",
                }
            ],
        )
        self.assertIn("<details>", body)
        self.assertIn("## Understood", body)
        self.assertIn("## Gaps", body)

        meta = parse_issue_metadata(body)
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta["paper_id"], "arxiv:2611.27978")
        self.assertEqual(meta["pick_date"], "2026-11-24")
        self.assertEqual(meta["expiry_date"], "2026-11-26")
        self.assertEqual(meta["gap_ids"], ["g_1"])

    def test_idempotence_skips_same_day_duplicate(self) -> None:
        existing_body = render_pick_issue_body(
            self.pick,
            pick_date=date(2026, 11, 24),
            profile=self.profile,
            open_gaps=[],
        )
        session = MagicMock()
        list_resp = MagicMock(status_code=200)
        list_resp.json.return_value = [{"number": 1, "body": existing_body}]
        session.get.return_value = list_resp

        gh = GitHubClient(
            repo="AaditJain11/ResearchPaper_Scout", token="ghs_test", session=session
        )
        created, skipped = create_pick_issues_idempotent(
            picks=[self.pick],
            pick_date=date(2026, 11, 24),
            profile=self.profile,
            open_gaps=[],
            gh_client=gh,
        )
        self.assertEqual(created, [])
        self.assertEqual(skipped, ["arxiv:2611.27978"])
        session.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
