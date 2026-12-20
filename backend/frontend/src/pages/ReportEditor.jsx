import {useEffect,useState} from "react";
import {API_BASE_URL,request} from "../api/client.js";
import {useDailyMatches,useTehranCalendarDates} from "../hooks/useDailyMatches.js";
import {getLocalizedTeamName} from "../utils/teams.js";

const sides=["home","away"];
const pathFor=m=>[m.competition_key,m.season_key,m.id].map(encodeURIComponent).join("/");
const lines=text=>text.trim().split("\n").filter(line=>line.trim()).map(line=>line.split(/[,،]/).map(s=>s.trim()));

function Report({game,lang,run}){
  const [values,setValues]=useState(null);
  const [saved,setSaved]=useState(false);
  const path=pathFor(game),fa=lang==="fa";
  useEffect(()=>{
    const c=new AbortController();
    request(API_BASE_URL+"/matches/insights/"+path,{signal:c.signal}).then(r=>r.ok?r.json():Promise.reject())
      .then(data=>{
        const draft={stats:data.stats.map(r=>[r.label,r.home,r.away].join(", ")).join("\n")};
        for(const side of sides){
          const team=data.lineups.find(l=>l.side===side);
          draft[side]=team?team.rows.map(row=>row.join(", ")).join("\n"):"";
        }
        if(!c.signal.aborted)setValues(draft);
      }).catch(()=>{if(!c.signal.aborted)setValues(false);});
    return ()=>c.abort();
  },[path]);
  if(!values)return <p>{values===false?(fa?"دریافت گزارش ناموفق بود":"Report unavailable"):"…"}</p>;
  function submit(e){
    e.preventDefault();
    const lineups=sides.filter(side=>values[side].trim()).map(side=>({side,rows:lines(values[side])}));
    const stats=lines(values.stats).map(row=>{
      if(row.length!==3)return {};
      return {label:row[0],home:row[1],away:row[2]};
    });
    if(!window.confirm(fa?"اطلاعات تأییدشده جایگزین گزارش فعلی شود؟":"Replace this match report with confirmed data?"))return;
    run(async()=>{
      const res=await request(API_BASE_URL+"/user/admin/report/"+path,{
        method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({stats,lineups})
      });
      if(!res.ok)throw Error();
      setSaved(true);
    });
  }
  return <form onSubmit={submit}>
    <small>{fa?"برای هر تیم ۱۱ بازیکن وارد کن. دروازه‌بان در سطر اول، هر خطِ ترکیب در یک سطر، نام‌ها با ویرگول جدا شوند. اطلاعات نامشخص را خالی بگذار.":"Use 11 players per team. Goalkeeper first, one line per formation row. Separate names with commas. Leave unconfirmed fields empty."}</small>
    {[...sides,"stats"].map(key=><label key={key} className="mp-report">
      {key==="stats"?(fa?"هر سطر شامل عنوان آمار، مقدار میزبان، مقدار مهمان":"One stat per line · label, home, away"):getLocalizedTeamName(game,key,lang)}
      <textarea rows={key==="stats"?3:5} dir="auto" maxLength={4000} value={values[key]}
        onChange={e=>{setSaved(false);setValues({...values,[key]:e.target.value});}}/>
    </label>)}
    <button className="mp-action">{fa?"انتشار گزارش":"Publish report"}</button>
    {saved && <span role="status"> ✓ {fa?"منتشر شد":"Published"}</span>}
  </form>;
}

export default function ReportEditor({fa,run}){
  const dates=useTehranCalendarDates();
  const [day,pickDay]=useState("today");
  const [selection,pick]=useState("");
  const daily=useDailyMatches(dates[day]);
  const games=daily.groups.flatMap(group=>group.matches);
  const game=games.find(m=>pathFor(m)===selection);
  const lang=fa?"fa":"en";
  return <section><h3>{fa?"ترکیب و آمار تأییدشده":"Confirmed match data"}</h3>
    <select value={day} aria-label={fa?"روز":"Day"} onChange={e=>{pickDay(e.target.value);pick("");}}>
      {Object.entries(dates).map(([key,date])=><option key={key} value={key}>{date}</option>)}
    </select>
    {daily.failed && <button onClick={daily.retry}>{fa?"تلاش مجدد":"Retry"}</button>}
    <select value={selection} aria-label={fa?"مسابقه":"Fixture"} onChange={e=>pick(e.target.value)}>
      <option value="">{fa?"انتخاب بازی":"Choose a fixture"}</option>
      {games.map(m=><option key={pathFor(m)} value={pathFor(m)}>{sides.map(side=>getLocalizedTeamName(m,side,lang)).join(" · ")}</option>)}
    </select>
    {game && <Report key={selection} {...{game,lang,run}}/>}
  </section>;
}
