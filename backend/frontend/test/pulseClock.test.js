import test from "node:test";
import assert from "node:assert/strict";
import {refreshDelay,followDay} from "../src/utils/pulseClock.js";
import {createScopedMatchEventController} from "../src/utils/scopedMatchEvents.js";

test("polling has distinct live, close, ordinary, tomorrow and outage budgets",()=>{
  const now=Date.parse("2026-09-07T12:00:00Z");
  const state={date:"2026-09-07",groups:[{matches:[]}]};
  const match={status:"upcoming",kickoff_utc:"2026-09-07T12:19:00Z"};
  assert.equal(refreshDelay(state,now),120000);
  assert.equal(refreshDelay({...state,groups:[{matches:[{warnings:["cached_schedule_unverified"]}]}]},now),20000);
  assert.equal(refreshDelay({...state,date:"2026-09-08"},now),300000);
  state.groups[0].matches.push(match);
  assert.equal(refreshDelay(state,now),30000);
  match.status="live";
  assert.equal(refreshDelay(state,now),15000);
  assert.equal(refreshDelay({...state,failed:true},now),20000);
});

test("hidden tabs pause polling and refresh only on resume",async()=>{
  const doc=new EventTarget(),win=new EventTarget();
  let active=null,calls=0;
  win.setTimeout=fn=>{active=fn;return 1;};
  win.clearTimeout=()=>{active=null;};
  const cache={getSnapshot:()=>({groups:[]}),load:async()=>{calls++;}};
  const stop=followDay(cache,"2026-09-07",doc,win);
  assert.ok(active);
  doc.hidden=true;
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.equal(active,null);
  doc.hidden=false;
  doc.dispatchEvent(new Event("visibilitychange"));
  await Promise.resolve();
  assert.equal(calls,1);
  stop();
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.equal(calls,1);
  assert.equal(active,null);
});

test("an open timeline refetches on score change and retains events when the provider fails",async()=>{
  const game={competition_key:"premier_league",season_key:"2026-2027",id:"mp_match_one",status:"live",home_score:0,away_score:0};
  let calls=0;
  const controller=createScopedMatchEventController(async()=>({ok:true,json:async()=>++calls===1?{events:[{type:"goal"}]}:{events:[],warnings:["unavailable"]}}));
  await controller.toggle(game);
  await controller.refresh([{...game,home_score:1}]);
  assert.equal(calls,2);
  assert.equal(controller.eventProps(game).events.length,1);
  assert.equal(controller.eventProps(game).eventsUnavailable,true);
  controller.dispose();
});
