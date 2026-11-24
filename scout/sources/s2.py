"""Semantic Scholar Academic Graph API client with rate limits and budget caps."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

import requests

from scout.models import Candidate

S2_API_BASE = "https://api.semanticscholar.org/graph/v1"
S2_PAPER_FIELDS = (
    "paperId,externalIds,title,authors,abstract,publicationDate,year,venue,"
    "citationCount,url,fieldsOfStudy,tldr"
)
_S2_BACKOFF_SCHEDULE = (3.0, 8.0, 16.0)


class SemanticScholarError(RuntimeError):
    """Raised when Semantic Scholar API requests fail or budget is exhausted."""


class SemanticScholarBudgetExceeded(SemanticScholarError):
    """Raised when the per-run S2 call cap is reached."""


def parse_s2_paper(
    raw: dict[str, Any],
    lane: str = "",
    triggered_by: str | None = None,
) -> Candidate | None:
    """Convert a Semantic Scholar paper JSON dict into a Candidate."""
    if not raw or not raw.get("title"):
        return None

    ext = raw.get("externalIds") or {}
    arxiv_id = ext.get("ArXiv")
    doi = ext.get("DOI")
    s2_id = raw.get("paperId")

    if arxiv_id:
        paper_id = f"arxiv:{arxiv_id}"
    elif doi:
        paper_id = f"doi:{doi}"
    elif s2_id:
        paper_id = f"s2:{s2_id}"
    else:
        return None

    authors = [
        a["name"] for a in (raw.get("authors") or []) if isinstance(a, dict) and a.get("name")
    ]
    published = raw.get("publicationDate") or (
        f"{raw['year']}-01-01" if raw.get("year") else ""
    )
    tldr_obj = raw.get("tldr")
    tldr = tldr_obj.get("text") if isinstance(tldr_obj, dict) else None
    url = raw.get("url") or (
        f"https://arxiv.org/abs/{arxiv_id}"
        if arxiv_id
        else f"https://www.semanticscholar.org/paper/{s2_id}"
    )

    return Candidate(
        paper_id=paper_id,
        source="s2",
        title=" ".join(str(raw.get("title", "")).split()),
        authors=authors,
        abstract=" ".join(str(raw.get("abstract") or "").split()),
        published=str(published)[:10],
        venue=str(raw.get("venue") or ""),
        citation_count=int(raw.get("citationCount") or 0),
        url=url,
        categories=list(raw.get("fieldsOfStudy") or []),
        lane=lane,
        triggered_by=triggered_by,
        tldr=tldr,
        doi=doi,
        arxiv_id=arxiv_id,
    )


def _parse_retry_after(headers: object, default_sec: float) -> float:
    if isinstance(headers, dict):
        raw = headers.get("Retry-After") or headers.get("retry-after")
        if raw is not None:
            try:
                return max(float(raw), default_sec)
            except (TypeError, ValueError):
                pass
    return default_sec


class SemanticScholarClient:
    """Rate-limited, budget-capped, cached Semantic Scholar API client."""

    def __init__(
        self,
        api_key: str | None = None,
        session: requests.Session | None = None,
        min_interval_sec: float = 1.0,
        max_retries: int = 3,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.api_key = api_key.strip() if api_key and api_key.strip() else None
        self.session = session or requests.Session()
        self.min_interval_sec = min_interval_sec
        self.max_retries = max_retries
        self.max_calls = 60 if self.api_key else 30
        self.calls_used = 0
        self.calls_skipped = 0
        self._sleep = sleep_fn
        self._clock = clock_fn
        self._last_request_ts: float | None = None
        self._cache: dict[str, Any] = {}

    def _throttle(self) -> None:
        if self._last_request_ts is not None and self.min_interval_sec > 0:
            elapsed = self._clock() - self._last_request_ts
            if elapsed < self.min_interval_sec:
                self._sleep(self.min_interval_sec - elapsed)
        self._last_request_ts = self._clock()

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        params = params or {}
        cache_key = f"{path}?{json.dumps(params, sort_keys=True)}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        if self.calls_used >= self.max_calls:
            self.calls_skipped += 1
            raise SemanticScholarBudgetExceeded(
                f"S2 per-run call cap reached ({self.max_calls})"
            )

        headers: dict[str, str] = {"User-Agent": "ScoutResearchAgent/0.1"}
        if self.api_key:
            headers["x-api-key"] = self.api_key

        url = f"{S2_API_BASE}{path}"
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            self._throttle()
            self.calls_used += 1
            retry_wait = _S2_BACKOFF_SCHEDULE[min(attempt, len(_S2_BACKOFF_SCHEDULE) - 1)]
            try:
                resp = self.session.get(url, params=params, headers=headers, timeout=30)
                if resp.status_code in (429, 500, 502, 503, 504):
                    retry_wait = _parse_retry_after(getattr(resp, "headers", None), retry_wait)
                    raise SemanticScholarError(f"S2 HTTP {resp.status_code}")
                resp.raise_for_status()
                payload = resp.json()
                self._cache[cache_key] = payload
                return payload
            except (requests.RequestException, ValueError, SemanticScholarError) as exc:
                last_exc = exc
                if attempt < self.max_retries - 1:
                    self._sleep(retry_wait)

        raise SemanticScholarError(
            f"S2 request failed after {self.max_retries} attempts: {last_exc}"
        )

    def search_papers(
        self,
        query: str,
        limit: int = 10,
        min_citation_count: int | None = None,
        year: str | None = None,
        fields_of_study: list[str] | None = None,
        lane: str = "",
        triggered_by: str | None = None,
    ) -> list[Candidate]:
        """Search Semantic Scholar papers by keyword query."""
        if not query.strip():
            return []
        params: dict[str, Any] = {
            "query": query.strip(),
            "limit": limit,
            "fields": S2_PAPER_FIELDS,
        }
        if min_citation_count is not None:
            params["minCitationCount"] = min_citation_count
        if year:
            params["year"] = year
        if fields_of_study:
            params["fieldsOfStudy"] = ",".join(fields_of_study)

        data = self._get_json("/paper/search", params=params)
        results: list[Candidate] = []
        for item in data.get("data") or []:
            cand = parse_s2_paper(item, lane=lane, triggered_by=triggered_by)
            if cand is not None:
                results.append(cand)
        return results

    def get_references(
        self,
        paper_id: str,
        limit: int = 20,
        triggered_by: str | None = None,
    ) -> list[Candidate]:
        """Fetch papers cited by `paper_id`."""
        s2_lookup = paper_id.replace("arxiv:", "ARXIV:").replace("doi:", "DOI:").removeprefix("s2:")
        data = self._get_json(
            f"/paper/{s2_lookup}/references",
            params={"limit": limit, "fields": S2_PAPER_FIELDS},
        )
        results: list[Candidate] = []
        for entry in data.get("data") or []:
            cited = entry.get("citedPaper") if isinstance(entry, dict) else None
            if isinstance(cited, dict):
                cand = parse_s2_paper(cited, lane="citation", triggered_by=triggered_by)
                if cand is not None:
                    results.append(cand)
        return results

    def get_citations(
        self,
        paper_id: str,
        limit: int = 20,
        triggered_by: str | None = None,
    ) -> list[Candidate]:
        """Fetch papers that cite `paper_id`."""
        s2_lookup = paper_id.replace("arxiv:", "ARXIV:").replace("doi:", "DOI:").removeprefix("s2:")
        data = self._get_json(
            f"/paper/{s2_lookup}/citations",
            params={"limit": limit, "fields": S2_PAPER_FIELDS},
        )
        results: list[Candidate] = []
        for entry in data.get("data") or []:
            citing = entry.get("citingPaper") if isinstance(entry, dict) else None
            if isinstance(citing, dict):
                cand = parse_s2_paper(citing, lane="citation", triggered_by=triggered_by)
                if cand is not None:
                    results.append(cand)
        return results

    def get_paper(self, paper_ref: str, lane: str = "byo") -> Candidate | None:
        """Fetch a single paper by arXiv ID, DOI, or Semantic Scholar ID."""
        ref = paper_ref.strip()
        if not ref:
            return None
        lookup = ref.replace("arxiv:", "ARXIV:").replace("doi:", "DOI:").removeprefix("s2:")
        data = self._get_json(f"/paper/{lookup}", params={"fields": S2_PAPER_FIELDS})
        return parse_s2_paper(data, lane=lane)
