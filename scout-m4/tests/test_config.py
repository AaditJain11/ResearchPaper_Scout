"""Tests for scout.config."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scout.config import ConfigError, load_profile


class TestConfig(unittest.TestCase):
    def test_load_repo_profile_yaml(self) -> None:
        cfg = load_profile(Path(__file__).resolve().parent.parent / "profile.yaml")
        self.assertEqual(cfg.owner_github_username, "AaditJain11")
        self.assertEqual(cfg.timezone, "Asia/Kolkata")
        self.assertEqual(cfg.llm.model, "gemini-3.8-flash")
        self.assertEqual(cfg.llm.lite_model, "gemini-3.5-flash-lite")
        self.assertIn("cs.LG", cfg.arxiv_categories)

    def test_missing_file_raises_config_error(self) -> None:
        with self.assertRaises(ConfigError):
            load_profile("/nonexistent/profile.yaml")

    def test_invalid_timezone_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "profile.yaml"
            p.write_text(
                """
owner_github_username: AaditJain11
timezone: Mars/Olympus
interests: [ML]
level: intermediate
arxiv_categories: [cs.LG]
keywords: [rl]
daily:
  deep_count: 1
  skim_count: 2
  skim_expiry_days: 1
  deep_expiry_days: 2
lanes:
  gap: 0.4
  niche: 0.25
  citation: 0.2
  essential: 0.15
""",
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_profile(p)


if __name__ == "__main__":
    unittest.main()
