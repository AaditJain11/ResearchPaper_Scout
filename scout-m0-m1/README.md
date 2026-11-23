# Scout

Gap-driven daily research reading agent running on GitHub Actions.

## Privacy

This repository is intended to be **private**. Your reading notes (`notes/`) and open gaps (`gaps.json`) are stored as plain Markdown and JSON in this repository and are only sent to your configured LLM provider (`gemini`) in the minimal snippets needed for ranking and gap extraction.

## Current Build Status: M0 + M1

- **M0:** Config schema validation (`profile.yaml`), atomic JSON state store (`scout/store.py`), CI workflow (`.github/workflows/ci.yml`).
- **M1:** arXiv and Semantic Scholar API clients (`scout/sources/`), candidate lanes (`niche`, `citation`, `essential`), deduplication, cooldown filtering, and manual dry-run workflow (`.github/workflows/dry-run.yml`).

## Dry-Run Instructions

1. Push this repository to `AaditJain11/scout`.
2. In GitHub, open the **Actions** tab → **Scout Dry Run (M1)** → **Run workflow**.
3. Open the completed run → **dry-run** job → expand **Run candidate dry-run** to view the JSON output between `=== SCOUT DRY-RUN CANDIDATES START ===` and `=== SCOUT DRY-RUN CANDIDATES END ===`.
