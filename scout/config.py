"""Configuration loader and schema validator for profile.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml


class ConfigError(ValueError):
    """Raised when profile.yaml is missing or fails schema validation."""


@dataclass(frozen=True)
class DailyConfig:
    deep_count: int
    skim_count: int
    skim_expiry_days: int
    deep_expiry_days: int


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    model: str
    lite_model: str
    temperature: float = 0.2
    daily_call_budget: int = 25


@dataclass(frozen=True)
class ProfileConfig:
    owner_github_username: str
    timezone: str
    interests: list[str]
    level: str
    arxiv_categories: list[str]
    keywords: list[str]
    daily: DailyConfig
    lanes: dict[str, float]
    llm: LLMConfig
    quant_share: float = 0.33
    blocked_keywords: list[str] = field(default_factory=list)
    blocked_authors: list[str] = field(default_factory=list)


_REQUIRED_TOP_KEYS = (
    "owner_github_username",
    "timezone",
    "interests",
    "level",
    "arxiv_categories",
    "keywords",
    "daily",
    "lanes",
)

_REQUIRED_DAILY_KEYS = (
    "deep_count",
    "skim_count",
    "skim_expiry_days",
    "deep_expiry_days",
)

_EXPECTED_LANES = ("gap", "niche", "citation", "essential")


def _require_non_empty_str(data: dict[str, Any], key: str, ctx: str = "profile.yaml") -> str:
    val = data.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ConfigError(f"{ctx}: '{key}' must be a non-empty string")
    return val.strip()


def _require_str_list(
    data: dict[str, Any], key: str, allow_empty: bool = False, ctx: str = "profile.yaml"
) -> list[str]:
    val = data.get(key)
    if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
        raise ConfigError(f"{ctx}: '{key}' must be a list of non-empty strings")
    if not allow_empty and len(val) == 0:
        raise ConfigError(f"{ctx}: '{key}' must not be empty")
    return [x.strip() for x in val]


def _require_non_neg_int(data: dict[str, Any], key: str, ctx: str) -> int:
    val = data.get(key)
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ConfigError(f"{ctx}: '{key}' must be a non-negative integer")
    return val


def load_profile(path: str | Path = "profile.yaml") -> ProfileConfig:
    """Load and validate profile.yaml, raising ConfigError on any violation."""
    profile_path = Path(path)
    if not profile_path.exists():
        raise ConfigError(f"Config file not found: {profile_path}")

    try:
        raw = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {profile_path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError(f"{profile_path}: top-level value must be a mapping")

    for key in _REQUIRED_TOP_KEYS:
        if key not in raw:
            raise ConfigError(f"{profile_path}: missing required key '{key}'")

    owner = _require_non_empty_str(raw, "owner_github_username")
    tz_name = _require_non_empty_str(raw, "timezone")
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ConfigError(f"{profile_path}: invalid IANA timezone '{tz_name}'") from exc

    interests = _require_str_list(raw, "interests")
    level = _require_non_empty_str(raw, "level")
    arxiv_categories = _require_str_list(raw, "arxiv_categories")
    keywords = _require_str_list(raw, "keywords")

    daily_raw = raw.get("daily")
    if not isinstance(daily_raw, dict):
        raise ConfigError(f"{profile_path}: 'daily' must be a mapping")
    for key in _REQUIRED_DAILY_KEYS:
        if key not in daily_raw:
            raise ConfigError(f"{profile_path}: daily.{key} is required")

    daily = DailyConfig(
        deep_count=_require_non_neg_int(daily_raw, "deep_count", "profile.yaml daily"),
        skim_count=_require_non_neg_int(daily_raw, "skim_count", "profile.yaml daily"),
        skim_expiry_days=_require_non_neg_int(daily_raw, "skim_expiry_days", "profile.yaml daily"),
        deep_expiry_days=_require_non_neg_int(daily_raw, "deep_expiry_days", "profile.yaml daily"),
    )
    if daily.deep_count + daily.skim_count == 0:
        raise ConfigError(
            "profile.yaml daily: at least one of deep_count or skim_count must be > 0"
        )

    lanes_raw = raw.get("lanes")
    if not isinstance(lanes_raw, dict):
        raise ConfigError(f"{profile_path}: 'lanes' must be a mapping")
    lanes: dict[str, float] = {}
    for lane in _EXPECTED_LANES:
        if lane not in lanes_raw:
            raise ConfigError(f"{profile_path}: lanes.{lane} is required")
        weight = lanes_raw[lane]
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or weight < 0:
            raise ConfigError(f"{profile_path}: lanes.{lane} must be a non-negative number")
        lanes[lane] = float(weight)

    llm_raw = raw.get("llm", {})
    if not isinstance(llm_raw, dict):
        raise ConfigError(f"{profile_path}: 'llm' must be a mapping")
    llm = LLMConfig(
        provider=_require_non_empty_str(
            {"provider": llm_raw.get("provider", "gemini")}, "provider", "profile.yaml llm"
        ),
        model=_require_non_empty_str(
            {"model": llm_raw.get("model", "gemini-3.8-flash")}, "model", "profile.yaml llm"
        ),
        lite_model=_require_non_empty_str(
            {"lite_model": llm_raw.get("lite_model", "gemini-3.5-flash-lite")},
            "lite_model",
            "profile.yaml llm",
        ),
        temperature=float(llm_raw.get("temperature", 0.2)),
        daily_call_budget=int(llm_raw.get("daily_call_budget", 25)),
    )

    quant_share = raw.get("quant_share", 0.33)
    if (
        isinstance(quant_share, bool)
        or not isinstance(quant_share, (int, float))
        or not (0.0 <= float(quant_share) <= 1.0)
    ):
        raise ConfigError(f"{profile_path}: 'quant_share' must be between 0.0 and 1.0")

    blocked_keywords = (
        _require_str_list(raw, "blocked_keywords", allow_empty=True)
        if "blocked_keywords" in raw
        else []
    )
    blocked_authors = (
        _require_str_list(raw, "blocked_authors", allow_empty=True)
        if "blocked_authors" in raw
        else []
    )

    return ProfileConfig(
        owner_github_username=owner,
        timezone=tz_name,
        interests=interests,
        level=level,
        arxiv_categories=arxiv_categories,
        keywords=keywords,
        daily=daily,
        lanes=lanes,
        llm=llm,
        quant_share=float(quant_share),
        blocked_keywords=blocked_keywords,
        blocked_authors=blocked_authors,
    )
