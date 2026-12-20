import { useContext } from "react";
import { ExploreContext } from "../utils/explore.js";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  fetchCompetitionGroups,
  fetchCompetitionKnockout,
  fetchCompetitionMatchEvents,
  fetchCompetitionSeasonOverview,
  fetchCompetitionStandings,
  fetchCompetitionSeasonMatches,
  fetchCompetitionSeasonTeams,
} from "../api/football.js";
import CompetitionLogo from "../components/competitions/CompetitionLogo.jsx";
import CompetitionTabs from "../components/competitions/CompetitionTabs.jsx";
import GroupTable from "../components/competitions/GroupTable.jsx";
import KnockoutRound from "../components/competitions/KnockoutRound.jsx";
import RoundSelector from "../components/competitions/RoundSelector.jsx";
import StandingsTable from "../components/competitions/StandingsTable.jsx";
import MatchCard from "../components/matches/MatchCard.jsx";
import TeamFlag from "../components/teams/TeamFlag.jsx";
import {
  competitionExperience,
  supportsNewCompetitionAction,
} from "../utils/competitionCapabilities.js";
import {
  isReminderEligibleMatch,
  reminderIdentityFromMatch,
  reminderIdentityKey,
} from "../utils/reminders.js";
import { getKickoffTime, groupMatchesByDate } from "../utils/dates.js";
import {
  buildCompetitionMatchScopes,
  selectRelevantRound,
} from "../utils/competitionRounds.js";
import {
  INITIAL_VISIBLE_MATCH_GROUPS,
  initialVisibleGroupCount,
  nextVisibleGroupCount,
  visibleGroupSlice,
} from "../utils/progressiveGroups.js";
import {
  isFutureMatchStatus,
  isLiveMatch,
  isResultTabMatch,
  normalizeMatchPayload,
} from "../utils/matches.js";
import { getCompetitionName } from "../utils/competitions.js";
import {
  canShowCompetitionEvents,
  competitionEventIdentity,
  competitionEventIdentityKey,
  eventRequestFailureKind,
  isCurrentEventRequest,
} from "../utils/events.js";
import ArchivedCompetitionPage from "./ArchivedCompetitionPage.jsx";
import { competitionTabs, formatSeasonLabel } from "../utils/competitionPresentation.js";
import { scopeLabel } from "../utils/competitionRounds.js";

const EMPTY_SET = new Set();
const INITIAL_OVERVIEW_MATCHES = { items: [], loading: true, loaded: false, failed: false };
const INITIAL_FULL_MATCHES = {
  items: [],
  loading: false,
  loaded: false,
  failed: false,
  scopeModel: { mode: "fallback", scopes: [] },
};
const INITIAL_TEAMS = { items: [], loading: false, loaded: false, failed: false };
const INITIAL_STANDINGS = { items: [], loading: false, loaded: false, failed: false };
const INITIAL_GROUPS = { items: [], loading: false, loaded: false, failed: false };
const INITIAL_KNOCKOUT = { items: [], loading: false, loaded: false, failed: false };
const EMPTY_EVENT_STATE = {
  events: [],
  failed: false,
  loaded: false,
  loading: false,
  unavailable: false,
};

function TabSkeleton() {
  return (
    <div className="competition-tab-skeleton" aria-hidden="true">
      <div className="home-skeleton-card" />
      <div className="home-skeleton-card" />
    </div>
  );
}

function StandingsSkeleton({ preview = false }) {
  const rowCount = preview ? 3 : 6;
  return (
    <div className="standings-skeleton" aria-hidden="true">
      {Array.from({ length: rowCount }, (_, index) => <span key={index} />)}
    </div>
  );
}

function RetryState({ message, onRetry, t }) {
  return (
    <div className="home-empty-state competitions-error-state">
      <p>{message}</p>
      <button onClick={onRetry} type="button">{t.retry}</button>
    </div>
  );
}

