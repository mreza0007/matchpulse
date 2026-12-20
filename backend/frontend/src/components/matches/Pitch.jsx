import { useState } from "react";
import UiIcon from "../layout/UiIcon.jsx";
import { getLocalizedTeamName } from "../../utils/teams.js";
import { getMatchScore, getMatchStatus, getPenaltySummary } from "../../utils/matches.js";
import { formatTehranMatchDateTime } from "../../utils/dates.js";
import { favoriteMatchTeam, favoriteControl } from "../../utils/favorites.js";
import { reminderIdentityFromMatch, reminderIdentityKey, isReminderEligibleMatch } from "../../utils/reminders.js";
import EventRow from "./EventRow.jsx";

export function Crest({ name, src }) {
  const [broken, setBroken] = useState("");
  return src && /^https:\/\/|^\/(?!\/)/.test(src) && broken !== src ?
    <img className="mp-crest" src={src} alt="" decoding="async" onError={() => setBroken(src)}/> :
    <span className="mp-crest mp-shield" aria-hidden="true">{name?.slice(0, 2)}</span>;
}

export function MatchLine({ match, competition, lang, t, actions, showEvents, isExpanded, onDetailsClick,
  events, eventsFailed, eventsUnavailable, isLoadingEvents }) {
  const fa = lang === "fa";
  const status = getMatchStatus(match,lang,t);
  const upcoming = status.key === "upcoming";
  const time = formatTehranMatchDateTime(match,lang).time;
  const key = reminderIdentityKey(reminderIdentityFromMatch(competition, match));
  const canRemind = actions.telegramId && competition?.supports_reminders && key && isReminderEligibleMatch(match);
  const reminder = actions.reminderIdentityKeys.has(key);
  function sideRow(side) {
    const team = favoriteMatchTeam(match,side);
    const name = getLocalizedTeamName(match,side,lang);
    const control = favoriteControl(competition,team,actions.favoriteIdentityKeys,actions.favoritePendingKeys);
    return <div key={side} className="mp-side">
      <Crest name={name} src={match[side+"_logo"]}/>
      <button type="button" className="mp-name" onClick={()=>actions.openTeam(match,side)} disabled={!team}><bdi>{name}</bdi></button>
      {team && control.visible && !actions.favoritesDisabled &&
        <button type="button" className="mp-star" aria-label={(control.active?t.removeFavorite:t.addFavorite)+" "+name}
          aria-pressed={control.active} disabled={control.pending} onClick={()=>actions.onFavoriteToggle(competition,team)}>
          <UiIcon name="star"/>
        </button>}
      {!upcoming && status.key !== "postponed" && <b>{match[side+"_score"] ?? "–"}</b>}
    </div>;
  }
  return <article className={`mp-line ${status.key}`}>
    <div className="mp-pair">{["home","away"].map(sideRow)}</div>
    <div className="mp-time">
      <button type="button" onClick={()=>actions.openMatch(match)} aria-label={fa?"مرکز مسابقه":"Match centre"}>
        <strong>{upcoming ? time : status.label}</strong>
        <small>{fa?"جزئیات":"Details"} <UiIcon name="arrow"/></small>
      </button>
      {canRemind ? <button className="mp-bell" type="button" aria-pressed={reminder} aria-label={reminder?t.cancelReminder:t.remind}
        disabled={actions.reminderPendingKeys.has(key)} onClick={()=>actions.toggleReminder(competition,match)}><UiIcon name="bell"/></button> :
        showEvents && <button className="mp-bell" type="button" aria-expanded={isExpanded} aria-label={t.viewEvents}
          onClick={()=>onDetailsClick(match)}><UiIcon name="live"/></button>}
    </div>
    {getPenaltySummary(match,lang) && <small className="mp-wide">{getPenaltySummary(match,lang)}</small>}
    {isExpanded && <div className="mp-wide">
      {eventsFailed || eventsUnavailable ? <p role="status">{t.eventSourceUnavailable}</p> : null}
      {events.length ? <ol className="event-timeline">{events.map((event,i)=>
        <EventRow key={event.id||i} index={i} event={event} match={match} lang={lang} t={t}/>)}</ol> :
        <p>{isLoadingEvents?t.loadingEvents:!eventsFailed && !eventsUnavailable && t.noEvents}</p>}
    </div>}
  </article>;
}

export function Spotlight({ match, lang, t, openMatch, league, detail }) {
  const fa = lang === "fa";
  const status = getMatchStatus(match,lang,t);
  const date = formatTehranMatchDateTime(match,lang);
  const upcoming = status.key === "upcoming";
  const cached = match.warnings?.includes("cached_schedule_unverified");
  const live = status.key === "live";
  function team(side) {
    const name = getLocalizedTeamName(match,side,lang);
    return <span className="mp-club"><Crest name={name} src={match[side+"_logo"]}/><bdi>{name}</bdi></span>;
  }
  return <button type="button" className="mp-feature" onClick={()=>openMatch(match)}>
    <span className="mp-feature-top">
      <span className={live?"mp-onair":"mp-next"}>{cached?(fa?"برنامه ذخیره‌شده":"CACHED FIXTURE"):live?(fa?"زنده":"LIVE"):upcoming?(fa?"پیش رو":"NEXT"):t.statusFinished}</span>
      <span>{league}</span><UiIcon name="arrow"/>
    </span>
    <span className="mp-board" dir="ltr">
      {team("home")}
      <span className="mp-big"><strong>{upcoming ? date.time : getMatchScore(match)?.replace(" - ", " : ") || "–"}</strong>
        <small dir={t.dir}>{live ? status.label : date.date}</small></span>
      {team("away")}
    </span>
    <span className="mp-view">{detail?t.competitionsPage:fa?"مرکز مسابقه":"Match centre"} <UiIcon name="arrow"/></span>
  </button>;
}

export function DayStatus({ result, lang, t, empty, children }) {
  const fa = lang === "fa";
  const failed = result.failed || result.errors.length > 0;
  const cached = result.groups.some(group => group.matches.some(
    match => match.warnings?.includes("cached_schedule_unverified")
  ));
  if (!failed && (result.groups.length || (result.loading && !result.hasPayload))) return children;
  const message = cached ? (fa ? "برنامه ذخیره‌شده؛ دریافت وضعیت زنده و نتایج فعلاً ممکن نیست." :
    "Cached schedule; live status and results are currently unavailable.") :
    failed ? (result.groups.length ? t.homePartialWarning : t.liveLoadError) : empty;
  return <><div className="mp-message" role="status">
    <strong>{message}</strong>
    {failed && result.updated != null && <small>{fa?"آخرین دریافت موفق ":"Last successful update "}
      {new Date(result.updated).toLocaleTimeString(fa?"fa":"en",{timeZone:"Asia/Tehran",hour:"2-digit",minute:"2-digit"})}</small>}
    {failed && <button type="button" disabled={result.loading} onClick={result.retry}><UiIcon name="refresh"/>{t.retry}</button>}
  </div>{children}</>;
}
