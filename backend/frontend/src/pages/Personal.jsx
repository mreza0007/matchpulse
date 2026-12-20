import ReportEditor from "./ReportEditor.jsx";
import {useEffect, useState} from "react";
import {API_BASE_URL, request} from "../api/client.js";

const labels = {
  kickoff:["شروع بازی","Kickoff"],goal:["گل و تأیید گل","Goals & confirmations"],
  disallowed:["گل مردود","Disallowed goals"],penalty:["پنالتی","Penalties"],
  red:["اخراج","Dismissals"],var:["بررسی ویدیویی","VAR reviews"],
  halftime:["پایان نیمه اول","Half-time"],fulltime:["پایان بازی","Full-time"],
  lineup:["اعلام ترکیب دو تیم","Confirmed lineups"],prediction:["یادآوری پیش‌بینی","Prediction reminder"],
  news:["خبرهای مهم","Important stories"],transfers:["نقل‌وانتقالات","Transfers"],
  quiet:["ساعت سکوت به وقت تهران","Quiet hours · Tehran"]
};

async function account(path, data, method="POST", signal){
  const res=await request(API_BASE_URL+"/user/"+path,data===undefined?{signal}:{
    method,headers:{"Content-Type":"application/json"},body:JSON.stringify(data),signal
  });
  if(!res.ok)throw Error();
  return res.json();
}

function Dashboard({fa,run}){
  const [metrics,setMetrics]=useState(null);
  const [items,setItems]=useState([]);
  return <details><summary>{fa?"مدیریت":"Operations"}</summary>
    <button className="mp-action" onClick={()=>run(async()=>{
      setMetrics(await account("admin"));
      setItems(await account("admin/editorial"));
    })}>{fa?"دریافت وضعیت":"Refresh status"}</button>
    {metrics && <>
      <ReportEditor fa={fa} run={run}/>
      {Object.entries(metrics.counts).map(([name,value])=><div key={name} className="mp-stat"><bdi>{name}</bdi><b>{value}</b></div>)}
      <h3>{fa?"دریافت داده و آخرین موفقیت":"Feeds and last success"}</h3>
      {[...metrics.health,...metrics.sources].map(entry=><div key={entry.service||entry.source_key} className="mp-stat"><bdi>{entry.service||entry.source_key}</bdi>
        <small>{entry.last_ok||entry.last_success_at||"—"}</small><b>{entry.failures??entry.failure_count} {fa?"خطا":"errors"}</b></div>)}
      <h3>{fa?"ارسال خبر":"News deliveries"}</h3>
      {Object.entries(metrics.delivery).map(([name,value])=><div key={name} className="mp-stat">{name}<b>{value}</b></div>)}
    </>}
    {items.map(item=><div key={item.id}><h3>{item.publisher} · {item.headline}</h3>
      <a href={item.url} target="_blank" rel="noopener noreferrer">{fa?"مشاهده خبر":"View story"}</a>
      <button className="mp-action" onClick={()=>run(async()=>{
        if(window.confirm(fa?"برای اعلان این خبر به دنبال‌کنندگان تأیید می‌کنی؟":"Approve this story for follower notifications?")){
          await account("admin/editorial",{version:item.version});
          setItems(items.filter(i=>i.id!==item.id));
        }
      })}>{fa?"تأیید برای اعلان":"Approve for alerts"}</button></div>)}
  </details>;
}