function DisplayMatchCard({
  favoriteIdentityKeys,
  favoritePendingKeys,
  onFavoriteToggle,
  telegramId,
  canAddReminders,
  competition,
  eventIdentityKey,
  eventState,
  isEventExpanded,
  lang,
  match,
  onEventToggle,
  onReminderToggle,
  reminderIdentityKeys,
  reminderPendingKeys,
  t,
}) {
  const identity = reminderIdentityFromMatch(competition, match);
  const identityKey = reminderIdentityKey(identity);
  const showReminder = Boolean(
    canAddReminders
    && identity
    && isReminderEligibleMatch(match),
  );

  return (
    <MatchCard
      awayLogo={match.away_logo || ""}
      competition={competition}
      favoriteIdentityKeys={favoriteIdentityKeys}
      favoritePendingKeys={favoritePendingKeys}
      favoritesDisabled={!telegramId}
      onFavoriteToggle={onFavoriteToggle}
      favoriteTeamIds={EMPTY_SET}
      favoriteTeamKeys={EMPTY_SET}
      homeLogo={match.home_logo || ""}
      isReminderActive={Boolean(identityKey && reminderIdentityKeys.has(identityKey))}
      isReminderPending={Boolean(identityKey && reminderPendingKeys.has(identityKey))}
      events={eventState.events}
      eventsFailed={eventState.failed}
      eventsUnavailable={eventState.unavailable}
      isExpanded={isEventExpanded}
      isLoadingEvents={eventState.loading}
      lang={lang}
      match={match}
      onDetailsClick={onEventToggle}
      onReminderToggle={(selectedMatch) => onReminderToggle(competition, selectedMatch)}
      showEvents={Boolean(eventIdentityKey && canShowCompetitionEvents(competition, match))}
      showFavorites
      showPredictions={false}
      showReminder={showReminder}
      showStatusSummary
      t={t}
    />
  );
}

function overviewMatch(matches) {
  const liveMatch = matches.find(isLiveMatch);
  if (liveMatch) return liveMatch;

  return matches
    .map((match, index) => ({ index, kickoff: getKickoffTime(match), match }))
    .filter(({ kickoff, match }) => (
      Number.isFinite(kickoff) && kickoff > Date.now() && isFutureMatchStatus(match)
    ))
    .sort((first, second) => first.kickoff - second.kickoff || first.index - second.index)[0]?.match || null;
}

function teamName(team, lang) {
  if (lang === "fa") return team.name_fa || team.team_name || team.name_en || "";
  return team.name_en || team.team_name || team.name_fa || "";
}

