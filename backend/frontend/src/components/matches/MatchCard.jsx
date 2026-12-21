import { ExploreContext } from "../../utils/explore.js";
import { memo, useContext } from "react";
import { favoriteControl, favoriteMatchTeam } from "../../utils/favorites.js";
import UiIcon from "../layout/UiIcon.jsx";
import EventRow from "./EventRow.jsx";
import TeamFlag from "../teams/TeamFlag.jsx";
import { formatTehranMatchDateTime } from "../../utils/dates.js";
import {
  canShowEvents,
  getMatchScore,
  getMatchStatus,
  getPenaltySummary,
  getPredictionLabel,
  isFutureMatchStatus,
  isPredictionLocked,
} from "../../utils/matches.js";
import { getLocalizedTeamName, normalizeTeamKey } from "../../utils/teams.js";

function PenaltySummary({ match, lang }) {
  const summary = getPenaltySummary(match, lang);
  if (!summary) return null;

  return (
    <div className="penalty-summary">
      {summary}
    </div>
  );
}

function MatchCard({
  match,
  t,
  showReminder = true,
  onReminderToggle,
  isReminderPending = false,
  isReminderActive = false,
  homeTeam,
  awayTeam,
  homeLogo = "",
  awayLogo = "",
  favoriteTeamIds,
  favoriteTeamKeys,
  onFavoriteToggle,
  competition,
  favoriteIdentityKeys,
  favoritePendingKeys,
  favoritesDisabled = false,
  lang,
  onDetailsClick,
  isExpanded = false,
  events = [],
  isLoadingEvents = false,
  eventsUnavailable = false,
  eventsFailed = false,
  isScoreChanged = false,
  variant = "standard",
  prediction = "",
  onPredictionSelect,
  isPredictionSaving = false,
  predictionWasSaved = false,
  predictionSaveFailed = false,
  predictionForceLocked = false,
  showFavorites = true,
  showPredictions = true,
  showEvents = true,
  showStatusSummary = false,
}) {
  const actions = useContext(ExploreContext);
  const matchStatus = getMatchStatus(match, lang, t);
  const isLive = matchStatus.key === "live";
  const isPostponed = matchStatus.key === "postponed";
  const matchScoreValue = getMatchScore(match);
  const matchScore =
    ["upcoming", "pending_result", "postponed"].includes(matchStatus.key)
      ? ""
      : matchScoreValue || "";
  const homeName = getLocalizedTeamName(match, "home", lang);
  const awayName = getLocalizedTeamName(match, "away", lang);
  const shouldShowScoreFallback = !matchScore && ["finished", "pending_result"].includes(matchStatus.key);
  const matchDateTime = formatTehranMatchDateTime(match, lang);
  const showTimeMetadata = !isPostponed && !(showStatusSummary && matchStatus.key === "upcoming");
  const hasMatchMetadata = showTimeMetadata || match.group || match.stadium || match.city;
  const canViewEvents = showEvents && canShowEvents(match);
  const predictionLocked = showPredictions && (predictionForceLocked || isPredictionLocked(match));
  const showPrediction = showPredictions && (isFutureMatchStatus(match) || Boolean(prediction));
  const stopCardClick = (event) => event.stopPropagation();
  const renderTeamName = (name, flag, englishName, legacyTeam, logo, side) => {
    const team = competition ? favoriteMatchTeam(match, side) : legacyTeam;
    const control = favoriteControl(competition, team, favoriteIdentityKeys, favoritePendingKeys);
    const isFavorite = competition ? control.active : team
      ? favoriteTeamIds?.has(String(team.id)) ||
        favoriteTeamKeys?.has(normalizeTeamKey(team.team_key || team.name_en || team.name_fa || team.team_name || team.id))
      : false;

    return (
      <strong className="team-name" dir={lang === "fa" ? "rtl" : "ltr"}>
        <TeamFlag
          flagEmoji={flag}
          logoUrl={logo || team?.logo || team?.logo_url || ""}
          teamName={englishName}
        />
        {name}
        {showFavorites && team && (!competition || control.visible) && (
          <button
            type="button"
            aria-pressed={Boolean(isFavorite)}
            aria-busy={control.pending}
            disabled={favoritesDisabled || control.pending}
            className={`favorite-star ${isFavorite ? "active" : ""}`}
            aria-label={`${isFavorite ? t.removeFavorite : t.addFavorite}: ${name}`}
            onClick={(event) => {
              event.stopPropagation();
              if (competition) onFavoriteToggle?.(competition, team);
              else onFavoriteToggle?.(team);
            }}
          >
            {isFavorite ? "\u2605" : "\u2606"}
          </button>
        )}
      </strong>
    );
  };

  return (
    <article
      className={`match-card ${variant === "hero" ? "hero-match-card" : ""} ${isLive ? "live-match" : ""} ${isExpanded ? "selected" : ""}`}
    >
      <div className="match-top">
        <div className="match-top-main">
          <span className="match-date">{matchDateTime.date}</span>
          {(match.stage_label || match.stage) && <span className="match-stage">{match.stage_label || match.stage}</span>}
        </div>
        {isLive && variant !== "hero" && !showStatusSummary && (
          <span className="match-status live live-pulse">{matchStatus.label}</span>
        )}
        {showStatusSummary && matchStatus.key === "live" && (
          <span className="match-status-summary">
            <span className="match-status live live-pulse">{t.statusLive}</span>
            {matchStatus.label !== t.statusLive && <span className="match-phase">{matchStatus.label}</span>}
          </span>
        )}
        {showStatusSummary && matchStatus.key === "finished" && (
          <span className="match-status finished">{matchStatus.label}</span>
        )}
        {showStatusSummary && matchStatus.key === "pending_result" && (
          <span className="match-status finished">{matchStatus.label}</span>
        )}
        {showStatusSummary && matchStatus.key === "upcoming" && (
          <span className="match-status upcoming-time">{matchDateTime.time}</span>
        )}
        {matchStatus.key === "postponed" && (
          <span className="match-status postponed">{matchStatus.label}</span>
        )}
      </div>

      <div className="match-score-block">
        <div className="teams" dir="ltr">
          {renderTeamName(homeName, match.home_flag, match.home_en, homeTeam, homeLogo, "home")}
          <span
            className={
              matchScore
                ? `match-score ${isScoreChanged ? "score-changed" : ""}`
                : shouldShowScoreFallback
                  ? "match-score-pending"
                  : "match-vs"
            }
          >
            {matchScore || (shouldShowScoreFallback ? t.scorePending : t.vs)}
          </span>
          {renderTeamName(awayName, match.away_flag, match.away_en, awayTeam, awayLogo, "away")}
        </div>
        <PenaltySummary match={match} lang={lang} />
      </div>

      {actions && match.competition_key && match.season_key && <button className="mp-team-link" onClick={()=>actions.openMatch(match)}>{lang==="fa"?"مرکز مسابقه":"Match centre"} ‹</button>}
      {hasMatchMetadata && <div className="match-meta-grid">
        {showTimeMetadata && <span><UiIcon name="clock" /> {matchDateTime.time}</span>}
        {match.group && (
          <span>
            <UiIcon name="trophy" /> {t.group} {match.group}
          </span>
        )}
        {match.stadium && <span><UiIcon name="stadium" /> {match.stadium}</span>}
        {match.city && <span><UiIcon name="location" /> {match.city}</span>}
      </div>}

      {match.result && match.score_source !== "football-data.org" && (
        <div className="match-info">
          <span>{match.result}</span>
        </div>
      )}

      {showPredictions && showPrediction && (
        <div className={`prediction-panel ${predictionLocked ? "locked" : ""}`}>
          <div className="prediction-heading">
            <strong>{t.prediction}</strong>
            {predictionLocked && <span>{t.predictionLocked}</span>}
            {!predictionLocked && predictionWasSaved && <span>{t.predictionSaved}</span>}
          </div>
          <div className="prediction-options">
            {["home", "draw", "away"].map((value) => (
              <button
                className={prediction === value ? "selected" : ""}
                disabled={predictionLocked || isPredictionSaving}
                key={value}
                onClick={() => onPredictionSelect?.(match.id, value)}
                type="button"
              >
                {getPredictionLabel(match, value, lang, t)}
              </button>
            ))}
          </div>
          {prediction && (
            <p className="prediction-selection">
              {t.yourPrediction}: <strong>{getPredictionLabel(match, prediction, lang, t)}</strong>
            </p>
          )}
          {predictionSaveFailed && <p className="prediction-error">{t.predictionSaveFailed}</p>}
        </div>
      )}

      {showReminder && !isPostponed && (
        <button
          aria-busy={isReminderPending}
          aria-pressed={isReminderActive}
          className={`remind-btn ${isReminderActive ? "active" : ""}`}
          disabled={isReminderPending}
          onClick={(event) => {
            event.stopPropagation();
            onReminderToggle?.(match);
          }}
          type="button"
        >
          <UiIcon name="bell" />
          {isReminderPending
            ? t.reminderSaving
            : (isReminderActive ? t.cancelReminder : t.remind)}
        </button>
      )}

      {canViewEvents && (
        <button className="details-btn" onClick={() => onDetailsClick?.(match)}>
          {t.viewEvents}
        </button>
      )}

      {isExpanded && (
        <div className="match-events" onClick={stopCardClick}>
          <h3>{t.matchEvents}</h3>
          {isLoadingEvents ? (
            <p>{t.loadingEvents}</p>
          ) : eventsFailed ? (
            <p>{t.eventRequestFailed}</p>
          ) : eventsUnavailable ? (
            <p>{t.eventSourceUnavailable}</p>
          ) : events.length > 0 ? (
            <ol className="event-timeline">
              {events.map((event, index) => (
                <EventRow
                  event={event}
                  index={index}
                  key={event.id || `${event.display_minute || event.raw_minute || event.minute}-${event.type}-${event.player_name || event.player}-${event.team_side || event.team}-${index}`}
                  lang={lang}
                  match={match}
                  t={t}
                />
              ))}
            </ol>
          ) : (
            <p>{t.noEvents}</p>
          )}
        </div>
      )}
    </article>
  );
}

export default memo(MatchCard);
