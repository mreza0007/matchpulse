import { useEffect, useMemo, useState } from "react";
import { useCompetitionMetadata } from "../hooks/useCompetitionMetadata.js";
import { useDailyMatches, useTehranCalendarDates } from "../hooks/useDailyMatches.js";
import { useScopedMatchEvents } from "../hooks/useScopedMatchEvents.js";
import CompetitionMatchGroup from "../components/competitions/CompetitionMatchGroup.jsx";
import { MatchLine, Spotlight, DayStatus } from "../components/matches/Pitch.jsx";
import { isLiveMatch } from "../utils/matches.js";
import { getKickoffTime } from "../utils/dates.js";

export default function HomePage({ lang, t, favoriteProps: actions }) {
  const competitions = useCompetitionMetadata();
  const dates = useTehranCalendarDates();
  const today = useDailyMatches(dates.today);
  const tomorrow = useDailyMatches(dates.tomorrow);
  const matchEvents = useScopedMatchEvents();
  const [filter,setFilter] = useState("all");
  const fa = lang === "fa";
  const todayMatches = useMemo(()=>today.groups.flatMap(g=>g.matches),[today.groups]);
  const all = useMemo(()=>[...todayMatches,...tomorrow.groups.flatMap(g=>g.matches)],[todayMatches,tomorrow.groups]);
  useEffect(()=>{ void matchEvents.refresh(all); },[matchEvents,all]);
  const favorite = m=>["home","away"].some(side=>actions.favoriteIdentityKeys.has(m.competition_key+":"+m[side+"_team_id"]));
  const live = todayMatches.filter(isLiveMatch);
  const featured = filter==="mine" ? live.filter(favorite) : live;
  const byTime = (a,b)=>getKickoffTime(a)-getKickoffTime(b);
  const next = all.filter(m=>m.status==="upcoming" && (filter!=="mine" || favorite(m))).sort(byTime);
  const hero = featured.find(favorite) || featured[0] || (filter!=="live" && (next.find(favorite) || next[0] ||
    todayMatches.filter(m=>m.status==="finished" && (filter!=="mine" || favorite(m))).sort(byTime).at(-1)));
  const renderMatch = match => <MatchLine key={match.id} match={match} competition={competitions[match.competition_key]}
    actions={actions} lang={lang} t={t} {...matchEvents.eventProps(match)}/>;
  const matchFilter = m=>filter === "all" || (filter==="live" ? isLiveMatch(m) : favorite(m));
  const any = filter==="live" ? live.length>0 : all.some(matchFilter);
  const title = competitions[hero?.competition_key];
  const heading = new Intl.DateTimeFormat(fa?"fa-IR":"en-GB",{timeZone:"Asia/Tehran",weekday:"long",day:"numeric",month:"long"}).format(new Date());
  function day(result,label) {
    const groups = result.groups.map(g=>({...g,matches:g.matches.filter(matchFilter)})).filter(g=>g.matches.length)
      .sort((a,b)=>Number(b.matches.some(favorite))-Number(a.matches.some(favorite)));
    if (!groups.length && !result.failed && filter!=="all") return null;
    return <section className="mp-day"><h2>{label}</h2>
      <DayStatus result={result} lang={lang} t={t} empty={fa?"در رقابت‌های تحت پوشش این روز بازی نداریم.":"No fixtures in covered competitions for this day."}>
        {groups.map(group=><CompetitionMatchGroup group={group} lang={lang} openLeague={actions.openLeague} key={group.competition.key}>
          {(group.matches || []).map((match) => renderMatch(match))}
        </CompetitionMatchGroup>)}
      </DayStatus>
    </section>;
  }
  return <div className="home-page mp-page">
    <div className="mp-heading"><h1>{fa?"فوتبال امروز":"Matchday"}</h1><span>{heading}</span></div>
    {hero && <Spotlight match={hero} openMatch={actions.openMatch} lang={lang} t={t}
      league={(fa ? title?.name_fa : title?.name_en) || title?.name_fa || hero.stage}/>}
    {!hero && filter==="all" && !today.loading && !today.failed && !tomorrow.failed && !tomorrow.loading &&
      <button className="mp-feature mp-empty" onClick={()=>actions.openLeague("")}><strong>{fa?"برنامه لیگ‌ها":"Explore competitions"}</strong>
        <span>{fa?"بازی بعدی تیمت رو پیدا کن":"Find your team’s next fixture"}</span></button>}
    <div className="mp-switch">{[["all",fa?"همه بازی‌ها":"All games"],["live",fa?"زنده":"Live"],["mine",fa?"تیم‌های من":"My teams"]].map(([key,label])=>
      <button key={key} type="button" aria-pressed={filter===key} onClick={()=>{matchEvents.resetSelection();setFilter(key);}}>
        {label} {key==="live" && <b>{live.length.toLocaleString(fa?"fa":"en")}</b>}</button>)}</div>
    {today.loading && !today.hasPayload ? <div className="mp-skeleton"/>:day(today,t.today)}
    {filter!=="live" && (tomorrow.loading && !tomorrow.hasPayload ? <div className="mp-skeleton"/>:day(tomorrow,t.tomorrow))}
    {!any && !today.loading && !today.failed && filter!=="all" && (filter==="live" || (!tomorrow.failed && !tomorrow.loading)) &&
      <div className="mp-message">{filter==="live"?(fa?"فعلاً بازی زنده‌ای نداریم.":"No matches are live right now."):
        (fa?"برای تیم‌های محبوبت بازی‌ای در این دو روز پیدا نشد.":"No favourite fixtures today or tomorrow.")}
        <button onClick={()=>actions.openLeague("")}>{t.competitionsPage}</button></div>}
  </div>;
}