function ActiveCompetitionPage({
  competition,
  presentation = competition,
  divisionSelector,
  divisionLabel,
  favoriteIdentityKeys,
  favoritePendingKeys,
  lang,
  onBack,
  onFavoriteToggle,
  onReminderToggle,
  reminderIdentityKeys,
  reminderPendingKeys,
  reminderMessage,
  t,
  telegramId,
}) {
  const actions=useContext(ExploreContext);
  const canAddFavorites = supportsNewCompetitionAction(
    competition, "supports_favorites",
  );
  const canAddReminders = supportsNewCompetitionAction(
    competition, "supports_reminders",
  );
  const isLeague = competition.supports_standings === true;
  const isGroupKnockout = competition.supports_groups === true;
  const hasKnockoutTab = competition.supports_knockout === true;
  const tabs = competitionTabs(competition);
  const [activeTab, setActiveTab] = useState("overview");
  const [overviewMatches, setOverviewMatches] = useState(INITIAL_OVERVIEW_MATCHES);
  const [fullMatches, setFullMatches] = useState(INITIAL_FULL_MATCHES);
  const [teams, setTeams] = useState(INITIAL_TEAMS);
  const [standings, setStandings] = useState(() => ({
    ...INITIAL_STANDINGS,
    loading: isLeague,
  }));
  const [groups, setGroups] = useState(() => ({
    ...INITIAL_GROUPS,
    loading: isGroupKnockout,
  }));
  const [knockout, setKnockout] = useState(INITIAL_KNOCKOUT);
  const [overviewRetryVersion, setOverviewRetryVersion] = useState(0);
  const [fullMatchesRetryVersion, setFullMatchesRetryVersion] = useState(0);
  const [teamsRetryVersion, setTeamsRetryVersion] = useState(0);
  const [standingsRetryVersion, setStandingsRetryVersion] = useState(0);
  const [groupsRetryVersion, setGroupsRetryVersion] = useState(0);
  const [knockoutRetryVersion, setKnockoutRetryVersion] = useState(0);
  const [fullMatchesRequested, setFullMatchesRequested] = useState(false);
  const [visibleMatchGroupCount, setVisibleMatchGroupCount] = useState(0);
  const [selectedScopeKey, setSelectedScopeKey] = useState("");
  const [relevantScope, setRelevantScope] = useState({ scopeKey: "", reason: "none" });
  const [teamsRequested, setTeamsRequested] = useState(false);
  const [standingsRequested, setStandingsRequested] = useState(isLeague);
  const [groupsRequested, setGroupsRequested] = useState(isGroupKnockout);
  const [knockoutRequested, setKnockoutRequested] = useState(false);
  const [selectedEventIdentityKey, setSelectedEventIdentityKey] = useState(null);
  const [eventStatesByIdentity, setEventStatesByIdentity] = useState({});
  const eventRequestRef = useRef(null);
  const eventRequestVersionRef = useRef(0);
  const matchGroupSentinelRef = useRef(null);

  useEffect(() => {
    return () => {
      eventRequestVersionRef.current += 1;
      eventRequestRef.current?.controller.abort();
      eventRequestRef.current = null;
    };
  }, [competition.competition_key, competition.season_key]);

  useEffect(() => {
    const controller = new AbortController();

    fetchCompetitionSeasonOverview(
      competition.competition_key,
      competition.season_key,
      { signal: controller.signal },
    )
      .then((response) => {
        if (!response.ok) throw new Error(`Competition matches request failed: ${response.status}`);
        return response.json();
      })
      .then((payload) => {
        if (controller.signal.aborted) return;
        const items = Array.isArray(payload?.matches)
          ? payload.matches.map(normalizeMatchPayload)
          : [];
        setOverviewMatches({ items, loading: false, loaded: true, failed: false });
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        console.error("Failed to load competition overview matches:", error);
        setOverviewMatches({ items: [], loading: false, loaded: false, failed: true });
      });

    return () => controller.abort();
  }, [competition.competition_key, competition.season_key, overviewRetryVersion]);

  useEffect(() => {
    if (!fullMatchesRequested) return undefined;
    const controller = new AbortController();

    fetchCompetitionSeasonMatches(
      competition.competition_key,
      competition.season_key,
      { signal: controller.signal },
    )
      .then((response) => {
        if (!response.ok) throw new Error(`Competition matches request failed: ${response.status}`);
        return response.json();
      })
      .then((payload) => {
        if (controller.signal.aborted) return;
        const items = Array.isArray(payload?.matches)
          ? payload.matches.map(normalizeMatchPayload)
          : [];
        const scopeModel = buildCompetitionMatchScopes(items, {
          format: competition.format,
          supports_standings: competition.supports_standings,
        });
        const relevant = selectRelevantRound(scopeModel.scopes);
        const selectedMatches = scopeModel.mode === "fallback"
          ? items
          : scopeModel.scopes.find((scope) => scope.key === relevant.scopeKey)?.matches || [];
        const groups = groupMatchesByDate(selectedMatches, "en");
        setSelectedScopeKey(relevant.scopeKey);
        setRelevantScope(relevant);
        setVisibleMatchGroupCount(initialVisibleGroupCount(groups.length));
        setFullMatches({ items, loading: false, loaded: true, failed: false, scopeModel });
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        console.error("Failed to load full competition matches:", error);
        setFullMatches({ ...INITIAL_FULL_MATCHES, failed: true });
      });

    return () => controller.abort();
  }, [
    competition.competition_key,
    competition.format,
    competition.season_key,
    competition.supports_standings,
    fullMatchesRequested,
    fullMatchesRetryVersion,
  ]);

  useEffect(() => {
    if (!teamsRequested) return undefined;
    const controller = new AbortController();

    fetchCompetitionSeasonTeams(
      competition.competition_key,
      competition.season_key,
      { signal: controller.signal },
    )
      .then((response) => {
        if (!response.ok) throw new Error(`Competition teams request failed: ${response.status}`);
        return response.json();
      })
      .then((payload) => {
        if (controller.signal.aborted) return;
        setTeams({
          items: Array.isArray(payload?.teams) ? payload.teams : [],
          loading: false,
          loaded: true,
          failed: false,
        });
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        console.error("Failed to load competition teams:", error);
        setTeams({ items: [], loading: false, loaded: false, failed: true });
      });

    return () => controller.abort();
  }, [competition.competition_key, competition.season_key, teamsRequested, teamsRetryVersion]);

  useEffect(() => {
    if (!isLeague || !standingsRequested) return undefined;
    const controller = new AbortController();

    fetchCompetitionStandings(
      competition.competition_key,
      competition.season_key,
      { signal: controller.signal },
    )
      .then((response) => {
        if (!response.ok) throw new Error(`Competition standings request failed: ${response.status}`);
        return response.json();
      })
      .then((payload) => {
        if (controller.signal.aborted) return;
        setStandings({
          items: Array.isArray(payload?.standings) ? payload.standings : [],
          loading: false,
          loaded: true,
          failed: false,
        });
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        console.error("Failed to load competition standings:", error);
        setStandings({ items: [], loading: false, loaded: false, failed: true });
      });

    return () => controller.abort();
  }, [
    competition.competition_key,
    competition.season_key,
    isLeague,
    standingsRequested,
    standingsRetryVersion,
  ]);

  useEffect(() => {
    if (!isGroupKnockout || !groupsRequested) return undefined;
    const controller = new AbortController();

    fetchCompetitionGroups(
      competition.competition_key,
      competition.season_key,
      { signal: controller.signal },
    )
      .then((response) => {
        if (!response.ok) throw new Error(`Competition groups request failed: ${response.status}`);
        return response.json();
      })
      .then((payload) => {
        if (controller.signal.aborted) return;
        setGroups({
          items: Array.isArray(payload?.groups) ? payload.groups : [],
          loading: false,
          loaded: true,
          failed: false,
        });
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        console.error("Failed to load competition groups:", error);
        setGroups({ items: [], loading: false, loaded: false, failed: true });
      });

    return () => controller.abort();
  }, [
    competition.competition_key,
    competition.season_key,
    groupsRequested,
    groupsRetryVersion,
    isGroupKnockout,
  ]);

  useEffect(() => {
    if (!hasKnockoutTab || !knockoutRequested) return undefined;
    const controller = new AbortController();

    fetchCompetitionKnockout(
      competition.competition_key,
      competition.season_key,
      { signal: controller.signal },
    )
      .then((response) => {
        if (!response.ok) throw new Error(`Competition knockout request failed: ${response.status}`);
        return response.json();
      })
      .then((payload) => {
        if (controller.signal.aborted) return;
        const items = Array.isArray(payload?.rounds)
          ? payload.rounds.map((round) => ({
            ...round,
            matches: Array.isArray(round?.matches)
              ? round.matches.map(normalizeMatchPayload)
              : [],
          }))
          : [];
        setKnockout({ items, loading: false, loaded: true, failed: false });
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        console.error("Failed to load competition knockout rounds:", error);
        setKnockout({ items: [], loading: false, loaded: false, failed: true });
      });

    return () => controller.abort();
  }, [
    competition.competition_key,
    competition.season_key,
    hasKnockoutTab,
    knockoutRequested,
    knockoutRetryVersion,
  ]);

  const selectedScope = useMemo(
    () => fullMatches.scopeModel.scopes.find((scope) => scope.key === selectedScopeKey) || null,
    [fullMatches.scopeModel.scopes, selectedScopeKey],
  );
  const displayedMatches = useMemo(
    () => fullMatches.scopeModel.mode === "fallback"
      ? fullMatches.items
      : selectedScope?.matches || [],
    [fullMatches.items, fullMatches.scopeModel.mode, selectedScope],
  );
  const matchGroups = useMemo(
    () => groupMatchesByDate(displayedMatches, lang),
    [displayedMatches, lang],
  );
  const usesProgressiveGroups = fullMatches.scopeModel.mode !== "round"
    && matchGroups.length > INITIAL_VISIBLE_MATCH_GROUPS;
  const visibleMatchGroups = useMemo(
    () => usesProgressiveGroups
      ? visibleGroupSlice(matchGroups, visibleMatchGroupCount)
      : matchGroups,
    [matchGroups, usesProgressiveGroups, visibleMatchGroupCount],
  );
  const hasMoreMatchGroups = usesProgressiveGroups && visibleMatchGroupCount < matchGroups.length;
  const loadMoreMatchGroups = useCallback(() => {
    setVisibleMatchGroupCount((current) => nextVisibleGroupCount(current, matchGroups.length));
  }, [matchGroups.length]);
  const selectMatchScope = useCallback((scopeKey) => {
    const scope = fullMatches.scopeModel.scopes.find((candidate) => candidate.key === scopeKey);
    if (!scope) return;
    setSelectedScopeKey(scopeKey);
    setVisibleMatchGroupCount(initialVisibleGroupCount(groupMatchesByDate(scope.matches, "en").length));
  }, [fullMatches.scopeModel.scopes]);

  useEffect(() => {
    if (activeTab !== "matches" || !hasMoreMatchGroups || typeof IntersectionObserver === "undefined") {
      return undefined;
    }

    const sentinel = matchGroupSentinelRef.current;
    if (!sentinel) return undefined;

    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        observer.disconnect();
        loadMoreMatchGroups();
      }
    }, { rootMargin: "240px 0px" });
    observer.observe(sentinel);

    return () => observer.disconnect();
  }, [activeTab, hasMoreMatchGroups, loadMoreMatchGroups]);
  const primaryMatch = useMemo(
    () => overviewMatch(overviewMatches.items),
    [overviewMatches.items],
  );
  const overviewScope = useMemo(() => {
    const model = buildCompetitionMatchScopes(overviewMatches.items, competition);
    const relevant = selectRelevantRound(model.scopes);
    return model.scopes.find((scope) => scope.key === relevant.scopeKey);
  }, [overviewMatches.items, competition]);
  const previewMatches = useMemo(
    () => overviewMatches.items
      .filter((match) => match !== primaryMatch)
      .filter((match) => isLiveMatch(match) || isFutureMatchStatus(match) || isResultTabMatch(match)),
    [overviewMatches.items, primaryMatch],
  );
  const toggleMatchEvents = (match) => {
    const identity = competitionEventIdentity(competition, match);
    const identityKey = competitionEventIdentityKey(identity);
    if (!identityKey || !canShowCompetitionEvents(competition, match)) return;

    const activeRequest = eventRequestRef.current;
    if (selectedEventIdentityKey === identityKey) {
      if (activeRequest?.identityKey === identityKey) {
        eventRequestVersionRef.current += 1;
        activeRequest.controller.abort();
        eventRequestRef.current = null;
        setEventStatesByIdentity((current) => ({
          ...current,
          [identityKey]: {
            ...(current[identityKey] || EMPTY_EVENT_STATE),
            loading: false,
          },
        }));
      }
      setSelectedEventIdentityKey(null);
      return;
    }

    setSelectedEventIdentityKey(identityKey);
    const cachedState = eventStatesByIdentity[identityKey];
    if (
      activeRequest?.identityKey === identityKey
      && activeRequest.controller.signal.aborted !== true
    ) return;

    if (activeRequest) {
      activeRequest.controller.abort();
      setEventStatesByIdentity((current) => ({
        ...current,
        [activeRequest.identityKey]: {
          ...(current[activeRequest.identityKey] || EMPTY_EVENT_STATE),
          loading: false,
        },
      }));
    }
    if (cachedState?.loaded && !isLiveMatch(match)) return;

    const controller = new AbortController();
    const version = eventRequestVersionRef.current + 1;
    eventRequestVersionRef.current = version;
    eventRequestRef.current = { controller, identityKey, version };
    setEventStatesByIdentity((current) => ({
      ...current,
      [identityKey]: {
        events: current[identityKey]?.events || [],
        failed: false,
        loaded: false,
        loading: true,
        unavailable: false,
      },
    }));

    fetchCompetitionMatchEvents(
      identity.competition_key,
      identity.season_key,
      identity.match_id,
      { signal: controller.signal },
    )
      .then((response) => {
        if (!response.ok) {
          const error = new Error("Competition events request failed");
          error.status = response.status;
          throw error;
        }
        return response.json();
      })
      .then((payload) => {
        if (!isCurrentEventRequest(eventRequestRef.current, identityKey, version)) return;
        setEventStatesByIdentity((current) => ({
          ...current,
          [identityKey]: {
            events: Array.isArray(payload?.events) ? payload.events : [],
            failed: false,
            loaded: true,
            loading: false,
            unavailable: false,
          },
        }));
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        if (!isCurrentEventRequest(eventRequestRef.current, identityKey, version)) return;
        const failureKind = eventRequestFailureKind(error.status);
        console.error("Failed to load competition match events", {
          status: Number(error.status) || 0,
        });
        setEventStatesByIdentity((current) => ({
          ...current,
          [identityKey]: {
            events: [],
            failed: failureKind === "failed",
            loaded: false,
            loading: false,
            unavailable: failureKind === "unavailable",
          },
        }));
      })
      .finally(() => {
        if (isCurrentEventRequest(eventRequestRef.current, identityKey, version)) {
          eventRequestRef.current = null;
        }
      });
  };
  const renderDisplayMatchCard = (match, key) => {
    const eventIdentity = competitionEventIdentity(competition, match);
    const eventIdentityKey = competitionEventIdentityKey(eventIdentity);
    const eventState = eventStatesByIdentity[eventIdentityKey] || EMPTY_EVENT_STATE;

    return (
      <DisplayMatchCard
        favoriteIdentityKeys={favoriteIdentityKeys}
        favoritePendingKeys={favoritePendingKeys}
        onFavoriteToggle={onFavoriteToggle}
        telegramId={telegramId}
        canAddReminders={canAddReminders}
        competition={competition}
        eventIdentityKey={eventIdentityKey}
        eventState={eventState}
        isEventExpanded={selectedEventIdentityKey === eventIdentityKey}
        key={key}
        lang={lang}
        match={match}
        onEventToggle={toggleMatchEvents}
        onReminderToggle={onReminderToggle}
        reminderIdentityKeys={reminderIdentityKeys}
        reminderPendingKeys={reminderPendingKeys}
        t={t}
      />
    );
  };


  const selectTab = (tab) => {
    setActiveTab(tab);
    if (tab === "matches" && !fullMatchesRequested) {
      setFullMatches((current) => ({ ...current, loading: true }));
      setFullMatchesRequested(true);
    }
    if (tab === "teams" && !teamsRequested) {
      setTeams((current) => ({ ...current, loading: true }));
      setTeamsRequested(true);
    }
    if (tab === "standings" && isLeague && !standingsRequested) {
      setStandings((current) => ({ ...current, loading: true }));
      setStandingsRequested(true);
    }
    if (tab === "groups" && isGroupKnockout && !groupsRequested) {
      setGroups((current) => ({ ...current, loading: true }));
      setGroupsRequested(true);
    }
    if (tab === "knockout" && hasKnockoutTab && !knockoutRequested) {
      setKnockout((current) => ({ ...current, loading: true }));
      setKnockoutRequested(true);
    }
  };
  const retryOverviewMatches = () => {
    setOverviewMatches((current) => ({ ...current, loading: true, failed: false }));
    setOverviewRetryVersion((version) => version + 1);
  };
  const retryFullMatches = () => {
    setFullMatches((current) => ({ ...current, loading: true, failed: false }));
    setFullMatchesRetryVersion((version) => version + 1);
  };
  const retryTeams = () => {
    setTeams((current) => ({ ...current, loading: true, failed: false }));
    setTeamsRetryVersion((version) => version + 1);
  };
  const retryStandings = () => {
    setStandings((current) => ({ ...current, loading: true, failed: false }));
    setStandingsRetryVersion((version) => version + 1);
  };
  const retryGroups = () => {
    setGroups((current) => ({ ...current, loading: true, failed: false }));
    setGroupsRetryVersion((version) => version + 1);
  };
  const retryKnockout = () => {
    setKnockout((current) => ({ ...current, loading: true, failed: false }));
    setKnockoutRetryVersion((version) => version + 1);
  };

  const renderOverviewMatches = () => {
    if (overviewMatches.loading) return <TabSkeleton />;
    if (overviewMatches.failed) return <RetryState message={t.competitionMatchesLoadError} onRetry={retryOverviewMatches} t={t} />;
    if (overviewMatches.items.length === 0) return <div className="home-empty-state">{t.competitionMatchesEmpty}</div>;

    return (
      <>
        {primaryMatch && (
          <section className="competition-preview-section">
            <h2>{isLiveMatch(primaryMatch) ? t.liveMatches : t.nextMatch}</h2>
            {renderDisplayMatchCard(
              primaryMatch,
              `${competition.competition_key}:${primaryMatch.id}`,
            )}
          </section>
        )}
        {[
          { title: t.liveMatches, items: previewMatches.filter(isLiveMatch) },
          { title: t.homeNextMatches, items: previewMatches.filter(isFutureMatchStatus) },
          { title: t.latestResults, items: previewMatches.filter(isResultTabMatch) },
        ].filter((section) => section.items.length > 0).map((section) => (
          <section className="competition-preview-section" key={section.title}>
            <h2>{section.title}</h2>
            <div className="competition-preview-matches">
              {section.items.slice(0, 3).map((match, index) => renderDisplayMatchCard(
                match,
                `${competition.competition_key}:${match.id ?? index}`,
              ))}
            </div>
          </section>
        ))}
      </>
    );
  };

  const renderStandingsPreview = () => {
    if (!isLeague) return null;

    return (
      <section className="competition-preview-section">
        <h2>{t.standingsPreview}</h2>
        {standings.loading ? (
          <StandingsSkeleton preview />
        ) : standings.failed ? (
          <RetryState message={t.standingsLoadError} onRetry={retryStandings} t={t} />
        ) : standings.loaded && standings.items.length === 0 ? (
          <div className="home-empty-state">{t.standingsEmpty}</div>
        ) : (
          <StandingsTable lang={lang} preview rows={standings.items.slice(0, 5)} t={t} />
        )}
      </section>
    );
  };

  const renderGroupsPreview = () => {
    if (!isGroupKnockout) return null;

    return (
      <section className="competition-preview-section">
        <h2>{t.groupsPreview}</h2>
        {groups.loading ? (
          <StandingsSkeleton preview />
        ) : groups.failed ? (
          <RetryState message={t.groupsLoadError} onRetry={retryGroups} t={t} />
        ) : groups.loaded && groups.items.length === 0 ? (
          <div className="home-empty-state">{t.groupsEmpty}</div>
        ) : (
          <div className="competition-groups-grid">
            {groups.items.slice(0, 2).map((group, index) => (
              <GroupTable
                group={group}
                key={group.group_key || index}
                lang={lang}
                preview
                t={t}
              />
            ))}
          </div>
        )}
      </section>
    );
  };

  const renderOverview = () => (
    <div className="competition-overview-content">
      {(divisionLabel || overviewScope || teams.loaded) && (
        <div className="competition-overview-summary">
          {divisionLabel && <span>{divisionLabel}</span>}
          {overviewScope && <span>{scopeLabel(overviewScope, lang)}</span>}
          {teams.loaded && <span>{t.teams}: {teams.items.length}</span>}
        </div>
      )}
      {renderOverviewMatches()}
      {renderStandingsPreview()}
      {renderGroupsPreview()}
    </div>
  );

  const renderMatches = () => {
    if (fullMatches.loading) return <TabSkeleton />;
    if (fullMatches.failed) return <RetryState message={t.competitionMatchesLoadError} onRetry={retryFullMatches} t={t} />;
    if (fullMatches.items.length === 0) return <div className="home-empty-state">{t.competitionMatchesEmpty}</div>;

    return (
      <>
        {fullMatches.scopeModel.mode !== "fallback" && (
          <RoundSelector
            lang={lang}
            mode={fullMatches.scopeModel.mode}
            onSelect={selectMatchScope}
            relevantReason={relevantScope.reason}
            relevantScopeKey={relevantScope.scopeKey}
            scopes={fullMatches.scopeModel.scopes}
            selectedScopeKey={selectedScopeKey}
            t={t}
          />
        )}
        <div className="competition-match-groups">
          {visibleMatchGroups.map((group) => (
            <section className="match-day-group" key={group.dateKey}>
              <h2 className="match-day-header">{group.label || t.dateUnavailable}</h2>
              <div className="match-day-list">
                {group.matches.map((match, index) => renderDisplayMatchCard(
                  match,
                  `${competition.competition_key}:${match.id ?? index}`,
                ))}
              </div>
            </section>
          ))}
          {hasMoreMatchGroups && (
            <div className="competition-match-more" ref={matchGroupSentinelRef}>
              <button onClick={loadMoreMatchGroups} type="button">
                {t.loadMoreMatches}
              </button>
            </div>
          )}
        </div>
      </>
    );
  };

  const renderTeams = () => {
    if (teams.loading) return <TabSkeleton />;
    if (teams.failed) return <RetryState message={t.competitionTeamsLoadError} onRetry={retryTeams} t={t} />;
    if (teams.loaded && teams.items.length === 0) return <div className="home-empty-state">{t.competitionTeamsEmpty}</div>;

    return (
      <>
        <div className="competition-team-grid">
        {teams.items.map((team, index) => {
          const hasCanonicalIdentity = team.id !== undefined && team.id !== null;
          const identityKey = hasCanonicalIdentity
            ? `${competition.competition_key}:${String(team.id)}`
            : "";
          const isFavorite = hasCanonicalIdentity && favoriteIdentityKeys.has(identityKey);
          const isPending = hasCanonicalIdentity && favoritePendingKeys.has(identityKey);
          const showFavoriteAction = hasCanonicalIdentity && (isFavorite || canAddFavorites);

          return (
            <div className="competition-team-row" key={team.id || team.team_key || index}>
              <TeamFlag
                flagEmoji={team.emoji || team.flag}
                logoUrl={team.logo || team.logo_url || ""}
                teamName={team.name_en || team.team_name || ""}
              />
              <button className="mp-team-link" disabled={!actions || !team.id} onClick={()=>actions.team(competition.competition_key,team.id,teamName(team,lang),team.logo,competition.season_key)}>{teamName(team, lang)}</button>
              {showFavoriteAction && (
                <button
                  aria-label={`${isFavorite ? t.removeFavorite : t.addFavorite}: ${teamName(team, lang)}`}
                  aria-busy={isPending}
                  aria-pressed={isFavorite}
                  className={`competition-team-favorite ${isFavorite ? "active" : ""}`}
                  disabled={!telegramId || isPending}
                  onClick={() => onFavoriteToggle(competition, team)}
                  type="button"
                >
                  <span aria-hidden="true">{isFavorite ? "★" : "☆"}</span>
                  {isPending ? t.favoriteSaving : (isFavorite ? t.removeFavorite : t.addFavorite)}
                </button>
              )}
            </div>
          );
        })}
        </div>
      </>
    );
  };

  const renderStandings = () => {
    if (standings.loading) return <StandingsSkeleton />;
    if (standings.failed) return <RetryState message={t.standingsLoadError} onRetry={retryStandings} t={t} />;
    if (standings.loaded && standings.items.length === 0) return <div className="home-empty-state">{t.standingsEmpty}</div>;
    return <StandingsTable lang={lang} rows={standings.items} t={t} />;
  };

  const renderGroups = () => {
    if (groups.loading) return <StandingsSkeleton />;
    if (groups.failed) return <RetryState message={t.groupsLoadError} onRetry={retryGroups} t={t} />;
    if (groups.loaded && groups.items.length === 0) return <div className="home-empty-state">{t.groupsEmpty}</div>;

    return (
      <div className="competition-groups-grid">
        {groups.items.map((group, index) => (
          <GroupTable
            group={group}
            key={group.group_key || index}
            lang={lang}
            t={t}
          />
        ))}
      </div>
    );
  };

  const renderKnockout = () => {
    if (knockout.loading) {
      return (
        <div className="competition-loading-state" role="status">
          <span>{t.knockoutLoading}</span>
          <TabSkeleton />
        </div>
      );
    }
    if (knockout.failed) return <RetryState message={t.knockoutLoadError} onRetry={retryKnockout} t={t} />;
    if (knockout.loaded && knockout.items.length === 0) return <div className="home-empty-state">{t.knockoutEmpty}</div>;

    return (
      <div className="competition-knockout-rounds">
        {knockout.items.map((round, index) => (
          <KnockoutRound
            competitionKey={competition.competition_key}
            key={`${round.round_key || "round"}:${index}`}
            lang={lang}
            round={round}
            renderMatch={(match, matchIndex) => renderDisplayMatchCard(
              match,
              `${competition.competition_key}:${round.round_key}:${match.id ?? matchIndex}`,
            )}
            t={t}
          />
        ))}
      </div>
    );
  };

  const renderActiveTab = () => {
    if (activeTab === "overview") return renderOverview();
    if (activeTab === "matches") return renderMatches();
    if (activeTab === "standings") return renderStandings();
    if (activeTab === "groups") return renderGroups();
    if (activeTab === "knockout") return renderKnockout();
    if (activeTab === "teams") return renderTeams();
    return <div className="home-empty-state">{t.competitionDataUnavailable}</div>;
  };

  return (
    <section className="competition-detail-shell">
      <button className="competition-back-button" onClick={onBack} type="button">
        <span aria-hidden="true">{lang === "fa" ? "→" : "←"}</span>
        {t.backToCompetitions}
      </button>

      <div className="competition-detail-identity">
        <CompetitionLogo competition={presentation} eager lang={lang} />
        <div>
          <h1>{getCompetitionName(presentation, lang)}</h1>
          {competition.season_key && <p>{t.season}: <bdi dir="ltr">{formatSeasonLabel(competition.season_key)}</bdi></p>}
        </div>
      </div>
      {divisionSelector}

      {reminderMessage && <p className="status-message">{reminderMessage}</p>}
      {tabs.length > 0 ? (
        <>
          <CompetitionTabs activeTab={activeTab} onChange={selectTab} tabs={tabs} t={t} />
          <div className="competition-tab-content" role="tabpanel">{renderActiveTab()}</div>
        </>
      ) : (
        <div className="home-empty-state">{t.competitionDataUnavailable}</div>
      )}
    </section>
  );
}

export default function CompetitionPage(props) {
  if (competitionExperience(props.competition) === "archive") {
    return <ArchivedCompetitionPage {...props} />;
  }

  return <ActiveCompetitionPage {...props} />;
}
