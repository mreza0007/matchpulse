import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from news_sources import approved_sources, configured_sources


class NewsApprovalFileTests(unittest.TestCase):
    def test_disabled_by_default(self):
        with patch.dict("os.environ", {"NEWS_APPROVALS_FILE": ""}):
            self.assertEqual(approved_sources(), {})
            self.assertFalse(any(source.enabled for source in configured_sources()))

    def test_enabled_without_license_stays_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grants.json"
            path.write_text(json.dumps({"sources": {"varzesh3": {"enabled": True}}}), encoding="utf-8")
            with patch.dict("os.environ", {"NEWS_APPROVALS_FILE": str(path)}):
                self.assertEqual(approved_sources(), {})

    def test_approved_feed_is_headline_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grants.json"
            path.write_text(json.dumps({"sources": {"varzesh3": {
                "enabled": True, "commercial_metadata_approved": True,
                "reviewed_by": "operator", "approval_reference": "contract-ref",
                "approval_expires_at": "2028-12-31T00:00:00Z"
            }}}), encoding="utf-8")
            with patch.dict("os.environ", {"NEWS_APPROVALS_FILE": str(path)}):
                sources = approved_sources(datetime(2026,12,21,tzinfo=timezone.utc))
                self.assertEqual(set(sources), {"varzesh3"})
                self.assertFalse(sources["varzesh3"].summary_approved)
                self.assertFalse(sources["varzesh3"].image_approved)

    def test_reviewed_aliases_link_canonical_team(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grants.json"
            path.write_text(json.dumps({"sources": {"varzesh3": {
                "mapping_review_reference": "operator-team-check",
                "team_mappings": [{"publisher_id": "real_madrid",
                                   "targets": [["la_liga", "mp_team_123456"]]}],
                "aliases": [["رئال مادرید", "real_madrid"],
                            ["Real Madrid", "real_madrid"]]
            }}}), encoding="utf-8")
            with patch.dict("os.environ", {"NEWS_APPROVALS_FILE": str(path)}):
                source = configured_sources()[0]
                self.assertEqual(source.team_mappings[0].targets,
                                 (("la_liga", "mp_team_123456"),))
                self.assertEqual(len(source.aliases), 2)

    def test_unknown_publishers_and_url_overrides_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grants.json"
            for key, grant in (("unknown", {"enabled": True}),
                               ("varzesh3", {"feed_url": "https://evil.example/rss"})):
                path.write_text(json.dumps({"sources": {key: grant}}), encoding="utf-8")
                with patch.dict("os.environ", {"NEWS_APPROVALS_FILE": str(path)}):
                    with self.assertRaises(ValueError):
                        configured_sources()


if __name__ == "__main__":
    unittest.main()
