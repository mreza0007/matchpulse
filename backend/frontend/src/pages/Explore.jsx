import {useEffect, useRef, useState} from "react";
import {API_BASE_URL, request} from "../api/client.js";
import {fetchCompetitionSeasonMatches} from "../api/football.js";
import {useCompetitionMetadata} from "../hooks/useCompetitionMetadata.js";
import {useDailyMatches, useTehranCalendarDates} from "../hooks/useDailyMatches.js";
import {useScopedMatchEvents} from "../hooks/useScopedMatchEvents.js";
import {getMatchScore, getMatchStatus} from "../utils/matches.js";
import {getKickoffTime, getMatchDateKey, formatTehranMatchDateTime} from "../utils/dates.js";
import {getLocalizedTeamName} from "../utils/teams.js";
import {favoriteControl} from "../utils/favorites.js";
import {Crest, Spotlight} from "../components/matches/Pitch.jsx";
import EventRow from "../components/matches/EventRow.jsx";
import UiIcon from "../components/layout/UiIcon.jsx";

const fold = text=>String(text||"").toLowerCase().replace(/ي/g,"ی").replace(/ك/g,"ک").replace(/[\s‌-]/g,"");
const title = (c,fa)=> (fa?c?.name_fa:c?.name_en) || c?.name_fa || c?.name_en;
const sides=["home","away"];
const hasTeam=(m,id)=>id!=null && sides.some(s=>String(m[s+"_team_id"])===String(id));

function Season({scope,season,children,t}) {
  const [matches,setMatches]=useState(null);
  const [attempt,retry]=useState(0);
  useEffect(()=>{
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),18000);
    let active=true;
    fetchCompetitionSeasonMatches(scope,season,{signal:controller.signal}).then(async r=>{
      const data=await r.json();
      if(!r.ok || !Array.isArray(data.matches)) throw Error();
      if(active)setMatches(data.matches.slice().sort((a,b)=>getKickoffTime(a)-getKickoffTime(b)));
    }).catch(()=>{if(active)setMatches(false);}).finally(()=>clearTimeout(timeout));
    return ()=>{active=false;controller.abort();clearTimeout(timeout);};
  },[scope,season,attempt]);
  if(matches===false)return <button className="mp-action" onClick={()=>{setMatches(null);retry(attempt+1);}}>{t.retry}</button>;
  return matches ? children(matches) : <div className="mp-skeleton"/>;
}

function List({items,lang,t,actions}) {
  if(!items.length)return <p>{lang==="fa"?"بازی ثبت‌شده‌ای برای این بخش نداریم.":"No fixtures here yet."}</p>;
  return items.map(m=>{
    const stamp=formatTehranMatchDateTime(m,lang);
    return <button key={m.id} className="mp-result" onClick={()=>actions.openMatch(m)}>
      <span>{getLocalizedTeamName(m,"home",lang)} · {getLocalizedTeamName(m,"away",lang)}<small>{stamp.date} · {getMatchStatus(m,lang,t).label}</small></span>
      <bdi dir="ltr">{getMatchScore(m)||stamp.time}</bdi></button>;
  });
}

function Finder({competitions,lang,t,actions}) {
  const [query,change]=useState("");
  const [scope,pick]=useState("");
  const c=competitions[scope],fa=lang==="fa";
  const dates=useTehranCalendarDates();
  const today=useDailyMatches(dates.today);
  const leagues=Object.values(competitions);
  const matches=(a,b)=>fold(a+" "+b).includes(fold(query));
  function results(items){
    const teams=new Map();
    for(const m of items)for(const side of sides){
      const id=m[side+"_team_id"];
      if(id && matches(m[side+"_fa"],m[side+"_en"]))teams.set(m.competition_key+":"+id,{m,side});
    }
    return teams.size ? [...teams.entries()].map(([key,{m,side}])=>{
      const name=getLocalizedTeamName(m,side,lang);
      return <button key={key} className="mp-result" onClick={()=>actions.openTeam(m,side)}><Crest name={name} src={m[side+"_logo"]}/>{name}
        <small>{title(competitions[m.competition_key],fa)}</small></button>;
    }):<p>{fa?"تیمی پیدا نشد.":"No team found."}</p>;
  }
  return <><input type="search" aria-label={fa?"جست‌وجو":"Search"} value={query} onChange={e=>change(e.target.value)}
    placeholder={fa?"نام تیم یا رقابت":"Team or competition"}/>
    <select aria-label={t.competitionsPage} value={scope} onChange={e=>pick(e.target.value)}>
      <option value="">{fa?"تیم‌های امروز و همه رقابت‌ها":"Today’s teams and all competitions"}</option>
      {leagues.map(l=><option key={l.competition_key} value={l.competition_key}>{title(l,fa)}</option>)}
    </select>
    {c ? <Season key={scope} scope={scope} season={c.season_key} t={t}>{results}</Season> :
      <>{query && results(today.groups.flatMap(g=>g.matches))}
        <h3>{t.competitionsPage}</h3>
        {leagues.filter(l=>matches(l.name_fa,l.name_en)).map(l=><button key={l.competition_key} className="mp-result" onClick={()=>actions.openLeague(l.competition_key)}>{title(l,fa)}<UiIcon name="arrow"/></button>)}</>}
  </>;
}

