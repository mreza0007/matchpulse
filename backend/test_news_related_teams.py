import unittest
from datetime import datetime, timezone
from news_parser import parse_feed
from news_sources import NewsSource, TeamMapping

class NewsRelatedTeamsTests(unittest.TestCase):
    def test_injury_headline_maps_reviewed_team_without_the_word_football(self):
        source=NewsSource(
            "fixture", "Fixture", "https://example.com/feed.xml",
            ("example.com",), ("example.com",), language="fa",
            mixed_sports=True, team_domain="example-team-id",
            mapping_review_reference="manual-review-fixture",
            team_mappings=(TeamMapping("rm", (("la_liga","mp_team_test"),)),),
            aliases=(("رئال مادرید", "rm"),("Real Madrid","rm")),
        )
        rss='''<rss><channel><item><title>مصدومیت بازیکن رئال مادرید</title>
          <link>https://example.com/news/injury</link>
          <guid>injury-1</guid><pubDate>Mon, 21 Dec 2026 08:00:00 GMT</pubDate>
          </item></channel></rss>'''
        records=parse_feed(source,rss.encode(),datetime(2026,12,21,12,tzinfo=timezone.utc))
        self.assertEqual(len(records),1)
        self.assertEqual(records[0]["category"],"world")
        self.assertEqual(records[0]["teams"],[("la_liga","mp_team_test")])

    def test_other_sport_not_falsely_attached(self):
        source=NewsSource(
            "fixture", "Fixture", "https://example.com/feed.xml",
            ("example.com",), ("example.com",), language="fa",
            mixed_sports=True, team_domain="example-team-id",
            mapping_review_reference="manual-review-fixture",
            team_mappings=(TeamMapping("rm", (("la_liga","mp_team_test"),)),),
            aliases=(("رئال مادرید", "rm"),),
        )
        rss='''<rss><channel><item><title>بسکتبال رئال مادرید</title>
          <link>https://example.com/news/basketball</link>
          <guid>basket-1</guid><pubDate>Mon, 21 Dec 2026 08:00:00 GMT</pubDate>
          </item></channel></rss>'''
        self.assertEqual(parse_feed(source,rss.encode(),datetime(2026,12,21,12,tzinfo=timezone.utc)),[])

if __name__=="__main__":
    unittest.main()
