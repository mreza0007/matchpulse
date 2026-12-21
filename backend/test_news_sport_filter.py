import unittest
from datetime import datetime, timezone
from news_parser import parse_feed
from news_sources import NewsSource, TeamMapping

NOW=datetime(2026,12,21,12,tzinfo=timezone.utc)
SOURCE=NewsSource(
    "fixture","Fixture","https://example.com/rss",("example.com",),
    ("example.com",), language="fa", category="iran", mixed_sports=True,
    team_domain="matchpulse-reviewed-team-aliases",mapping_review_reference="verified-fixture",
    team_mappings=(TeamMapping("rm",(("la_liga","mp_team_verified"),)),),
    aliases=(("رئال مادرید","rm"),("Real Madrid","rm"))
)

def rss(title,description=""):
    return ("""<rss><channel><item><title>{}</title><link>https://example.com/news/10</link>
      <guid>10</guid><pubDate>Mon, 21 Dec 2026 08:00:00 GMT</pubDate>
      <description>{}</description></item></channel></rss>""".format(title,description)).encode()

class MixedSportParserTests(unittest.TestCase):
    def test_club_in_summary_maps_to_canonical_favorite(self):
        items=parse_feed(SOURCE,rss("مصدومیت ستاره تیم","این بازیکن رئال مادرید در تمرین مصدوم شد"),NOW)
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]["teams"],[("la_liga","mp_team_verified")])
        self.assertEqual(items[0]["category"],"world")
        self.assertIsNone(items[0]["summary"])

    def test_major_club_news_without_generic_football_word(self):
        items=parse_feed(SOURCE,rss("جنجال جدید وینیسیوس در رئال مادرید"),NOW)
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]["category"],"world")

    def test_excludes_nonfootball_even_if_club_is_named(self):
        self.assertEqual(parse_feed(SOURCE,rss("بسکتبال رئال مادرید"),NOW),[])

    def test_persian_club_is_domestic(self):
        items=parse_feed(SOURCE,rss("قرارداد جدید پرسپولیس با بازیکن خارجی"),NOW)
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]["category"],"iran")

if __name__=="__main__":
    unittest.main()
