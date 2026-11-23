"""Tests for scout.ranker (hallucination guard, fallback, selection rules)."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

from scout.config import load_profile
from scout.llm import GeminiClient
from scout.models import Candidate
from scout.ranker import is_quant_candidate, rank_and_select


def _cand(
    pid: str,
    lane: str,
    title: str = "Paper",
    cats: list[str] | None = None,
    published: str = "2026-11-20",
    citations: int = 5,
    triggered_by: str | None = None,
) -> Candidate:
    return Candidate(
        paper_id=pid,
        source="arxiv",
        title=title,
        authors=["Author A"],
        abstract="Abstract about representation learning and reinforcement learning.",
        published=published,
        venue="arXiv",
        citation_count=citations,
        url=f"https://arxiv.org/abs/{pid.removeprefix('arxiv:')}",
        categories=cats or ["cs.LG"],
        lane=lane,
        triggered_by=triggered_by,
    )


class TestRanker(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = load_profile(Path(__file__).resolve().parent.parent / "profile.yaml")
        self.now = datetime(2026, 11, 23, tzinfo=timezone.utc)

    def test_hallucinated_id_is_dropped(self) -> None:
        cands = [
            _cand("arxiv:2611.00001", "gap", "Gap Paper", triggered_by="g_1"),
            _cand("arxiv:2611.00002", "niche", "Niche ML Paper"),
            _cand("arxiv:2611.00003", "essential", "Portfolio Optimization", cats=["q-fin.PM"]),
        ]
        llm_output = [
            {"id": "arxiv:9999.FAKE_ID", "score": 99, "reason": "Hallucinated paper"},
            {"id": "arxiv:2611.00001", "score": 90, "reason": "Matches gap g_1"},
            {"id": "arxiv:2611.00002", "score": 80, "reason": "Fresh niche paper"},
            {"id": "arxiv:2611.00003", "score": 75, "reason": "Quant portfolio pick"},
        ]
        resp = MagicMock(status_code=200)
        resp.raise_for_status = MagicMock()
        resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": json.dumps(llm_output)}]}}]
        }
        session = MagicMock()
        session.post.return_value = resp
        llm = GeminiClient(api_key="AQ.test", config=self.profile.llm, session=session)

        result = rank_and_select(cands, self.profile, open_gaps=[], llm_client=llm, now=self.now)
        picked_ids = [p.candidate.paper_id for p in result.picks]
        self.assertNotIn("arxiv:9999.FAKE_ID", picked_ids)
        self.assertEqual(result.dropped_hallucinated_ids, ["arxiv:9999.FAKE_ID"])
        self.assertEqual(len(result.picks), 3)
        self.assertEqual(result.picks[0].role, "deep")
        self.assertTrue(result.llm_used)

    def test_heuristic_fallback_when_gemini_fails(self) -> None:
        cands = [
            _cand("arxiv:2611.00001", "gap", "Gap Paper", triggered_by="g_1"),
            _cand("arxiv:2611.00002", "niche", "Fresh RL Paper"),
            _cand("arxiv:2611.00003", "essential", "Financial Time Series", cats=["q-fin.ST"]),
        ]
        session = MagicMock()
        session.post.return_value = MagicMock(status_code=503)
        llm = GeminiClient(
            api_key="AQ.test",
            config=self.profile.llm,
            session=session,
            max_http_retries=1,
            sleep_fn=lambda _: None,
        )
        result = rank_and_select(cands, self.profile, open_gaps=[], llm_client=llm, now=self.now)
        self.assertFalse(result.llm_used)
        self.assertTrue(result.llm_degraded)
        self.assertEqual(len(result.picks), 3)
        self.assertEqual(result.picks[0].role, "deep")
        self.assertTrue(any(p.candidate.lane != "gap" for p in result.picks))
        self.assertTrue(any(is_quant_candidate(p.candidate) for p in result.picks))

    def test_anti_rabbit_hole_enforces_non_gap_pick(self) -> None:
        cands = [
            _cand("arxiv:1", "gap", "Gap 1", triggered_by="g_1"),
            _cand("arxiv:2", "gap", "Gap 2", triggered_by="g_2"),
            _cand("arxiv:3", "gap", "Gap 3", triggered_by="g_3"),
            _cand("arxiv:4", "essential", "Broad Essential Paper"),
        ]
        result = rank_and_select(cands, self.profile, open_gaps=[], llm_client=None, now=self.now)
        self.assertTrue(any(p.candidate.lane != "gap" for p in result.picks))


if __name__ == "__main__":
    unittest.main()
