"""Daily Scout orchestrator (M5): retry pending -> stale -> gather (+gap lane) -> rank -> issues."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from scout.candidates import gather_candidates
from scout.config import ConfigError, load_profile
from scout.gaps import mark_stale_gaps, retry_pending_extractions
from scout.issues import (
    GitHubClient,
    build_issue_title,
    create_pick_issues_idempotent,
    open_error_issue,
    render_pick_issue_body,
)
from scout.llm import GeminiClient, LLMModelUnavailableError
from scout.ranker import rank_and_select
from scout.sources.arxiv import ArxivClient
from scout.sources.s2 import SemanticScholarClient
from scout.store import read_json, write_json_atomic


def _recent_note_titles(notes_dir: Path, limit: int = 10) -> str:
    if not notes_dir.exists():
        return ""
    files = sorted(
        (p for p in notes_dir.glob("*.md") if p.is_file()),
        key=lambda p: p.name,
        reverse=True,
    )[:limit]
    return "\n".join(f"- {p.stem}" for p in files)


def _append_daily_stats(
    stats_path: Path,
    run_date: str,
    picks_count: int,
    lane_counts: dict[str, int],
) -> None:
    stats = read_json(stats_path, default=[])
    if not isinstance(stats, list):
        stats = []
    existing = next((row for row in stats if row.get("date") == run_date), None)
    entry = {
        "date": run_date,
        "picks": picks_count,
        "notes": int(existing.get("notes", 0)) if existing else 0,
        "expired": int(existing.get("expired", 0)) if existing else 0,
        "skipped": int(existing.get("skipped", 0)) if existing else 0,
        "lanes": lane_counts,
    }
    stats = [row for row in stats if row.get("date") != run_date]
    stats.append(entry)
    write_json_atomic(stats_path, stats)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Scout daily pick pipeline.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Gather and rank candidates without creating issues or mutating state.",
    )
    args = parser.parse_args(argv)

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    gh_token = os.environ.get("GITHUB_TOKEN", "")
    gh_client = (
        GitHubClient(repo=repo, token=gh_token)
        if (repo and gh_token and not args.dry_run)
        else None
    )

    try:
        profile = load_profile("profile.yaml")
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr)
        if gh_client is not None:
            open_error_issue(gh_client, "Invalid profile.yaml", str(exc))
        return 1

    tz = ZoneInfo(profile.timezone)
    now_local = datetime.now(tz)
    today_date = now_local.date()
    today_str = today_date.isoformat()

    llm_client: GeminiClient | None = None
    gemini_key = os.environ.get("GEMINI_API_KEY")
    model_check_error: str | None = None
    if gemini_key:
        candidate_llm = GeminiClient(api_key=gemini_key, config=profile.llm)
        try:
            candidate_llm.verify_models()
            llm_client = candidate_llm
        except LLMModelUnavailableError as exc:
            model_check_error = str(exc)
            print(f"LLM MODEL CHECK FAILED: {exc}", file=sys.stderr)
            if gh_client is not None:
                open_error_issue(gh_client, "Gemini model check failed", str(exc))
            return 1

    # M5: retry pending extractions first (skipped in dry-run to avoid mutating repo)
    retried_notes: list[str] = []
    if not args.dry_run:
        retried_notes = retry_pending_extractions(
            notes_dir=Path("notes"),
            gaps_path=Path("gaps.json"),
            llm_client=llm_client,
            today=today_date,
        )

    gaps = read_json("gaps.json", default=[])
    if not isinstance(gaps, list):
        gaps = []
    seen = read_json("seen.json", default=[])
    queue = read_json("queue.json", default=[])

    # M5: mark 21+ day open gaps as stale
    stale_gaps = mark_stale_gaps(gaps, today_date)

    arxiv_client = ArxivClient()
    s2_client = SemanticScholarClient(api_key=os.environ.get("S2_API_KEY"))

    gather_res = gather_candidates(
        profile=profile,
        seen_records=seen,
        queue_records=queue,
        arxiv_client=arxiv_client,
        s2_client=s2_client,
        notes_dir="notes",
        now=now_local,
        gaps=gaps,
    )

    if not gather_res.candidates:
        msg = f"No candidates gathered on {today_str}. Failures: {gather_res.failures}"
        print(msg, file=sys.stderr)
        if gh_client is not None and gather_res.failures:
            open_error_issue(gh_client, f"No candidates on {today_str}", msg)
        return 1 if gather_res.failures else 0

    notes_summary = _recent_note_titles(Path("notes"))
    ranking = rank_and_select(
        candidates=gather_res.candidates,
        profile=profile,
        open_gaps=gaps,
        notes_summary=notes_summary,
        llm_client=llm_client,
        now=now_local,
    )

    # M5: record picks_triggered on gaps that produced a selected pick
    gaps_by_id = {str(g.get("id")): g for g in gaps}
    for pick in ranking.picks:
        if pick.candidate.lane == "gap" and pick.candidate.triggered_by:
            gap = gaps_by_id.get(pick.candidate.triggered_by)
            if gap is not None:
                triggered = list(gap.get("picks_triggered") or [])
                if pick.candidate.paper_id not in triggered:
                    triggered.append(pick.candidate.paper_id)
                gap["picks_triggered"] = triggered
                gap["boosted"] = False

    run_log: dict[str, Any] = {
        "date": today_str,
        "dry_run": args.dry_run,
        "models": {"ranker": profile.llm.model, "lite": profile.llm.lite_model},
        "retried_pending_notes": retried_notes,
        "gaps_searched": gather_res.gaps_searched,
        "stale_gap_ids": [g.get("id") for g in stale_gaps],
        "total_candidates": len(gather_res.candidates),
        "lane_counts": gather_res.lane_counts,
        "s2_calls_used": gather_res.s2_calls_used,
        "s2_calls_skipped": gather_res.s2_calls_skipped,
        "api_failures": gather_res.failures,
        "llm_used": ranking.llm_used,
        "llm_degraded": ranking.llm_degraded,
        "llm_calls_used": llm_client.calls_used if llm_client else 0,
        "dropped_hallucinated_ids": ranking.dropped_hallucinated_ids,
        "ranking_notes": ranking.notes,
        "model_check_error": model_check_error,
        "picks": [
            {
                "role": p.role,
                "paper_id": p.candidate.paper_id,
                "lane": p.candidate.lane,
                "triggered_by": p.candidate.triggered_by,
                "score": p.score,
                "title": p.candidate.title,
                "why_picked": p.why_picked,
                "url": p.candidate.url,
            }
            for p in ranking.picks
        ],
    }

    if args.dry_run:
        print("=== SCOUT DAILY DRY-RUN START ===")
        print(json.dumps(run_log, indent=2, ensure_ascii=False))
        print("=== SCOUT DAILY DRY-RUN END ===")
        if ranking.picks:
            preview = render_pick_issue_body(
                ranking.picks[0],
                pick_date=today_date,
                profile=profile,
                open_gaps=gaps,
                notes_summary=notes_summary,
                stale_gaps=stale_gaps,
            )
            print("\n=== SAMPLE DEEP ISSUE PREVIEW ===")
            print(f"TITLE: {build_issue_title(ranking.picks[0])}\n")
            print(preview[:1800])
        return 0

    if gh_client is None:
        print(
            "ERROR: GITHUB_REPOSITORY and GITHUB_TOKEN are required for non-dry-run.",
            file=sys.stderr,
        )
        return 1

    created, skipped = create_pick_issues_idempotent(
        picks=ranking.picks,
        pick_date=today_date,
        profile=profile,
        open_gaps=gaps,
        gh_client=gh_client,
        notes_summary=notes_summary,
        stale_gaps=stale_gaps,
    )
    run_log["issues_created"] = [i.get("number") for i in created]
    run_log["issues_skipped_duplicate"] = skipped

    pick_lanes: dict[str, int] = {}
    for p in ranking.picks:
        pick_lanes[p.candidate.lane] = pick_lanes.get(p.candidate.lane, 0) + 1

    write_json_atomic(Path("gaps.json"), gaps)
    write_json_atomic(Path("runs") / f"{today_str}.log.json", run_log)
    _append_daily_stats(Path("stats.json"), today_str, len(created), pick_lanes)

    print(
        f"Created {len(created)} pick issues (skipped {len(skipped)} duplicates). "
        f"Gaps searched: {gather_res.gaps_searched}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
