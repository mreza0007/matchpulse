"""Read-only feed diagnostics: does not ingest content or bypass approvals.

Use after validating publisher robots/terms. Prints counts, dates, and failures;
does not persist article content, print full articles, or send Telegram messages.
"""
from datetime import datetime, timezone
import json
from news_http import fetch_feed
from news_parser import parse_feed
from news_sources import NEWS_SOURCES


def probe_sources(fetcher=fetch_feed, now=None):
    timestamp = now or datetime.now(timezone.utc)
    result = []
    for source in NEWS_SOURCES:
        entry = {"source": source.source_key, "url": source.feed_url}
        try:
            response = fetcher(source)
            entry["http"] = response.status
            if response.status != 200:
                entry["status"] = "unavailable"
            else:
                items = parse_feed(source, response.body, timestamp)
                entry["status"] = "ok"
                entry["articles"] = len(items)
                entry["latest_published"] = max(
                    (item["published_at"] for item in items), default=None)
                entry["teams_mapped"] = sum(bool(item["teams"]) for item in items)
        except Exception as error:
            entry["status"] = "error"
            entry["reason"] = type(error).__name__
        result.append(entry)
    return result


if __name__ == "__main__":
    print(json.dumps(probe_sources(), ensure_ascii=False, indent=2))