export default function Personal({lang}){
  const fa=lang==="fa";
  const [prefs,setPrefs]=useState(null);
  const [groups,setGroups]=useState([]);
  const [admin,setAdmin]=useState(false);
  const [push,setPush]=useState(false);
  const [status,setStatus]=useState("");
  const [table,setTable]=useState(null);
  const [input,change]=useState("");
  const [mode,setMode]=useState("name");
  const [attempt,retry]=useState(0);
  useEffect(()=>{
    const controller=new AbortController();
    account("preferences",undefined,"GET",controller.signal).then(result=>{
      if(controller.signal.aborted)return;
      setPrefs(result.preferences);
      setGroups(result.groups);
      setAdmin(result.admin);
      setPush(result.news_available);
      setStatus("");
    }).catch(()=>{if(!controller.signal.aborted)setStatus("error");});
    return ()=>controller.abort();
  },[attempt]);
  useEffect(()=>{
    if(status!=="saved")return;
    const timeout=setTimeout(()=>setStatus(""),3000);
    return ()=>clearTimeout(timeout);
  },[status]);
  async function run(fn){
    if(status==="busy")return;
    setStatus("busy");
    try{await fn();setStatus("");}catch{setStatus("error");}
  }
  async function update(data){
    setGroups(await account("groups",data));
    setTable(null);change("");
  }
  function toggle(key){
    return <label key={key}>{labels[key][fa?0:1]}<input type="checkbox" checked={!!prefs[key]} onChange={e=>setPrefs({...prefs,[key]:e.target.checked})}/></label>;
  }
  function select(key,n,min,label){
    return <label>{label}<select value={prefs[key]} onChange={e=>setPrefs({...prefs,[key]:Number(e.target.value)})}>
      {Array.from({length:n},(_,i)=><option key={i} value={i+min}>{min?i+min:String(i).padStart(2,"0")+":00"}</option>)}
    </select></label>;
  }
  return <section className="mp-settings">
    {prefs && <fieldset disabled={status==="busy"}>
      <details>
        <summary>{fa?"تنظیمات اعلان‌ها":"Notification settings"}</summary>
        <small>{fa?"رویدادهای تیم‌های محبوبت را انتخاب کن. یادآور دستی بازی جداست.":"Choose alerts for your teams. Manual reminders are separate."}</small>
        {Object.keys(labels).slice(0,10).map(toggle)}
        <h3>{fa?"اخبار تیم‌های من":"My team news"}</h3>
        {!push && <small>{fa?"ارسال خبر هنوز فعال نیست. می‌تونی ترجیحاتت رو ذخیره کنی.":"Delivery is currently off. You can save preferences in advance."}</small>}
        {toggle("news")}{toggle("transfers")}
        {select("cap",10,1,fa?"سقف خبر در روز":"Daily news limit")}
        {toggle("quiet")}
        {prefs.quiet && <div className="mp-split">{select("quiet_start",24,0,fa?"از":"From")}{select("quiet_end",24,0,fa?"تا":"Until")}</div>}
        <button className="mp-action" onClick={async()=>{
          setStatus("busy");
          try{setPrefs((await account("preferences",prefs,"PUT")).preferences);setStatus("saved");}
          catch{setStatus("error");}
        }}>{fa?"ذخیره تنظیمات":"Save preferences"}</button>
        {status==="saved" && <span role="status"> ✓ {fa?"ذخیره شد":"Saved"}</span>}
      </details>
      <details>
        <summary>{fa?"لیگ دوستان":"Friends league"} · {groups.length}</summary>
        <small>{fa?"با کد دعوت، نام نمایشی و امتیاز کل پیش‌بینی‌ها بین اعضا دیده می‌شود.":"Anyone with the invite code can join and see display names and total prediction points."}</small>
        <div className="mp-switch">{["name","code"].map((key,i)=><button key={key} aria-pressed={mode===key} onClick={()=>{setMode(key);change("");}}>{(fa?["ایجاد لیگ","پیوستن"]:["Create","Join"])[i]}</button>)}</div>
        <form onSubmit={e=>{e.preventDefault();run(()=>update({[mode]:input.trim()}));}}>
          <input required maxLength={40} value={input} onChange={e=>change(e.target.value)} placeholder={mode==="name"?(fa?"نام لیگ":"League name"):(fa?"کد دعوت":"Invite code")}/>
          <button className="mp-action" disabled={!input.trim()}>{fa?"ثبت":"Continue"}</button>
        </form>
        {groups.map(g=><article key={g.code}><h3>{g.name}</h3><small>{fa?"کد دعوت":"Invite code"}</small> <bdi dir="ltr">{g.code}</bdi>
          <div className="mp-split"><button className="mp-team-link" onClick={()=>run(async()=>setTable({code:g.code,...await account("groups/ranking",{code:g.code})}))}>{fa?"جدول امتیاز":"Standings"} ‹</button>
            <button onClick={()=>{if(window.confirm(fa?"از لیگ خارج می‌شی؟":"Leave league?"))run(()=>update({code:g.code,leave:true}));}}>{fa?"خروج":"Leave"}</button></div>
          {table?.code===g.code && (table.leaderboard.length ? table.leaderboard.map((row,i)=><div key={i} className="mp-stat"><b>{row.rank}</b>{row.display_name}<b>{row.points}</b></div>) : <p>{fa?"هنوز پیش‌بینی ثبت نشده.":"No predictions yet."}</p>)}
        </article>)}
      </details>
      {admin && <Dashboard fa={fa} run={run}/>}
    </fieldset>}
    {status==="error" && <p role="alert">{fa?"درخواست انجام نشد. ورودی و اتصال را بررسی کن.":"Request failed. Check your input and connection."}
      {!prefs && <button onClick={()=>retry(attempt+1)}>{fa?"تلاش مجدد":"Retry"}</button>}</p>}
  </section>;
}