function Team({panel,competitions,actions,lang,t}){
  const c=competitions[panel.key], fa=lang==="fa";
  const season=panel.season||c?.season_key;
  const team={id:panel.id,name_fa:panel.name,name_en:panel.name,logo:panel.logo};
  const star=favoriteControl(c,team,actions.favoriteIdentityKeys,actions.favoritePendingKeys);
  return <><div className="mp-team"><Crest name={panel.name} src={panel.logo}/><h2>{panel.name}</h2>
    <button className="mp-team-link" onClick={()=>actions.openLeague(panel.key)}>{title(c,fa)} <bdi>{season}</bdi></button>
    {star.visible && !actions.favoritesDisabled &&
      <button className="mp-action" disabled={star.pending} aria-pressed={star.active}
        onClick={()=>actions.onFavoriteToggle(c,team)}>{star.active?t.removeFavorite:t.addFavorite}</button>}
    {actions.favoriteMessage && <small role="status">{actions.favoriteMessage}</small>}</div>
    {season && <Season scope={panel.key} season={season} t={t}>{items=>{
      const games=items.filter(m=>hasTeam(m,panel.id));
      const played=games.filter(m=>m.status==="finished").reverse();
      return <><div className="mp-form">{played.slice(0,5).map(m=>{
        const diff=(m.home_score-m.away_score)*(String(m.home_team_id)===String(panel.id)?1:-1);
        return getMatchScore(m) && <b key={m.id} className={diff>0?"win":diff<0?"loss":""}>{diff>0?(fa?"برد":"W"):diff<0?(fa?"باخت":"L"):(fa?"مساوی":"D")}</b>;
      })}</div>
        <h3>{fa?"بازی‌های بعدی":"Coming up"}</h3><List {...{lang,t,actions}} items={games.filter(m=>m.is_live || m.status==="upcoming").slice(0,5)}/>
        <h3>{fa?"نتایج اخیر":"Latest results"}</h3><List {...{lang,t,actions}} items={played.slice(0,5)}/></>;
    }}</Season>}</>;
}

