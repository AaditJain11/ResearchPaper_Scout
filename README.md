# Scout

Gap-driven daily research reading agent running on GitHub Actions (`AaditJain11/ResearchPaper_Scout`).

## Privacy

This repository is intended to be **private**. Your reading notes (`notes/`) and open gaps (`gaps.json`) are stored as plain Markdown and JSON in this repository and are only sent to your configured LLM provider (`gemini`) in the minimal snippets needed for ranking and gap extraction.

## v1 Complete (M0 – M6)

- **M0:** Config schema validation (`profile.yaml`), atomic JSON state store (`scout/store.py`), CI workflow (`.github/workflows/ci.yml`).
- **M1:** arXiv and Semantic Scholar API clients (`scout/sources/`), candidate lanes (`niche`, `citation`, `essential`), deduplication, cooldown filtering, and `dry-run.yml`.
- **M2:** Gemini REST client (`scout/llm.py` with `gemini-3.8-flash` / `gemini-3.5-flash-lite`, `2s/6s/15s` 429/5xx backoff, JSON repair retry, model verification, prompt-injection delimiters) and ranker (`scout/ranker.py` with anti-hallucination ID guard, lane/quant selection rules, and heuristic fallback).
- **M3:** Paste-ready chat prompt pack (`scout/prompts_pack.py`), GitHub Issue renderer & idempotent creator (`scout/issues.py`), and scheduled + manual daily workflow (`.github/workflows/daily.yml`).
- **M4:** Reflection intake (`scout/notes.py`) and owner-only comment workflow (`.github/workflows/on-comment.yml`).
- **M5:** Gap extraction (`scout/gaps.py`, `gemini-3.5-flash-lite`, 3 keyword queries, 5/note cap, `type: none` skip), hallucination-guarded resolution check (excluding note's own gaps), 21-day staleness, `/resolve` `/drop` `/boost` slash commands, edit reconciliation, pending-extraction retry, and the **gap lane** (arXiv always + S2 fallback + A3 queue pool).
- **M6:** Unread pick expiry (`scout/expiry.py`, 1-day skim / 2-day deep before daily picks), `/promote <paper_id> [deep]`, and Bring-Your-Own-Paper intake (`.github/ISSUE_TEMPLATE/add-paper.yml`, `scout/add_paper.py`, `.github/workflows/on-add-paper.yml`).
