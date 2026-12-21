import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from news_sources import approved_sources, configured_sources


class NewsLinkOnlyTests(unittest.TestCase):
    def test_opt_in_is_required_and_bbc_excluded(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"grants.json"
            path.write_text(json.dumps({"sources": {
                "varzesh3": {"enabled": True, "link_only_noncommercial": True},
                "sky": {"enabled": True, "link_only_noncommercial": True},
                "bbc": {"enabled": True, "link_only_noncommercial": True}
            }}),encoding="utf-8")
            with patch.dict("os.environ", {"NEWS_APPROVALS_FILE": str(path),
                                            "NEWS_NONCOMMERCIAL_LINKS": ""}):
                self.assertEqual(approved_sources(), {})
            with patch.dict("os.environ", {"NEWS_APPROVALS_FILE": str(path),
                                            "NEWS_NONCOMMERCIAL_LINKS": "1",
                                            "MATCHPULSE_COMMERCIAL_MODE": "0"}):
                self.assertEqual(set(approved_sources()), {"varzesh3", "sky"})
            with patch.dict("os.environ", {"NEWS_APPROVALS_FILE": str(path),
                                            "NEWS_NONCOMMERCIAL_LINKS": "1",
                                            "MATCHPULSE_COMMERCIAL_MODE": "1"}):
                self.assertEqual(approved_sources(), {})

    def test_link_only_cannot_grant_images_summaries_or_push(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"grants.json"
            path.write_text(json.dumps({"sources": {
                "varzesh3": {"enabled": True, "link_only_noncommercial": True,
                             "image_approved": True, "summary_approved": True,
                             "push_reference": "unreviewed"}
            }}),encoding="utf-8")
            with patch.dict("os.environ", {"NEWS_APPROVALS_FILE": str(path),
                                            "NEWS_NONCOMMERCIAL_LINKS": "1"}):
                self.assertEqual(approved_sources(), {})


if __name__ == "__main__":
    unittest.main()
