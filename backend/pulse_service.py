"""Private account features. Public match insights never include account identifiers."""
from collections import Counter
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import json
import secrets
import sqlite3

from fastapi import HTTPException
import db_service
from live_notification_policy import classify_key_moment

TEHRAN = ZoneInfo("Asia/Tehran")
DEFAULTS = dict(kickoff=True, goal=True, disallowed=True, penalty=True, red=True, var=True,
                halftime=True, fulltime=True, lineup=False, news=False, transfers=False,
                prediction=False, quiet=False, quiet_start=23, quiet_end=8, cap=3)
DDL = (
    "pulse_preferences(uid INTEGER PRIMARY KEY, prefs TEXT NOT NULL, since TEXT NOT NULL)",
    "pulse_groups(code TEXT PRIMARY KEY, name TEXT NOT NULL)",
    "pulse_members(code TEXT, uid INTEGER, PRIMARY KEY(code,uid))",
    "pulse_events(scope TEXT, season TEXT, game TEXT, scores TEXT, PRIMARY KEY(scope,season,game))",
    "pulse_reports(scope TEXT, season TEXT, game TEXT, data TEXT, PRIMARY KEY(scope,season,game))",
    "pulse_baseline(source TEXT PRIMARY KEY, config TEXT, stamp TEXT)",
    "pulse_editorial(item TEXT PRIMARY KEY, version TEXT, approved TEXT)",
    "pulse_cooldown(uid INTEGER PRIMARY KEY, until TEXT NOT NULL)",
    "pulse_delivery(uid INTEGER, item TEXT, story TEXT, day TEXT, state TEXT, PRIMARY KEY(uid,item), UNIQUE(uid,story))",
    "pulse_health(service TEXT PRIMARY KEY, failures INTEGER, updated TEXT, last_ok TEXT)",
)


def ensure_tables(conn):
    for definition in DDL:
        conn.execute("CREATE TABLE IF NOT EXISTS " + definition)
    conn.execute("CREATE INDEX IF NOT EXISTS pulse_members_user ON pulse_members(uid)")
    conn.execute("CREATE INDEX IF NOT EXISTS pulse_delivery_day ON pulse_delivery(uid,day)")


@contextmanager
def connection(write=False):
    with closing(db_service.get_connection()) as db, db:
        db.row_factory = sqlite3.Row
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db


def preferences(db, uid):
    row = db.execute("SELECT prefs FROM pulse_preferences WHERE uid=?", (uid,)).fetchone()
    return {**DEFAULTS, **(json.loads(row[0]) if row else {})}


def account(uid, changes=None):
    with connection(changes is not None) as db:
        prefs = preferences(db, uid)
        if changes is not None:
            for key, value in changes.items():
                if key not in DEFAULTS or type(value) is not type(DEFAULTS[key]):
                    raise HTTPException(422, "Invalid preference")
                if type(value) is int and not (1 <= value <= 10 if key == "cap" else 0 <= value <= 23):
                    raise HTTPException(422, "Invalid range")
            prefs.update(changes)
            if prefs["quiet"] and prefs["quiet_start"] == prefs["quiet_end"]:
                raise HTTPException(422, "Quiet hours must differ")
            # A change resets the cutoff so enabling a category never sends its backlog.
            db.execute("INSERT OR REPLACE INTO pulse_preferences VALUES (?,?,?)",
                       (uid, json.dumps(prefs), datetime.now(timezone.utc).isoformat()))
        groups = [dict(row) for row in db.execute("""SELECT code,name FROM pulse_groups
            JOIN pulse_members USING(code) WHERE uid=? ORDER BY name""", (uid,))]
        return {"preferences": prefs, "groups": groups}


def muted(prefs, now):
    hour = now.astimezone(TEHRAN).hour
    start, end = prefs["quiet_start"], prefs["quiet_end"]
    return prefs["quiet"] and (start <= hour < end if start < end else hour >= start or hour < end)


def enabled(uid, kind, now=None):
    key = next((name for prefix, name in (
        ("var_review", "var"), ("penalty", "penalty"), ("red_card", "red"),
        ("goal_disallowed", "disallowed"), ("goal", "goal"), ("match_started", "kickoff"),
        ("match_finished", "fulltime")) if kind.startswith(prefix)), kind)
    with connection() as db:
        prefs = preferences(db, uid)
    return prefs.get(key, True) and not muted(prefs, now or datetime.now(timezone.utc))


def group(uid, name="", code="", leave=False):
    with connection(True) as db:
        if leave:
            db.execute("DELETE FROM pulse_members WHERE uid=? AND code=?", (uid, code))
            db.execute("DELETE FROM pulse_groups WHERE code=? AND NOT EXISTS (SELECT 1 FROM pulse_members WHERE code=?)", (code, code))
            return
        if db.execute("SELECT count(*) FROM pulse_members WHERE uid=?", (uid,)).fetchone()[0] >= 10:
            raise HTTPException(409, "Group limit")
        if name.strip() and not code and 1 <= len(name.strip()) <= 40:
            code = secrets.token_urlsafe(12)
            db.execute("INSERT INTO pulse_groups VALUES (?,?)", (code, name.strip()))
        elif not code or name or not db.execute("SELECT 1 FROM pulse_groups WHERE code=?", (code,)).fetchone():
            raise HTTPException(404, "Invalid group")
        if db.execute("SELECT count(*) FROM pulse_members WHERE code=?", (code,)).fetchone()[0] >= 100:
            raise HTTPException(409, "Group full")
        db.execute("INSERT OR IGNORE INTO pulse_members VALUES (?,?)", (code, uid))


