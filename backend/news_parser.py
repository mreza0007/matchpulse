"""Metadata-only RSS/Atom and JSON adapters. Never ingest article bodies."""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
import re
from news_sources import fold
import xml.etree.ElementTree as ET

from news_http import MAX_BYTES
from news_sources import parse_utc, safe_url, utc_text


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain(value, limit):
    parser = PlainText()
    parser.feed(str(value or ""))
    return " ".join(" ".join(parser.parts).split())[:limit]


def parse_feed(source, body, now):
    if len(body) > MAX_BYTES:
        raise ValueError("Feed too large")
    text = body.decode("utf-8-sig")
    if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("Unsafe XML")
    if source.format == "json":
        document = json.loads(text)
        items = document.get("items")
        if not isinstance(items, list):
            raise ValueError("Invalid metadata JSON")
    else:
        root = ET.fromstring(text)
        if root.tag.rsplit("}", 1)[-1] not in {"rss", "feed", "RDF"}:
            raise ValueError("Unsupported feed document")
        def depth(node, level=0):
            if level > 32:
                raise ValueError("Feed too deep")
            for child in node:
                depth(child, level + 1)
        depth(root)
        items = []
        for node in root.iter():
            if node.tag.rsplit("}", 1)[-1] not in {"item", "entry"}:
                continue
            fields, team_ids = {}, []
            for child in node:
                tag = child.tag.rsplit("}", 1)[-1]
                if tag == "category" and child.get("domain", child.get("scheme")) == source.team_domain:
                    team_ids.append(child.get("term") or child.text or "")
                if tag == "link" and child.get("rel", "alternate") == "alternate":
                    fields["url"] = child.get("href") or child.text
                elif tag in {"title", "guid", "id", "pubDate", "published", "description", "summary"}:
                    fields[tag] = child.text
                elif tag == "enclosure" and child.get("type", "").startswith("image/"):
                    fields["image"] = child.get("url")
            items.append({"id": fields.get("guid") or fields.get("id"), "url": fields.get("url"),
                          "title": fields.get("title"), "date_published": fields.get("pubDate") or fields.get("published"),
                          "summary": fields.get("summary") or fields.get("description"),
                          "image": fields.get("image"), "team_ids": team_ids})
    if len(items) > 200:
        raise ValueError("Too many feed entries")
    mappings = {mapping.publisher_id: mapping.targets for mapping in source.team_mappings}
    result = []
    for item in items:
        try:
            if not isinstance(item, dict):
                continue
            url = safe_url(item.get("url"), source.article_hosts, canonical=True)
            original = item["url"]
            headline = plain(item.get("title"), 500)
            guid = item.get("id") or ""
            if not isinstance(guid, (str, int)) or isinstance(guid, bool) or len(str(guid)) > 1024:
                continue
            date = item.get("date_published")
            try:
                published = parse_utc(date)
            except (ValueError, TypeError):
                # Varzesh3 .ir RSS emits timezone-naive ISO 8601 stamps.
                # Interpret this source-specific format as UTC; other
                # publishers must continue supplying explicit timezone data.
                if (source.source_key == "varzesh3" and isinstance(date, str)
                        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}", date)):
                    published = datetime.fromisoformat(date).replace(tzinfo=timezone.utc)
                else:
                    published = parsedate_to_datetime(date)
                    if published.tzinfo is None:
                        raise ValueError("Timezone required")
            if not headline or published > now + timedelta(minutes=5):
                continue
            team_ids = item.get("team_ids", [])
            if not isinstance(team_ids, list) or any(not isinstance(key, str) for key in team_ids):
                raise ValueError("Invalid publisher teams")
            words = " " + fold(headline) + " "
            # The RSS description can identify a club without reproducing it.
            # Keep its text internal to classification, never publish it unless
            # the source has separately authorized summaries.
            context = " " + fold(headline + " " + plain(item.get("summary"), 450)) + " "
            aliased_ids = [identity for alias, identity in source.aliases
                           if " " + fold(alias) + " " in context]
            team_ids = list(dict.fromkeys([*team_ids, *aliased_ids]))
            category = source.category
            if source.mixed_sports:
                if re.search(r"والیبال|بسکتبال|کشتی|فوتسال|هندبال|تنیس|وزنه برداری|واترپلو|ورزش رزمی|دوومیدانی", context):
                    continue
                iran_clubs = r"پرسپولیس|استقلال|سپاهان|تراکتور|فولاد|ملوان|گل گهر|ذوب آهن|خیبر خرم آباد|لیگ برتر ایران"
                foreign_clubs = (r"رئال مادرید|بارسلونا|منچستریونایتد|منچستر یونایتد|منچسترسیتی|"
                                 r"لیورپول|آرسنال|چلسی|بایرن مونیخ|اینترمیلان|یوونتوس|"
                                 r"اتلتیکو مادرید|وینیسیوس|امباپه|هالند|لامین یامال|"
                                 r"لالیگا|بوندسلیگا|سری آ|لیگ قهرمانان اروپا")
                football_context = (r"فوتبال|فوتبالیست|مهاجم|دروازه بان|هافبک|مدافع|"
                                    r"سرمربی|گلزنی|لالیگا|لیگ قهرمانان|جام حذفی|"
                                    r"دیدار|مسابقه|تیم ملی فوتبال")
                if not (aliased_ids or re.search(iran_clubs + "|" + foreign_clubs + "|" + football_context, context)):
                    continue
                mapped_competitions = {competition for identity in team_ids
                                       for competition, _ in mappings.get(identity, ())}
                if ("persian_gulf_pro_league" in mapped_competitions or
                        re.search(iran_clubs + r"|فوتبال ایران|تیم ملی ایران", context)):
                    category = "iran"
                elif (mapped_competitions - {"persian_gulf_pro_league"} or
                      re.search(foreign_clubs + r"|اروپا|انگلیس|ایتالیا|اسپانیا|فرانسه|آلمان", context)):
                    category = "world"
                else:
                    category = source.category
            if re.search(r"ترانسفر|نقل و انتقالات|نقل وانتقالات|انتقال بازیکن|transfer|signing|fichaje", context):
                category = "transfers"
            teams = sorted({target for key in team_ids for target in mappings.get(key, ())})
            image = None
            if source.image_approved and item.get("image"):
                image = safe_url(item["image"], source.image_hosts, canonical=True)
            result.append({"guid": str(guid), "original_url": original,
                           "canonical_url": url, "headline": headline, "published_at": utc_text(published),
                           "summary": plain(item.get("summary"), 500) if source.summary_approved else None,
                           "image_url": image, "teams": teams, "category": category})
        except (ValueError, TypeError, OverflowError, AttributeError):
            continue
    return result