function Match({match:m,competitions,lang,t,actions}){
  const [tab,select]=useState("events");
  const controller=useScopedMatchEvents();
  const fa=lang==="fa", key=m.competition_key, season=m.season_key;
  const [extra,setExtra]=useState(null);
  const [metric,setMetric]=useState("goals");
  const {events,showEvents,isLoadingEvents,eventsFailed,eventsUnavailable}=controller.eventProps(m);
  useEffect(()=>{
    if(!showEvents)return;
    if(!controller.eventProps(m).isExpanded)void controller.toggle(m,true);
    else void controller.refresh([m]);
  },[controller,m,showEvents]);
  useEffect(()=>{
    if(tab!=="data")return;
    const abort=new AbortController();
    request(API_BASE_URL+"/matches/insights/"+[key,season,m.id].map(encodeURIComponent).join("/"),{signal:abort.signal})
      .then(r=>r.ok?r.json():Promise.reject()).then(setExtra).catch(()=>{if(!abort.signal.aborted)setExtra(false);});
    return ()=>abort.abort();
  },[tab,key,season,m.id,events]);
  return <><Spotlight match={m} lang={lang} t={t} openMatch={()=>actions.openLeague(key)} league={title(competitions[key],fa)} detail/>
    <div className="mp-split">{sides.map(side=><button className="mp-team-link" key={side} disabled={!m[side+"_team_id"]} onClick={()=>actions.openTeam(m,side)}>{getLocalizedTeamName(m,side,lang)} ‹</button>)}</div>
    <div className="mp-switch">{[["events",fa?"رویدادها":"Events"],["data",fa?"آمار و ترکیب":"Stats & XI"],["h2h",fa?"رودررو":"H2H"]].map(([value,label])=>
      <button key={value} onClick={()=>select(value)} aria-pressed={tab===value}>{label}</button>)}</div>
    {tab==="events" && <>
      {(eventsFailed||eventsUnavailable) && <button className="mp-action" onClick={()=>controller.toggle(m,true)}>{t.eventSourceUnavailable} · {t.retry}</button>}
      {events.length ? <ol className="event-timeline">{events.map((event,index)=><EventRow key={event.id||index} {...{event,index,lang,t,match:m}}/>)}</ol>:
        !eventsFailed && !eventsUnavailable && <p>{isLoadingEvents?t.loadingEvents:t.noEvents}</p>}
    </>}
    {tab==="data" && <>
      {events.length>0 && <><h3>{fa?"از رویدادهای ثبت‌شده":"From recorded events"}</h3>
        {[["yellow_card",fa?"کارت زرد":"Yellow cards"],["red_card",fa?"اخراج":"Dismissals"],["substitution",fa?"تعویض":"Substitutions"]].map(([type,label])=>{
          const counts=sides.map(side=>events.filter(e=>e.team_side===side && (e.type===type || (type==="red_card" && ["second_yellow","second_yellow_red"].includes(e.type)))).length);
          return <div key={type} className="mp-stat" dir="ltr"><b>{counts[0]}</b>{label}<b>{counts[1]}</b></div>;
        })}</>}
      {extra===false ? <p>{t.unavailable}</p> : !extra ? <div className="mp-skeleton"/> :
        <>{extra.stats.map(row=><div className="mp-stat" dir="ltr" key={row.label}><b>{row.home}</b>{row.label}<b>{row.away}</b></div>)}
          {extra.lineups.length ? extra.lineups.map(team=><div key={team.side}><h3>{getLocalizedTeamName(m,team.side,lang)} <bdi>{team.formation}</bdi></h3>
            <div className="mp-pitch">{team.rows.map((row,i)=><div key={i}>{row.map((name,j)=><span key={j}>{name}</span>)}</div>)}</div>
          </div>):<p>{fa?"ترکیب تأییدشده در دسترس نیست.":"No confirmed lineups available."}</p>}
          <h3>{fa?"گل و پاس گل در رویدادهای ثبت‌شده فصل":"Goals and assists in recorded season events"}</h3>
          <small>{extra.coverage} {fa?"بازی با داده ثبت‌شده":"matches recorded"}</small>
          <div className="mp-switch">{["goals","assists"].map((k,i)=><button key={k} aria-pressed={metric===k} onClick={()=>setMetric(k)}>{(fa?["گل‌زنان","پاس گل"]:["Scorers","Assists"])[i]}</button>)}</div>
          {extra.leaders.filter(p=>p[metric]>0).sort((a,b)=>b[metric]-a[metric]).slice(0,20).map((p,i)=><div className="mp-stat" key={i}><span>{p.player} · {p.team}</span><b>{p[metric]}</b></div>)}</>}
    </>}
    {tab==="h2h" && <><h3>{fa?"دیدارهای قبلی در همین رقابت":"Earlier meetings in this competition"} · <bdi>{season}</bdi></h3>
      <Season scope={key} season={season} t={t}>{items=><List {...{lang,t,actions}} items={items.filter(g=>g.status==="finished" && getKickoffTime(g)<getKickoffTime(m) && hasTeam(g,m.home_team_id) && hasTeam(g,m.away_team_id)).reverse()}/>}</Season></>}
  </>;
}

function Daily({date,...props}){
  const result=useDailyMatches(date);
  const m=result.groups.flatMap(g=>g.matches).find(g=>g.id===props.match.id && g.competition_key===props.match.competition_key);
  return <>{(result.failed || result.errors.length>0) && <p role="status">{props.t.homePartialWarning}</p>}<Match {...props} match={m||props.match}/></>;
}

export default function Explore({panel,lang,t,actions,close,back}) {
  const dialog=useRef(null);
  const competitions=useCompetitionMetadata();
  const dates=useTehranCalendarDates();
  const fa=lang==="fa";
  const props={competitions,lang,t,actions};
  const date=panel.match && getMatchDateKey(panel.match);
  useEffect(()=>{
    const el=dialog.current;
    el.showModal();
    return ()=>el.close();
  },[]);
  return <dialog ref={dialog} className="mp-dialog" aria-labelledby="mp-dialog-title" onCancel={e=>{e.preventDefault();(back||close)();}}>
    <header>{back && <button onClick={back}>{fa?"بازگشت":"Back"}</button>}<h2 id="mp-dialog-title">{({team:fa?"تیم":"Team",match:fa?"مرکز مسابقه":"Match centre",search:fa?"جست‌وجو":"Search"})[panel.type]}</h2>
      <button aria-label={fa?"بستن":"Close"} onClick={close}><UiIcon name="close"/></button></header>
    {panel.type==="search"?<Finder {...props}/>:panel.type==="team"?<Team panel={panel} {...props}/>:
      Object.values(dates).includes(date)?<Daily {...props} date={date} match={panel.match}/>:<Match {...props} match={panel.match}/>}
  </dialog>;
}
