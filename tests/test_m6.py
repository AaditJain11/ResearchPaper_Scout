"""Tests for M6: expiry boundaries, /promote, and add-paper (BYO)."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from scout.add_paper import handle_add_paper_event
from scout.config import load_profile
from scout.daily import merge_promoted_picks
from scout.expiry import expire_overdue_picks
from scout.llm import GeminiClient
from scout.models import Candidate
from scout.notes import handle_issue_comment_event, handle_promote_command
from scout.ranker import Pick
from scout.sources.arxiv import ArxivClient
from scout.sources.s2 import SemanticScholarClient
from scout.store import read_json, write_json_atomic

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _issue_with_meta(
    number: int,
    paper_id: str,
    role: str,
    pick_date: str,
    labels: list[str] | None = None,
) -> dict[str, Any]:
    meta = {
        "paper_id": paper_id,
        "title": f"Title {paper_id}",
        "lane": "niche",
        "role": role,
        "pick_date": pick_date,
    }
    return {
        "number": number,
        "state": "open",
        "body": f"<!-- scout:meta {json.dumps(meta)} -->\nBody",
        "labels": [{"name": lbl} for lbl in (labels or ["scout", "pick", role])],
    }


def _mock_llm_resp(payload: Any) -> MagicMock:
    resp = MagicMock(status_code=200)
    resp.raise_for_status = MagicMock()
    resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]
    }
    return resp


class TestM6ExpiryPromoteAndAddPaper(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = load_profile(Path(__file__).resolve().parent.parent / "profile.yaml")

    def test_expiry_boundaries_and_protected_issues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            notes_dir = root / "notes"
            notes_dir.mkdir()
            (notes_dir / "2026-11-22-2611.00003.md").write_text(
                "---\npaper_id: arxiv:2611.00003\nissue_number: 3\n---\n## Understood\nDone\n",
                encoding="utf-8",
            )
            write_json_atomic(
                root / "seen.json",
                [{"paper_id": "arxiv:2611.00005", "status": "skipped", "date": "2026-11-23"}],
            )

            # Today = 2026-11-24
            issues = [
                # #1: skim picked 1 day ago (24h) -> EXPIRES
                _issue_with_meta(1, "arxiv:2611.00001", "skim", "2026-11-23"),
                # #2: deep picked 1 day ago (24h) -> STAYS OPEN
                _issue_with_meta(2, "arxiv:2611.00002", "deep", "2026-11-23"),
                # #3: deep picked 2 days ago, already has saved note -> UNTOUCHED
                _issue_with_meta(3, "arxiv:2611.00003", "deep", "2026-11-22"),
                # #4: deep picked 2 days ago (48h) -> EXPIRES
                _issue_with_meta(4, "arxiv:2611.00004", "deep", "2026-11-22"),
                # #5: skim picked 2 days ago, already skipped -> UNTOUCHED
                _issue_with_meta(5, "arxiv:2611.00005", "skim", "2026-11-22"),
                # #6: skim picked 2 days ago, labeled queued -> UNTOUCHED
                _issue_with_meta(
                    6, "arxiv:2611.00006", "skim", "2026-11-22", ["scout", "pick", "queued"]
                ),
            ]
            gh = MagicMock()
            gh.list_scout_issues.return_value = issues

            res = expire_overdue_picks(
                self.profile, gh, today=date(2026, 11, 24), repo_root=root
            )
            self.assertEqual(res.expired_issues, [1, 4])
            self.assertEqual(res.expired_paper_ids, ["arxiv:2611.00001", "arxiv:2611.00004"])
            self.assertEqual(gh.close_issue.call_count, 2)
            seen = read_json(root / "seen.json")
            by_id = {r["paper_id"]: r["status"] for r in seen}
            self.assertEqual(by_id["arxiv:2611.00001"], "expired")
            self.assertEqual(by_id["arxiv:2611.00004"], "expired")
            self.assertEqual(read_json(root / "stats.json")[0]["expired"], 2)

            # Idempotent re-run when expired issues are now closed (not returned in open list)
            gh.list_scout_issues.return_value = [issues[1], issues[2], issues[4], issues[5]]
            res2 = expire_overdue_picks(
                self.profile, gh, today=date(2026, 11, 24), repo_root=root
            )
            self.assertEqual(res2.expired_issues, [])
            self.assertEqual(read_json(root / "stats.json")[0]["expired"], 2)

    def test_promote_unknown_id_and_guaranteed_slot_merge(self) -> None:
        queue = [
            {
                "paper_id": "arxiv:2002.05709",
                "title": "SimCLR",
                "authors": ["Chen"],
                "url": "https://arxiv.org/abs/2002.05709",
                "queued_date": "2026-11-20",
            }
        ]
        ok_bad, msg_bad = handle_promote_command("arxiv:9999.99999", queue)
        self.assertFalse(ok_bad)
        self.assertIn("arxiv:2002.05709", msg_bad)

        ok_skim, msg_skim = handle_promote_command("2002.05709", queue)
        self.assertTrue(ok_skim)
        self.assertIn("skim", msg_skim)
        self.assertEqual(queue[0]["promoted_role"], "skim")

        ok_deep, _ = handle_promote_command("arxiv:2002.05709 deep", queue)
        self.assertTrue(ok_deep)
        self.assertEqual(queue[0]["promoted_role"], "deep")

        base_picks = [
            Pick(
                Candidate(
                    "arxiv:1", "arxiv", "Base Deep", ["A"], "x",
                    "2026-11-24", "", 0, "u", lane="niche",
                ),
                role="deep",
                score=80.0,
                why_picked="Base",
            ),
            Pick(
                Candidate(
                    "arxiv:2", "arxiv", "Base Skim 1", ["A"], "x",
                    "2026-11-24", "", 0, "u", lane="niche",
                ),
                role="skim",
                score=70.0,
                why_picked="Base",
            ),
            Pick(
                Candidate(
                    "arxiv:3", "arxiv", "Base Skim 2", ["A"], "x",
                    "2026-11-24", "", 0, "u", lane="niche",
                ),
                role="skim",
                score=60.0,
                why_picked="Base",
            ),
        ]
        merged, used = merge_promoted_picks(base_picks, queue, self.profile)
        self.assertEqual(used, ["arxiv:2002.05709"])
        self.assertEqual(merged[0].candidate.paper_id, "arxiv:2002.05709")
        self.assertEqual(merged[0].role, "deep")
        self.assertEqual(len(merged), 3)

    def test_add_paper_unresolvable_leaves_open(self) -> None:
        arxiv_session = MagicMock()
        arxiv_session.get.return_value = MagicMock(status_code=404)
        s2_session = MagicMock()
        s2_session.get.return_value = MagicMock(status_code=404)
        arxiv = ArxivClient(
            session=arxiv_session, min_interval_sec=0.0, max_retries=1, sleep_fn=lambda _: None
        )
        s2 = SemanticScholarClient(
            session=s2_session, min_interval_sec=0.0, max_retries=1, sleep_fn=lambda _: None
        )
        gh = MagicMock()
        event = {
            "issue": {
                "number": 10,
                "user": {"login": "AaditJain11", "type": "User"},
                "labels": [{"name": "scout"}, {"name": "add-paper"}],
                "body": "### Paper ID, DOI, or URL\n\nnot-a-valid-paper\n\n### Action\n\nqueue",
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = handle_add_paper_event(
                event,
                self.profile,
                arxiv_client=arxiv,
                s2_client=s2,
                repo_root=Path(tmp),
                gh_client=gh,
            )
            self.assertEqual(out.action, "unresolvable")
            gh.add_comment.assert_called_once()
            gh.close_issue.assert_not_called()

    def test_add_paper_read_filled_and_blank_and_form_injection(self) -> None:
        xml_text = (FIXTURES / "arxiv_sample.xml").read_text(encoding="utf-8")
        arxiv_resp = MagicMock(status_code=200, text=xml_text)
        arxiv_resp.raise_for_status = MagicMock()
        arxiv_session = MagicMock()
        arxiv_session.get.return_value = arxiv_resp
        arxiv = ArxivClient(session=arxiv_session, min_interval_sec=0.0, sleep_fn=lambda _: None)
        s2 = SemanticScholarClient(min_interval_sec=0.0, sleep_fn=lambda _: None)

        # 1. Read with filled form containing shell metacharacters
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gh = MagicMock()
            llm_session = MagicMock()
            llm_session.post.side_effect = [
                _mock_llm_resp(
                    {
                        "text": "Contrastive loss negative sampling",
                        "concept": "contrastive negative sampling",
                        "type": "detail",
                        "queries": [
                            "contrastive negative sampling",
                            "InfoNCE tutorial",
                            "negative sampling theory",
                        ],
                    }
                ),
            ]
            llm = GeminiClient(api_key="AQ.test", config=self.profile.llm, session=llm_session)
            event = {
                "issue": {
                    "number": 11,
                    "user": {"login": "AaditJain11", "type": "User"},
                    "labels": [{"name": "scout"}, {"name": "add-paper"}],
                    "body": (
                        "### Paper ID, DOI, or URL\n\n2611.01234\n\n"
                        "### Action\n\nread\n\n"
                        "### Understood (optional)\n\n"
                        "Tested $(rm -rf /) && `whoami` $GEMINI_API_KEY\n\n"
                        "### Gaps (optional)\n\n- Why negatives matter?"
                    ),
                }
            }
            out = handle_add_paper_event(
                event,
                self.profile,
                arxiv_client=arxiv,
                s2_client=s2,
                repo_root=root,
                gh_client=gh,
                llm_client=llm,
                now=datetime(2026, 11, 24, 5, 0, tzinfo=UTC),
            )
            self.assertEqual(out.action, "read_saved")
            assert out.note_path is not None
            note_text = (root / out.note_path).read_text(encoding="utf-8")
            self.assertIn("$(rm -rf /)", note_text)
            self.assertEqual(len(read_json(root / "gaps.json")), 1)
            gh.close_issue.assert_called_once_with(11)

        # 2. Read with blank optional fields -> converts to pick and leaves open
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gh = MagicMock()
            event_blank = {
                "issue": {
                    "number": 12,
                    "user": {"login": "AaditJain11", "type": "User"},
                    "labels": [{"name": "scout"}, {"name": "add-paper"}],
                    "body": (
                        "### Paper ID, DOI, or URL\n\nhttps://arxiv.org/abs/2611.01234\n\n"
                        "### Action\n\nread\n\n"
                        "### Understood (optional)\n\n_No response_\n\n"
                        "### Gaps (optional)\n\n_No response_"
                    ),
                }
            }
            out_blank = handle_add_paper_event(
                event_blank,
                self.profile,
                arxiv_client=arxiv,
                s2_client=s2,
                repo_root=root,
                gh_client=gh,
                now=datetime(2026, 11, 24, 5, 0, tzinfo=UTC),
            )
            self.assertEqual(out_blank.action, "read_converted_to_pick")
            gh.update_issue.assert_called_once()
            gh.close_issue.assert_not_called()

        # 3. Non-owner ignored silently
        event_other = {
            "issue": {
                "number": 13,
                "user": {"login": "someone_else", "type": "User"},
                "labels": [{"name": "scout"}, {"name": "add-paper"}],
                "body": "### Paper ID, DOI, or URL\n\n2611.01234\n\n### Action\n\nqueue",
            }
        }
        out_ign = handle_add_paper_event(
            event_other, self.profile, arxiv_client=arxiv, s2_client=s2
        )
        self.assertEqual(out_ign.action, "ignored")

    def test_promote_via_comment_event_updates_queue_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_json_atomic(
                root / "queue.json",
                [{"paper_id": "arxiv:2002.05709", "title": "SimCLR"}],
            )
            gh = MagicMock()
            ev = {
                "action": "created",
                "issue": {
                    "number": 2,
                    "state": "closed",
                    "body": "",
                    "labels": [{"name": "scout"}],
                },
                "comment": {
                    "body": "/promote arxiv:2002.05709 deep",
                    "user": {"login": "AaditJain11", "type": "User"},
                },
            }
            out = handle_issue_comment_event(ev, self.profile, repo_root=root, gh_client=gh)
            self.assertEqual(out.action, "slash_cmd")
            q = read_json(root / "queue.json")
            self.assertTrue(q[0]["promoted"])
            self.assertEqual(q[0]["promoted_role"], "deep")


if __name__ == "__main__":
    unittest.main()