def members(uid, code):
    with connection() as db:
        ids = {row[0] for row in db.execute("SELECT uid FROM pulse_members WHERE code=?", (code,))}
    if uid not in ids:
        raise HTTPException(404, "Group unavailable")
    return ids


def capture(match, events):
    if not isinstance(events,list) or not all(isinstance(e, dict) for e in events):
        return
    if not all(match.get(field) for field in ("competition_key", "season_key", "id")):
        return
    scores = []
    seen = set()
    for event in events:
        event_id = str(event.get("id") or "")
        if event_id and event_id in seen:
            continue
        if event_id:
            seen.add(event_id)
        if classify_key_moment(event) != "goal" or event.get("type") == "own_goal":
            continue
        side = event.get("team_side")
        if side not in ("home", "away"):
            continue
        scores.append((match.get(side+"_team_id"), match.get(side+"_fa") or match.get(side+"_en"),
                       event.get("player_name"), event.get("assist_name")))
    try:
        with connection() as db:
            db.execute("""INSERT INTO pulse_events VALUES (?,?,?,?) ON CONFLICT(scope,season,game)
                DO UPDATE SET scores=excluded.scores WHERE scores<>excluded.scores""",
                       (match["competition_key"], match["season_key"], match["id"], json.dumps(scores)))
    except sqlite3.Error:
        # Optional analytics must not break scoreboard responses.
        return


def insights(scope, season, game):
    goals, assists, teams = Counter(), Counter(), {}
    with connection() as db:
        row = db.execute("SELECT data FROM pulse_reports WHERE scope=? AND season=? AND game=?", (scope, season, game)).fetchone()
        report = json.loads(row[0]) if row else {"stats": [], "lineups": []}
        snapshots = db.execute("SELECT scores FROM pulse_events WHERE scope=? AND season=?", (scope, season)).fetchall()
    for snapshot in snapshots:
        for tid, team, player, assist in json.loads(snapshot[0]):
            if not tid or not team:
                continue
            teams[tid] = team
            if player:
                goals[tid, player] += 1
            if assist:
                assists[tid, assist] += 1
    ranked = sorted(goals.keys() | assists.keys(), key=lambda p: (-goals[p], -assists[p], p))
    top = set(ranked[:20]) | set(sorted(ranked, key=lambda p: -assists[p])[:20])
    report.update(coverage=len(snapshots), leaders=[
        dict(team=teams[tid], player=name, goals=goals[tid, name], assists=assists[tid, name])
        for tid, name in ranked if (tid,name) in top])
    return report


def publish_report(scope, season, game, report):
    def short(s):
        return type(s) is str and 0 < len(s.strip()) <= 60 and "\n" not in s
    try:
        stats, lineups = report["stats"], report["lineups"]
        if not isinstance(stats, list) or not isinstance(lineups, list) or len(stats)>20 or len(lineups)>2:
            raise ValueError()
        for row in stats:
            if set(row) != {"home", "away", "label"} or not all(short(v) for v in row.values()):
                raise ValueError()
        sides = set()
        for team in lineups:
            rows = team["rows"]
            if (not isinstance(rows, list) or not 3 <= len(rows) <= 7 or len(rows[0]) != 1
                    or any(not isinstance(r, list) or not 1 <= len(r) <= 6 or not all(map(short,r)) for r in rows)
                    or sum(map(len,rows)) != 11 or team["side"] not in ("home","away") or team["side"] in sides):
                raise ValueError()
            sides.add(team["side"])
            team["formation"] = "-".join(str(len(r)) for r in rows[1:])
            if set(team) != {"formation","side","rows"}:
                raise ValueError()
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        raise HTTPException(422, "Invalid confirmed report") from None
    with connection(True) as db:
        db.execute("INSERT OR REPLACE INTO pulse_reports VALUES (?,?,?,?)",
                   (scope, season, game, json.dumps(dict(stats=stats, lineups=lineups))))
    return {"ok": True}


def heartbeat(service, ok):
    stamp = datetime.now(timezone.utc).isoformat()
    with connection(True) as db:
        db.execute("""INSERT INTO pulse_health VALUES (?,?,?,?) ON CONFLICT(service) DO UPDATE SET
          failures=CASE WHEN excluded.failures=0 THEN 0 ELSE failures+1 END,updated=excluded.updated,
          last_ok=coalesce(excluded.last_ok,last_ok)""", (service, int(not ok), stamp, stamp if ok else None))
        return db.execute("SELECT failures FROM pulse_health WHERE service=?", (service,)).fetchone()[0]


def metrics():
    with connection() as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return dict(counts={name: db.execute("SELECT count(*) FROM "+name).fetchone()[0] for name in
                    ("users","favorite_teams","predictions","reminders","pulse_groups","news_articles","pulse_events") if name in tables},
                    health=[dict(r) for r in db.execute("SELECT * FROM pulse_health")],
                    sources=[dict(r) for r in db.execute("SELECT source_key,failure_count,last_success_at FROM news_source_state")] if "news_source_state" in tables else [],
                    delivery=dict(db.execute("SELECT state,count(*) FROM pulse_delivery GROUP BY state")))
