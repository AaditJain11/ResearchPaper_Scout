# Scout

[![CI](https://github.com/AaditJain11/ResearchPaper_Scout/actions/workflows/ci.yml/badge.svg)](https://github.com/AaditJain11/ResearchPaper_Scout/actions/workflows/ci.yml)

A daily research-reading practice, not another paper feed.

Every morning Scout picks 1 deep read and up to 2 skims for you from real sources (arXiv and Semantic Scholar) and opens a GitHub Issue for each. After you read one, you reply with two short sections: what you understood and what gaps remain. Scout saves your reply as a markdown note, turns your gaps into search queries, and uses them to choose what you read next.

```text
pick  ->  read  ->  reflect (Understood / Gaps)  ->  gaps become queries  ->  next pick
```

Paper feeds stop at "here are papers you might like." Scout makes you write, keeps a notebook, and uses what you wrote to choose the next paper.

## Features

- **Small daily dose.** 1 deep read plus up to 2 skims (configurable). Unread picks expire (skims after 1 day, deep reads after 2 days by default), so nothing piles up.
- **Two-box reflection.** Reply with `## Understood` and `## Gaps`. Plain text, works from your phone. Parsing is forgiving: headings tolerate `#`, `**bold**`, and colons; missing headings are split by an LLM (`gemini-3.5-flash-lite` by default), and your verbatim text is always saved first.
- **Gap-driven path.** Each gap bullet (up to 5 new gaps per note) becomes a typed entry (`prerequisite`, `detail`, or `open_question`; filler/praise returns `none` and is skipped) with three keyword-style search queries. Open gaps feed tomorrow's picks.
- **Four lanes, real sources only.**
  - `gap`: searches built from your open gaps (plus queued papers matching an open gap's concept, tagged `from your queue`)
  - `niche`: fresh arXiv papers (last 7 days, relaxing to 14 days if empty) in your categories and keywords
  - `citation`: references and citations of papers from your last 10 notes
  - `essential`: recent trending work in your fields, plus a foundational classic on Sundays
- **No hallucinated papers.** Candidates come only from arXiv and Semantic Scholar. The LLM ranks and explains; any candidate ID (or gap ID during resolution checks) not in the provided list is dropped.
- **Anti-rabbit-hole.** At least one pick each day must come from outside the gap lane when non-gap candidates exist. Gaps searched twice with no resolution are deprioritized, and gaps open for 21 days are marked `stale` and flagged in the next daily issue.
- **Paste-ready chat prompt.** Each issue includes a collapsed prompt block (three stances: *Explain my gap*, *Challenge my understanding*, *Connect to my past notes*) to paste into your own LLM chat.
- **Bring your own papers.** Log papers you read elsewhere, or queue papers for later, with an issue form (`Add Paper (BYO)`).
- **Zero cost, nothing local.** GitHub Actions does the work, a free Gemini API key does the thinking, and notes are plain markdown in your repo.
- **Degrades gracefully.** If Gemini returns HTTP 429/5xx, Scout retries with `2s / 6s / 15s` backoff before falling back to heuristic ranking (`llm_degraded: true`). If Semantic Scholar fails or rate-limits, the gap lane still runs on arXiv and `essential` falls back to arXiv.

## How it works

1. **Daily workflow (`daily.yml`, `01:30 UTC` / `07:00 IST` by default):**
   expires overdue unread picks, verifies the configured Gemini models exist, retries any notes with `gaps_pending_extraction: true`, marks 21-day-old open gaps as `stale`, gathers candidates from all lanes, ranks and selects picks, merges any `/promote`d queue items, opens issues (idempotent per day and paper ID), and removes picked promoted items from `queue.json`.
2. You read and reply on the issue.
3. **Comment workflow (`on-comment.yml`):**
   saves `notes/YYYY-MM-DD-<paperid>.md`, extracts up to 5 new gaps into `gaps.json`, checks whether your `Understood` text resolves prior open gaps (`high` auto-marks `addressed`, `medium` prompts `/resolve g_N`), posts a confirmation, and closes the issue.
4. Tomorrow's gap lane searches with your open gaps.

All state is committed back to the repo: `notes/`, `gaps.json`, `seen.json`, `queue.json`, `stats.json`, and `runs/`.

## Setup

### 1. Create your repo

Use this repository as a template or fork it, and make it **private** (your notes live here).

### 2. Add secrets

Under **Settings -> Secrets and variables -> Actions**:

| Secret | Required | Notes |
| --- | --- | --- |
| `GEMINI_API_KEY` | Yes | Free key from Google AI Studio. Never commit it or paste it into a chat. |
| `S2_API_KEY` | No | Free Semantic Scholar key. Without it Scout runs under tighter caps (see below) and the citation lane may hit rate limits. |

### 3. Allow workflows to write

Under **Settings -> Actions -> General -> Workflow permissions**, select **Read and write permissions**. Scout commits notes and state, and creates issues and labels.

### 4. Edit `profile.yaml`

At minimum set `owner_github_username` to your GitHub username (only comments and `add-paper` issues from this account are processed). Then adjust your interests, arXiv categories, and keywords. See [Configuration](#configuration).

### 5. Verify before trusting the schedule

1. **Actions -> Scout Dry Run (M1) -> Run workflow.** Prints live candidates in the log between `=== SCOUT DRY-RUN CANDIDATES START ===` and `=== SCOUT DRY-RUN CANDIDATES END ===`.
2. **Actions -> Scout Daily Picks -> Run workflow** with `dry_run` checked. Prints the picks and a sample issue preview between `=== SCOUT DAILY DRY-RUN START ===` and `=== SCOUT DAILY DRY-RUN END ===` without creating issues or mutating state.
3. Run **Scout Daily Picks** again with `dry_run` unchecked to open your first real issues.

Labels (`scout`, `pick`, `deep`, `skim`, `lane:gap`, `lane:niche`, `lane:citation`, `lane:essential`, `expired`, `queued`, `scout-error`) are created automatically on first use.

## Daily use

Open the issue GitHub notifies you about and reply with a comment:

```markdown
## Understood
The paper learns successor features per policy and generalizes by ...

## Gaps
- I don't get why the advantage decomposition holds off-policy
- Not sure how the eigenfunctions are estimated from samples
```

Scout answers with a short confirmation (note path, new gap count, gaps addressed, and any medium-confidence `/resolve` prompts) and closes the issue.

### Reply shortcuts

Use as the entire comment (case-insensitive) on an open `pick` issue:

| Comment | Effect |
| --- | --- |
| `skip` | Close without a note. Recorded in `seen.json` as `skipped` (60-day cooldown). |
| `later` | Move to `queue.json` (never expires), add label `queued`, and close. |
| `no gaps` | Save a minimal note (`understood_empty: true`, no summary written, no gaps, resolution check skipped) and close. |

If `no gaps` is the last non-empty line of a longer comment, everything above it is saved as `Understood` and the `Gaps` section is empty.

### Slash commands

Owner-only, valid on any issue carrying the `scout` label (open or closed):

| Command | Effect |
| --- | --- |
| `/resolve g_N` | Mark a gap `addressed` (use when Scout asks you to confirm). |
| `/drop g_N` | Mark a gap `dropped`. |
| `/boost g_N` | Reopen if stale and prioritize the gap in the next gap lane. |
| `/promote <paper_id> [deep]` | Give a queued paper a guaranteed slot in the next daily run (`skim` by default, or `deep`). Removed from `queue.json` once picked. |

An unknown gap or queued paper ID gets a reply listing the currently valid IDs.

### Editing a note

Edit your comment on an open `pick` issue and Scout updates the same note file in place (keyed by `issue_number` and `paper_id`). Gaps you removed are marked `dropped_by_edit`, new ones are added, and unchanged ones are left untouched. No duplicates are created.

### Bring your own paper

Open **Issues -> New issue -> Add Paper (BYO)** (`.github/ISSUE_TEMPLATE/add-paper.yml`). Provide an arXiv ID, DOI, or URL (`Paper ID, DOI, or URL`) and choose an `Action` (`read` or `queue`):

- `queue`: add to `queue.json`, label `queued`, and close.
- `read`: if you fill in `Understood (optional)` or `Gaps (optional)`, the note and gap pipeline runs immediately and closes the issue. If both are left blank, Scout converts the issue into a `pick` issue and waits for your comment.

Metadata is resolved only from arXiv or Semantic Scholar. If a paper cannot be resolved, Scout comments and leaves the issue open.

## Configuration

Everything personal lives in `profile.yaml`. Nothing is hardcoded.

| Key | Required | What it controls |
| --- | --- | --- |
| `owner_github_username` | Yes | The only GitHub account whose comments and `add-paper` issues Scout acts on. |
| `timezone` | Yes | IANA timezone (for example `Asia/Kolkata`). Validated at startup via `zoneinfo`. |
| `interests`, `level` | Yes | Context given to the ranker. |
| `arxiv_categories` | Yes | arXiv categories to scan (for example `cs.LG`, `stat.ML`, `cs.AI`, `q-fin.ST`). |
| `keywords` | Yes | Used to filter fresh arXiv papers and seed searches. |
| `daily` | Yes | `deep_count`, `skim_count`, `skim_expiry_days`, `deep_expiry_days`. |
| `lanes` | Yes | Weights for `gap`, `niche`, `citation`, and `essential`. |
| `llm` | No | `provider` (`gemini`), `model` (`gemini-3.8-flash`), `lite_model` (`gemini-3.5-flash-lite`), `temperature` (`0.2`), `daily_call_budget` (`25`). |
| `quant_share` | No | Target share of quant-leaning picks (`0.0`–`1.0`, default `0.33`). |
| `blocked_keywords`, `blocked_authors` | No | Excluded from all lanes (default `[]`). |

Invalid config fails loudly at startup (and opens a `scout-error` issue during live daily runs). A startup check also verifies that the configured Gemini models exist before ranking proceeds.

### Schedule

`daily.yml` runs at `30 1 * * *` UTC (`07:00 IST`). Edit the `cron` line in `.github/workflows/daily.yml` to change it. GitHub may start scheduled runs a few minutes late.

### Semantic Scholar limits

| Mode | Calls per run | Gaps searched per run |
| --- | --- | --- |
| No `S2_API_KEY` | 30 (1 request per second) | 3 |
| With `S2_API_KEY` | 60 (1 request per second) | 5 |

## Repository layout

```text
profile.yaml                 your configuration
pyproject.toml               Python 3.11+ project, pytest, and ruff config
requirements.txt             runtime and CI dependencies
gaps.json                    all gaps (open / addressed / dropped / dropped_by_edit / stale)
seen.json                    papers read / skipped / expired (drives cooldowns)
queue.json                   papers saved for later (never expires)
stats.json                   daily counters (picks, notes, expired, skipped, per lane)
notes/                       your notes, one markdown file per paper
runs/                        one JSON log per daily run

scout/
  config.py, store.py        config validation, atomic JSON state
  models.py                  Candidate dataclass
  sources/arxiv.py, s2.py    API clients (backoff, caching, call caps, single-paper lookup)
  candidates.py              gap/niche/citation/essential lanes, dedup, cooldowns, queue pool
  llm.py                     Gemini client (2s/6s/15s retries, JSON repair, budget, model check)
  ranker.py                  ranking, selection rules, hallucination guard, heuristic fallback
  prompts_pack.py            paste-ready chat prompts
  issues.py                  issue rendering, scout:meta block, idempotent creation, GitHub client
  notes.py                   comment parsing, shortcuts, slash commands, note writer
  gaps.py                    extraction, resolution, staleness, edit reconciliation, pending retry
  expiry.py                  closes overdue unread picks
  add_paper.py               bring-your-own-paper handler
  daily.py                   daily orchestrator
  dry_run.py                 M1 candidate preview CLI

.github/workflows/           ci, dry-run, daily, on-comment, on-add-paper
.github/ISSUE_TEMPLATE/      add-paper.yml issue form
tests/                       fixture-based test suite (52 tests)
```

## A note's format

```yaml
---
title: "Successor Feature Sets: Generalizing Successor Representations Across Policies"
authors:
- Kianté Brantley
- Soroush Mehri
- Geoffrey J. Gordon
paper_id: arxiv:2103.02650
url: https://arxiv.org/abs/2103.02650
date_read: '2026-11-25'
lane: gap
why_picked: "Addresses your open gap 'advantage decomposition generalization' (g_2) logged on 2026-11-24."
issue_number: 4
gaps_created:
- g_3
gaps_addressed:
- g_2
gaps_pending_extraction: false
understood_empty: false
---

## Understood

...

## Gaps

- ...
```

Each pick issue also embeds a hidden `<!-- scout:meta {...} -->` HTML comment (paper ID, title, authors, URL, lane, role, pick date, expiry date, gap IDs, why picked) used by the comment and expiry handlers.

Each gap in `gaps.json` records its `id`, `text`, `raw_bullet`, `concept`, `type`, `queries` (3 entries), `status`, `created`, `source_note`, `times_searched`, `picks_triggered`, `addressed_by`, `resolution_confidence`, `stale_since`, and `boosted`.

## Security and privacy

- **Owner-only.** The `on-comment.yml` and `on-add-paper.yml` workflow `if:` conditions check `github.repository_owner`, and the Python code checks `owner_github_username` from `profile.yaml`. Bots, non-owners, and pull requests are ignored silently.
- **No shell injection.** Comment and form text is read from `GITHUB_EVENT_PATH` in Python and never interpolated into shell commands.
- **Prompt-injection guard.** Notes, gap bullets, and abstracts are wrapped in `<<<UNTRUSTED_DATA:...>>>` delimiters and treated as data. LLM output is schema-validated (with one repair retry), and returned paper/gap IDs are checked against the provided lists.
- **Least privilege.** State-mutating workflows (`daily.yml`, `on-comment.yml`, `on-add-paper.yml`) request only `contents: write` and `issues: write` and share concurrency group `scout-state` (`cancel-in-progress: false`). `dry-run.yml` requests `contents: read`.
- **Atomic state.** JSON writes go through a temp file in the same directory, `fsync`, and `os.replace`, so a failed run cannot leave a corrupt file.
- **Privacy.** Keep the repo private. Only the minimum text needed (abstracts, recent note titles, reflection text, and open gaps) is sent to the Gemini API.

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| No issues appeared | Check the **Scout Daily Picks** run log and `runs/<date>.log.json`. Make sure Actions are enabled and workflow permissions are set to read and write. |
| `llm_degraded: true` in a run log | Gemini returned 429/5xx after retries or invalid JSON twice, so the heuristic ranker was used. Usually transient. |
| Citation lane empty | No notes in `notes/` yet, or Semantic Scholar rate limit (HTTP 429). Add an `S2_API_KEY`. |
| Startup says a model is unavailable | A configured model name in `profile.yaml` (`llm.model` or `llm.lite_model`) was retired or is unavailable for your key. Update `llm` in `profile.yaml`. |
| Comment ignored | It wasn't from `owner_github_username`, the issue isn't open and labeled `pick`, or it's on a pull request. (Slash commands work on any `scout`-labeled issue, open or closed.) |
| Note saved but no gaps extracted | The Gemini call failed or `GEMINI_API_KEY` was missing. The note is saved verbatim with `gaps_pending_extraction: true` and retried in the next daily run. |
| Expected paper never shows up | It may be in `seen.json` cooldown (`read`: permanent; `skipped` or `expired`: 60 days), in `queue.json`, or matched by `blocked_keywords` / `blocked_authors`. |
| Red CI | Run `ruff check .` and `pytest -v` locally. |

## Development

Requires Python 3.11+ (`requires-python = ">=3.11"` in `pyproject.toml`).

```bash
pip install -r requirements.txt
ruff check .
pytest -v
```

Tests (52 total) are fixture-based and make no live network calls. To exercise real APIs, use the **Scout Dry Run (M1)** and **Scout Daily Picks** (with `dry_run` checked) workflows in Actions.

To run commands locally:

```bash
export GEMINI_API_KEY=...            # PowerShell: $env:GEMINI_API_KEY="..."
python -m scout.dry_run              # print live candidates
python -m scout.daily --dry-run      # preview picks without creating issues
```

## Roadmap

- **v1 (current):** the full loop — picks, reflection, gaps, gap lane, expiry, queue, `/promote`, bring-your-own-paper.
- **v1.1 (after real daily use):** a notebook site and a `path` page showing the chain `gap -> pick -> note -> new gap` (GitHub Pages from a private repo requires a paid plan), weekly synthesis with recurring gaps, and difficulty calibration.
- **Later:** spaced resurfacing of old notes, connection detection across notes, full-text reading, multi-user support.

## Design principles

1. **The loop is sacred:** features that don't feed `pick -> reflect -> gap -> pick` are deferred.
2. **Real sources only.** The LLM ranks and explains; it never invents candidates.
3. **No backlog.** Unread picks expire; skipping is a valid answer.
4. **Forgiving input.** A note is never rejected for formatting.
5. **Plain files** you can read, diff, and take with you.
6. **Swappable parts:** LLM provider, paper sources, input channel.

## License

Add a license of your choice (for example MIT) before sharing the repo publicly.
