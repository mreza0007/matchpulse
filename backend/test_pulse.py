"""Network-free integration checks with disposable databases and fake Telegram credentials."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch, Mock
from urllib.parse import urlencode
import hashlib
import hmac
import json
import os
import tempfile
import time
import unittest

from fastapi.testclient import TestClient
import db_service
import main
import news_delivery
import pulse_service as pulse
import scheduler_service as jobs
import telegram_auth
from migrations.news_v1 import migrate_news_v1
from news_sources import approved_sources, utc_text
from news_parser import parse_feed
from news_ingestion import poll_source
from news_http import FeedResponse
from test_live_notification_scheduler import competition, match, favorite
from test_news_engine import source


def signature(uid=99, seconds=0):
    data = {"user":json.dumps({"id":uid,"first_name":"Demo"}), "auth_date":str(int(time.time())-seconds)}
    key = hmac.new(b"WebAppData",b"fixture-token",hashlib.sha256).digest()
    lines = "\n".join(f"{k}={v}" for k,v in sorted(data.items()))
    return {"X-Telegram-Init-Data":urlencode(dict(data,hash=hmac.new(key,lines.encode(),hashlib.sha256).hexdigest()))}


class PulseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for ctx in (patch.object(db_service, "DB_PATH", Path(directory.name)/"test.db"),
                    patch.dict(os.environ, {"BOT_TOKEN":"fixture-token","MATCHPULSE_ADMIN_IDS":"100","NOTIFICATION_DRY_RUN":"false"}),
                    patch.dict(telegram_auth._BUCKETS, {}, clear=True)):
            ctx.start()
            self.addCleanup(ctx.stop)
        db_service.init_db()
        self.client = TestClient(main.api)
        self.addCleanup(self.client.close)

    def test_auth_and_write_ownership(self):
        self.assertEqual(self.client.get("/user/preferences").status_code,401)
        self.assertEqual(self.client.get("/user/preferences",headers=signature(seconds=22000)).status_code,401)
        bad = signature()
        bad["X-Telegram-Init-Data"] += "&user=1"
        self.assertEqual(self.client.get("/user/preferences",headers=bad).status_code,401)
        self.assertEqual(self.client.get("/news/favorites/1", headers=signature()).status_code,403)
        self.assertEqual(self.client.post("/prediction",json={"telegram_id":1},headers=signature()).status_code,403)
        self.assertEqual(self.client.get("/user/admin", headers=signature()).status_code,403)
        self.assertEqual(self.client.get("/user/admin", headers=signature(100)).status_code,200)
        for path in ("/users","/test-notification/99"):
            self.assertEqual(self.client.get(path,headers=signature()).status_code,404)

    def test_preferences_limits_and_quiet_midnight(self):
        url = "/user/preferences"
        res = self.client.get(url, headers=signature())
        self.assertIn("no-store",res.headers["cache-control"])
        self.assertFalse(res.json()["preferences"]["news"])
        self.assertEqual(self.client.put(url,headers=signature(),json={"cap":True}).status_code,422)
        self.assertEqual(self.client.put(url,headers=signature(),json={"quiet":True,"red":False}).status_code,200)
        now=datetime(2026,1,1,20,45,tzinfo=timezone.utc)
        self.assertFalse(pulse.enabled(99,"goal",now))
        self.assertTrue(pulse.enabled(99,"goal",now+timedelta(hours=12)))
        self.assertFalse(pulse.enabled(99,"red_card",now+timedelta(hours=12)))
        self.assertTrue(pulse.enabled(100,"red_card",now))
        telegram_auth.limit(("fixture",True),1)
        with self.assertRaises(main.HTTPException):
            telegram_auth.limit(("fixture",True),1)

    def test_private_group_access(self):
        url = "/user/groups"
        group = self.client.post(url,headers=signature(),json={"name":"Test"}).json()[0]
        self.assertEqual(self.client.post(url+"/ranking",headers=signature(101),json=group).status_code,404)
        code = {"code":group["code"]}
        self.client.post(url,headers=signature(101),json=code)
        self.assertEqual(pulse.members(99,group["code"]),{99,101})
        self.assertEqual(self.client.post(url+"/ranking",headers=signature(101),json=code).json()["count"],0)
        self.client.post(url,headers=signature(101),json=dict(code,leave=True))
        self.assertEqual(pulse.members(99,group["code"]),{99})

    def test_live_suppression_is_permanent(self):
        pulse.account(99,{"goal":False})
        game=match()
        with patch("scheduler_service.asyncio.run_coroutine_threadsafe") as sent:
            for enabled in (False,True):
                pulse.account(99,{"goal":enabled})
                jobs.send_live_notification_once(None,99,game,"goal","event:1","Goal")
            sent.assert_not_called()
        self.assertTrue(db_service.has_live_notification_been_sent(99,jobs.notification_match_reference(game),"goal","event:1"))

    def test_recovered_date_seeds_before_delivery(self):
        game=match()
        fetch=Mock(return_value={"errors":[{"code":"provider_failure"}],"groups":[]})
        with patch.dict(jobs.scheduler_state,dict(get_daily_matches=fetch,get_competitions=lambda:[competition("premier_league")],
                        recovering_dates=set(),seeded_existing_live_notifications=True,favorite_teams={99:[favorite()]})), \
                patch.object(jobs,"live_discovery_dates",return_value=["2026-10-25"]):
            with self.assertRaises(RuntimeError):
                jobs.discover_generic_notification_matches()
            fetch.return_value={"groups":[{"competition":{"key":"premier_league"},"matches":[game]}],"errors":[]}
            self.assertEqual(jobs.discover_generic_notification_matches(),[])
            self.assertTrue(db_service.has_live_notification_been_sent(99,jobs.notification_match_reference(game),"match_started","phase:kickoff"))
            self.assertEqual(len(jobs.discover_generic_notification_matches()),1)

    def test_lineup_and_prediction_opt_in(self):
        game=match(status="upcoming")
        now=datetime.now(timezone.utc)
        game["kickoff_utc"]=(now+timedelta(minutes=20)).isoformat()
        scope=game["competition_key"],game["season_key"],game["id"]
        with self.assertRaises(main.HTTPException):
            pulse.publish_report(*scope,{"stats":[],"lineups":[{"side":"home","rows":[["A"]]}]})
        pulse.publish_report(*scope,{"stats":[],"lineups":[dict(side=s,rows=[["A"],["B"]*4,["C"]*4,["D"]*2]) for s in ("home","away")]})
        self.assertEqual(pulse.insights(*scope)["lineups"][0]["formation"],"4-4-2")
        pulse.account(99,{"lineup":True,"prediction":True})
        with patch.object(jobs,"send_live_notification_once") as sent:
            jobs.upcoming_alerts(game,[99,100],{},now)
            self.assertEqual([(a.args[1],a.args[3]) for a in sent.call_args_list],[(99,"prediction"),(99,"lineup")])

    def test_standings_replace_snapshot_when_goal_is_overturned(self):
        game=match()
        scope=game["competition_key"],game["season_key"],game["id"]
        event=dict(type="goal",team_side="home",player_name="A",assist_name="B")
        for _ in range(2):
            pulse.capture(game,[event])
        self.assertEqual([x["goals"] for x in pulse.insights(*scope)["leaders"]],[1,0])
        pulse.capture(game,[dict(event,type="var")])
        self.assertEqual(pulse.insights(*scope)["leaders"],[])

    def test_sources_and_ambiguous_aliases(self):
        self.assertEqual(approved_sources(),{})
        with self.assertRaises(ValueError):
            source(aliases=(("United","club-1"),)).validate()
        src=source(format="json",mixed_sports=True,aliases=(("باشگاه نمونه","club-1"),)).validate()
        now=datetime.now(timezone.utc)
        body=json.dumps({"items":[dict(title=t,date_published=utc_text(now),url="https://news.example.invalid/1")
                    for t in ("لیگ والیبال ایران","فوتبال ایران باشگاه نمونه","تمرین تیم ملی")]})
        parsed=parse_feed(src,body.encode(),now)
        self.assertEqual(len(parsed),1)
        self.assertEqual(parsed[0]["teams"],[("premier_league","mp_team_test")])

    def test_no_backfill_no_cross_scope_no_repeat_and_news_cap(self):
        migrate_news_v1(db_service.DB_PATH,backup_confirmed=True)
        for uid,key in ((99,"premier_league"),(100,"la_liga")):
            pulse.account(uid,{"news":True,"cap":1})
            with pulse.connection(True) as db:
                db.execute("INSERT INTO favorite_teams(telegram_id,competition_key,team_id) VALUES (?,?,?)",(uid,key,"mp_team_test"))
        now=datetime.now(timezone.utc)+timedelta(seconds=10)
        src=source(format="json",push_reference="test-only",interval_seconds=60)
        def ingest(stamp,n):
            body=json.dumps({"items":[dict(title=f"Story {i}",date_published=utc_text(stamp),
                url=f"https://news.example.invalid/{i}",team_ids=["club-1"]) for i in n]}).encode()
            self.assertEqual(poll_source(src,now=stamp,fetcher=lambda *_:FeedResponse(200,body,None)),"updated")
        send=Mock()
        with patch("news_sources.NEWS_SOURCES",(src,)):
            ingest(now,[0])
            later=now+timedelta(minutes=2)
            ingest(later,[1,2])
            with pulse.connection() as db:
                stories=list(news_delivery.eligible(db,approved_sources(later),later))
                self.assertEqual(len(stories),2)
            news_delivery.deliver(send,now,lambda:later)
            send.assert_not_called()
            with pulse.connection(True) as db:
                for article in stories:
                    db.execute("INSERT INTO pulse_editorial VALUES (?,?,?)",(article["id"],article["version"],utc_text(later)))
            news_delivery.deliver(send,later,lambda:later)
            send.assert_not_called()
            for minutes in [0,1,16]:
                news_delivery.deliver(send,now,lambda:later+timedelta(minutes=minutes))
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0],99)
