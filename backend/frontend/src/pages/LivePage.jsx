import { isLiveMatch } from "../utils/matches.js";
import { useEffect, useMemo, useState } from "react";
import { useCompetitionMetadata } from "../hooks/useCompetitionMetadata.js";
import { useDailyMatches, useTehranCalendarDates } from "../hooks/useDailyMatches.js";
import { useScopedMatchEvents } from "../hooks/useScopedMatchEvents.js";
import CompetitionMatchGroup from "../components/competitions/CompetitionMatchGroup.jsx";
import { MatchLine, DayStatus } from "../components/matches/Pitch.jsx";



function LiveSkeleton() {
  return (
    <div className="home-competition-list" aria-hidden="true">
      {[0, 1].map((index) => (
        <section className="competition-match-group" key={index}>
          <div className="live-skeleton-header" />
          <div className="home-skeleton-card" />
        </section>
      ))}
    </div>
  );
}

export default function LivePage({ lang, t, favoriteProps }) {
  const competitions = useCompetitionMetadata();
  const dates = useTehranCalendarDates();
  const [selectedDay, setSelectedDay] = useState("today");
  const [liveOnly, setLiveOnly] = useState(false);
  const daily = useDailyMatches(dates[selectedDay]);
  const filtered = liveOnly && selectedDay === "today";
  const groups = useMemo(() => filtered ? daily.groups.map(group => ({
      ...group, matches: group.matches.filter(isLiveMatch)
    })).filter(group => group.matches.length) : daily.groups, [daily.groups, filtered]);
  const result = { ...daily, groups };
  const fa = lang === "fa";

  const matchEvents = useScopedMatchEvents();

  useEffect(()=>{ void matchEvents.refresh(result.groups.flatMap(g=>g.matches)); },[matchEvents,result.groups]);
  const dayOptions = [
    { key: "yesterday", label: t.yesterday },
    { key: "today", label: t.today },
    { key: "tomorrow", label: t.tomorrow },
  ];
  const emptyMessage = filtered ? (fa ? "در حال حاضر مسابقه‌ای زنده نیست." : "No matches are live right now.") : {
    yesterday: t.liveYesterdayEmpty,
    today: t.liveTodayEmpty,
    tomorrow: t.liveTomorrowEmpty,
  }[selectedDay];
  const hasGroups = result.groups.length > 0;
  const selectDay = (day) => {
    if (day === selectedDay && !filtered) return;
    matchEvents.resetSelection();
    setLiveOnly(false);
    setSelectedDay(day);
  };

  return (
    <section className="live-page">
      <header className="live-page-header">
        <h1>{filtered ? t.liveMatches : (fa ? "برنامه و نتایج" : "Fixtures & results")}</h1>
        <button type="button" className="mp-live-filter" aria-pressed={filtered}
          onClick={() => {
            matchEvents.resetSelection();
            setSelectedDay("today");
            setLiveOnly(!filtered);
          }}>{fa ? "فقط زنده" : "Live only"}</button>
      </header>
      <div className="live-date-selector" aria-label={t.liveMatches} role="tablist">
        {dayOptions.map((option) => (
          <button
            aria-selected={selectedDay === option.key}
            className={selectedDay === option.key ? "active" : ""}
            key={option.key}
            onClick={() => selectDay(option.key)}
            role="tab"
            type="button"
          >
            {option.label}
          </button>
        ))}
      </div>

      {result.loading && !result.hasPayload && <LiveSkeleton />}

      {hasGroups && (
        <div className={`home-competition-list ${result.loading ? "live-groups-loading" : ""}`} aria-busy={result.loading}>
          {result.groups.map((group, groupIndex) => (
            <CompetitionMatchGroup
              group={group} lang={lang} openLeague={favoriteProps.openLeague}
              key={group.competition?.key || group.competition?.season_key || groupIndex}
            >
              {(group.matches || []).map((match, matchIndex) => (
                <MatchLine actions={favoriteProps} competition={competitions[match.competition_key]}
                  key={match.id || matchIndex} lang={lang} t={t} match={match} {...matchEvents.eventProps(match)}
                />
              ))}
            </CompetitionMatchGroup>
          ))}
        </div>
      )}

      <DayStatus result={result} lang={lang} t={t} empty={emptyMessage}/>
    </section>
  );
}
