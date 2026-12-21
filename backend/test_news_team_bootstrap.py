import json
from pathlib import Path
import tempfile
import unittest
from news_team_bootstrap import build_alias_config, apply_to_approvals
from news_sources import configured_sources
from unittest.mock import patch

class CanonicalTeamBootstrapTests(unittest.TestCase):
    def test_real_madrid_resolves_only_to_api_identity(self):
        def get(path):
            return {"teams":[
                {"id":439,"team_id":"mp_team_abc123","name_fa":"رئال مادرید","name_en":"Real Madrid"},
                {"id":"mp_team_abc124","name_fa":"بارسلونا","name_en":"Barcelona"},
                {"id":"provider_8","name_fa":"جعلی","name_en":"Fake"}
            ]}
        config,errors=build_alias_config(get,scopes=[("la_liga","2026-2027")])
        self.assertEqual(errors,[])
        aliases=dict(config["aliases"])
        mapping={m["publisher_id"]:m["targets"] for m in config["team_mappings"]}
        self.assertEqual(mapping[aliases["رئال مادرید"]],[("la_liga","mp_team_abc123")])
        self.assertEqual(mapping[aliases["Real Madrid"]],[("la_liga","mp_team_abc123")])
        self.assertNotIn("Fake",aliases)

    def test_manifest_keeps_license_disabled(self):
        with tempfile.TemporaryDirectory() as temp:
            target=Path(temp)/"grants.json"
            target.write_text(json.dumps({"sources":{"varzesh3":{"enabled":False},
                                                      "sky":{"enabled":False}}}),encoding="utf-8")
            config, _ = build_alias_config(
                lambda _:{"teams":[{"id":"mp_team_abc123","name_fa":"رئال مادرید","name_en":"Real Madrid"}]},
                scopes=[("la_liga","2026-2027")])
            apply_to_approvals(str(target),config)
            with patch.dict("os.environ",{"NEWS_APPROVALS_FILE":str(target)}):
                sources=configured_sources()
            self.assertFalse(sources[0].enabled)
            self.assertTrue(sources[0].team_mappings)
            self.assertTrue((Path(temp)/"grants.json.before-aliases").is_file())

if __name__=="__main__":
    unittest.main()
