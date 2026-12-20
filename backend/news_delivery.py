"""Reviewed headlines, explicitly licensed for push. No automatic replay of uncertain sends."""
import hashlib
import json
from datetime import datetime, timezone, timedelta

from news_sources import approved_sources, fold, parse_utc, safe_url, utc_text
from pulse_service import connection, muted, TEHRAN


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def eligible(db, sources, now):
    if not sources:
        return
    rows = db.execute("""SELECT a.*,b.config,b.stamp FROM news_articles a
        JOIN pulse_baseline b ON b.source=a.source_key
        WHERE a.published_at BETWEEN ? AND ? AND a.ingested_at>b.stamp
        ORDER BY a.published_at DESC LIMIT 100""", (utc_text(now-timedelta(hours=2)), utc_text(now)))
    for row in rows:
        source = sources.get(row["source_key"])
        if not source or not source.push_reference.strip() or source.fingerprint()!=row["config"]:
            continue
        teams = [tuple(r) for r in db.execute("""SELECT competition_key,team_id FROM news_article_teams
            WHERE article_id=? ORDER BY competition_key,team_id""", (row["id"],))]
        if not teams or parse_utc(row["published_at"]) <= parse_utc(row["stamp"]):
            continue
        link = safe_url(row["canonical_url"], source.article_hosts, canonical=True)
        version = digest(json.dumps([row["id"], row["config"], row["headline"], row["category"], link, teams]))
        yield dict(id=row["id"], publisher=source.name, headline=row["headline"], url=link,
                   category=row["category"], published=row["published_at"], teams=teams, version=version)


def review(version=None):
    now = datetime.now(timezone.utc)
    with connection(version is not None) as db:
        items = list(eligible(db, approved_sources(now), now))
        if version is not None:
            for item in items:
                if item["version"] == version:
                    db.execute("INSERT OR REPLACE INTO pulse_editorial VALUES (?,?,?)",
                               (item["id"],version,utc_text(now)))
                    return True
            return False
        reviewed = {row[0] for row in db.execute("SELECT version FROM pulse_editorial")}
        return [item for item in items if item["version"] not in reviewed]


def candidates(db, now, started):
    for item in eligible(db, approved_sources(now), now):
        if parse_utc(item["published"]) <= started:
            continue
        if not db.execute("SELECT 1 FROM pulse_editorial WHERE item=? AND version=?",
                          (item["id"],item["version"])).fetchone():
            continue
        rows = db.execute("""SELECT DISTINCT p.uid,p.prefs,p.since FROM pulse_preferences p
          JOIN favorite_teams f ON p.uid=f.telegram_id
          JOIN news_article_teams t ON f.competition_key=t.competition_key AND f.team_id=t.team_id
          WHERE t.article_id=? AND julianday(f.created_at)<julianday(?)""", (item["id"],item["published"]))
        for uid, data, since in rows:
            prefs = json.loads(data)
            key = "transfers" if item["category"] == "transfers" else "news"
            if prefs[key] and not muted(prefs, now) and parse_utc(item["published"]) > parse_utc(since):
                yield uid, item, prefs["cap"]


def deliver(send, started, clock=lambda: datetime.now(timezone.utc)):
    # Reserve under a write lock, then send without holding a SQLite transaction.
    for _ in range(25):
        now = clock()
        day = now.astimezone(TEHRAN).date().isoformat()
        with connection(True) as db:
            for uid, item, cap in candidates(db, now, started):
                if db.execute("SELECT 1 FROM pulse_cooldown WHERE uid=? AND until>?", (uid,utc_text(now))).fetchone():
                    continue
                if db.execute("SELECT count(*) FROM pulse_delivery WHERE uid=? AND day=?", (uid,day)).fetchone()[0] >= cap:
                    continue
                story = digest(fold(item["headline"]))
                if db.execute("INSERT OR IGNORE INTO pulse_delivery VALUES (?,?,?,?,'reserved')",
                              (uid,item["id"],story,day)).rowcount:
                    db.execute("INSERT OR REPLACE INTO pulse_cooldown VALUES (?,?)",
                               (uid,utc_text(now+timedelta(minutes=15))))
                    break
            else:
                return
        with connection() as db:
            valid = any(user == uid and article["version"] == item["version"]
                        for user,article,_ in candidates(db, clock(), started))
        state = "skipped"
        if valid:
            try:
                send(uid, f'{item["publisher"]}\n{item["headline"]}\n{item["url"]}')
                state = "sent"
            except Exception:
                state = "uncertain"
        with connection(True) as db:
            db.execute("UPDATE pulse_delivery SET state=? WHERE uid=? AND item=?", (state,uid,item["id"]))
