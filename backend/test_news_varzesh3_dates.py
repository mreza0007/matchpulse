import unittest
from datetime import datetime, timezone
from dataclasses import replace
from news_parser import parse_feed
from news_sources import NEWS_SOURCES

def fixture(date, title="مصدومیت بازیکن رئال مادرید"):
    return (f"""<rss><channel><item>
<title>{title}</title>
<link>https://www.varzesh3.ir/news/2453408/خبر-فوتبال</link>
<guid>2453408</guid>
<pubDate>{date}</pubDate>
</item></channel></rss>""").encode("utf-8")

class Varzesh3RssDateTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,21,10,tzinfo=timezone.utc)
        self.v3=next(s for s in NEWS_SOURCES if s.source_key=="varzesh3")
        self.sky=next(s for s in NEWS_SOURCES if s.source_key=="sky")

    def test_varzesh3_timezone_naive_iso_date_parses_as_utc(self):
        items=parse_feed(self.v3, fixture("2026-12-21T09:41:00"),self.now)
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]["published_at"],"2026-12-21T09:41:00.000000Z")
        self.assertEqual(items[0]["category"],"world")

    def test_other_sources_do_not_accept_missing_timezone(self):
        source=replace(self.sky, article_hosts=("www.varzesh3.ir",),
                       category="world")
        self.assertEqual(parse_feed(source,fixture("2026-12-21T09:41:00"),self.now),[])

    def test_future_varzesh3_timestamp_is_rejected(self):
        self.assertEqual(parse_feed(self.v3,fixture("2026-12-22T09:41:00"),self.now),[])

    def test_different_naive_format_is_rejected(self):
        self.assertEqual(parse_feed(self.v3,fixture("2026-12-21 09:41:00"),self.now),[])

if __name__=="__main__":
    unittest.main()
