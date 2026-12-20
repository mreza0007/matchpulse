import { useEffect, useMemo, useRef, useState } from "react";
import "@fontsource-variable/vazirmatn";
import "./App.css";
import Explore from "./pages/Explore.jsx";
import Personal from "./pages/Personal.jsx";
import { ExploreContext } from "./utils/explore.js";
import "./pulse.css";
import { useTransientFeedback } from "./hooks/useTransientFeedback.js";
import { favoriteDisplayName } from "./utils/favorites.js";
import { COMPETITIONS } from "./config/competitions.js";
import { translations } from "./config/translations.js";
import { competitionNavigationKey } from "./utils/competitionPresentation.js";
import {
  fetchCompetitionMatches,
  fetchCompetitionTeams,
  fetchMatchEvents,
  fetchWorldCupSummary,
} from "./api/football.js";
import {
  createReminder,
  deleteReminder,
  fetchPredictions,
  fetchPredictionStats,
  fetchReminders,
  savePrediction,
  saveTelegramUser,
} from "./api/user.js";
import {
  addFavoriteTeam,
  deleteFavoriteTeam,
  fetchFavoriteTeams,
} from "./api/favorites.js";
import MatchCard from "./components/matches/MatchCard.jsx";
import AppHeader from "./components/layout/AppHeader.jsx";
import BottomNav from "./components/layout/BottomNav.jsx";
import WorldCupArchive from "./components/worldcup/WorldCupArchive.jsx";
import HomePage from "./pages/HomePage.jsx";
import LivePage from "./pages/LivePage.jsx";
import CompetitionsPage from "./pages/CompetitionsPage.jsx";
import NewsPage from "./pages/NewsPage.jsx";
import PredictionsPage from "./pages/PredictionsPage.jsx";
import ProfilePage from "./pages/ProfilePage.jsx";
import {
  getMatchScoreSignature,
  isFinishedMatch,
  isFutureMatchStatus,
  isLiveMatch,
  isResultTabMatch,
  matchesAreEqual,
  normalizeMatchStatus,
  normalizeMatchPayload,
  toPersianDigits,
} from "./utils/matches.js";
import { getKickoffTime, groupMatchesByDate } from "./utils/dates.js";
import { normalizeTeamKey } from "./utils/teams.js";
import { supportsNewCompetitionAction } from "./utils/competitionCapabilities.js";
import {
  buildReminderIdentitySet,
  finishReminderMutation,
  isReminderEligibleMatch,
  isActiveReminder,
  reminderErrorTranslationKey,
  reminderIdentityFromMatch,
  reminderIdentityFromRecord,
  reminderIdentityKey,
  reminderIdentityKeyFromRecord,
  tryBeginReminderMutation,
} from "./utils/reminders.js";

const EMPTY_SET = new Set();
const LEGACY_INLINE_MATCH_ACTIONS_ENABLED = false;
const LEGACY_MATCH_TABS = new Set(["upcoming", "past"]);

function BrandLogo({ competition, lang }) {
  const [hasError, setHasError] = useState(false);
  const label = competition.labels[lang] || competition.labels.en;
  const showImage = Boolean(competition.logoSrc) && !hasError;

  return (
    <div className="brand-logo" aria-label={label}>
      {showImage ? (
        <img
          className="brand-logo-img"
          src={competition.logoSrc}
          alt={label}
          onError={() => setHasError(true)}
        />
      ) : (
        <span className="brand-logo-fallback">{competition.logoFallback}</span>
      )}
    </div>
  );
}

function favoriteIdentityKey(competitionKey, teamId) {
  return `${competitionKey}:${String(teamId)}`;
}

function favoriteFailureStatus(status) {
  if (status === 503) return "migration";
  if (status === 502) return "provider";
  return "error";
}

function App() {
  const initialTelegramUser = window.Telegram?.WebApp?.initDataUnsafe?.user || null;
  const [lang, setLang] = useState(() => {
    try { return localStorage.getItem("mp-lang")==="en" ? "en" : "fa"; }
    catch { return "fa"; }
  });
  useEffect(()=>{
    document.documentElement.lang=lang;
    document.documentElement.dir=lang==="fa"?"rtl":"ltr";
    try { localStorage.setItem("mp-lang",lang); } catch { /* Optional in private WebViews. */ }
  },[lang]);
  const [initialCompetitionKey, setInitialCompetitionKey] = useState(() => competitionNavigationKey(window.location));
  const [activeTab, setActiveTab] = useState(initialCompetitionKey ? "competitions" : "home");
  const [selectedCompetitionKey, setSelectedCompetitionKey] = useState("worldcup2026");
  const [telegramUser] = useState(initialTelegramUser);
  const [isUserSaved, setIsUserSaved] = useState(false);

  const [matches, setMatches] = useState([]);
  const [isLoadingMatches, setIsLoadingMatches] = useState(true);
  const [matchesError, setMatchesError] = useState("");
  const [currentTime, setCurrentTime] = useState(0);
  const [worldcupSummary, setWorldcupSummary] = useState(null);
  const [isLoadingWorldcupSummary, setIsLoadingWorldcupSummary] = useState(true);
  const [worldcupSummaryError, setWorldcupSummaryError] = useState("");
  const [teams, setTeams] = useState([]);
  const [favoriteTeams, setFavoriteTeams] = useState([]);
  const [favoriteFeedback, setFavoriteMessage, dismissFavoriteFeedback] = useTransientFeedback();
  const favoriteMessage = favoriteFeedback?.message || "";
  const [favoriteStatus, setFavoriteStatus] = useState(
    initialTelegramUser?.id ? "loading" : "idle",
  );
  const [favoriteMeta, setFavoriteMeta] = useState({ resolutionErrors: 0, unresolvedCount: 0 });
  const [favoritePendingKeys, setFavoritePendingKeys] = useState(() => new Set());
  const [reminders, setReminders] = useState([]);
  const [reminderMessage, setReminderMessage] = useState("");
  const [reminderPendingKeys, setReminderPendingKeys] = useState(() => new Set());
  const [predictionsByMatch, setPredictionsByMatch] = useState({});
  const [predictionStats, setPredictionStats] = useState({ points: 0, correct: 0, wrong: 0, pending: 0, total: 0 });
  const [savingPredictionMatchId, setSavingPredictionMatchId] = useState(null);
  const [predictionSavedMatchId, setPredictionSavedMatchId] = useState(null);
  const [predictionLockedMatchIds, setPredictionLockedMatchIds] = useState(() => new Set());
  const [predictionErrorMatchIds, setPredictionErrorMatchIds] = useState(() => new Set());
  const [selectedMatchId, setSelectedMatchId] = useState(null);
  const [matchEventsById, setMatchEventsById] = useState({});
  const [eventUnavailableMatchIds, setEventUnavailableMatchIds] = useState(() => new Set());
  const [eventFailedMatchIds, setEventFailedMatchIds] = useState(() => new Set());
  const [loadingEventsId, setLoadingEventsId] = useState(null);
  const [scoreChangedMatchIds, setScoreChangedMatchIds] = useState(() => new Set());
  const scoreChangeTimeouts = useRef(new Map());
  const eventRequestController = useRef(null);
  const favoriteMutationVersion = useRef(0);
  const favoritePendingKeysRef = useRef(new Set());
  const favoriteMutationControllers = useRef(new Set());
  const favoriteRequestController = useRef(null);
  const reminderLoadVersion = useRef(0);
  const reminderMutationVersion = useRef(0);
  const reminderPendingKeysRef = useRef(new Set());
  const predictionMutationVersion = useRef(0);
  const predictionSaveRequests = useRef(new Map());

  const t = translations[lang];
  const telegramId = telegramUser?.id;
  const shouldLoadLegacyMatches = LEGACY_MATCH_TABS.has(activeTab);
  const shouldLoadLegacyTeams = shouldLoadLegacyMatches;
  const shouldLoadLegacyWorldCupSummary = activeTab === "worldcup";
  const selectedCompetition = COMPETITIONS[selectedCompetitionKey] || COMPETITIONS.worldcup2026;
  const selectedCompetitionLabel = selectedCompetition.labels[lang] || selectedCompetition.labels.en;
  const heroEyebrow = selectedCompetitionKey === "worldcup2026"
    ? t.worldCup
    : selectedCompetitionLabel;
  const heroSubtitle = selectedCompetitionKey === "worldcup2026"
    ? t.subtitle
    : selectedCompetition.subtitles[lang] || selectedCompetition.subtitles.en;

  const favoriteIdentityKeys = useMemo(
    () => new Set(favoriteTeams.map(
      (team) => `${team.competition_key}:${String(team.team_id)}`,
    )),
    [favoriteTeams],
  );

  const reminderIdentityKeys = useMemo(
    () => buildReminderIdentitySet(reminders.filter((reminder) => isActiveReminder(reminder))),
    [reminders],
  );

  const predictionResultsVersion = useMemo(
    () => JSON.stringify(matches.map((match) => [
      match.id,
      match.status,
      match.is_finished,
      match.result,
      match.home_score,
      match.away_score,
      match.penalty_winner_side,
    ])),
    [matches],
  );

  const teamsByName = useMemo(() => {
    const lookup = new Map();
    teams.forEach((team) => {
      if (team.name_en) lookup.set(team.name_en, team);
      if (team.name_fa) lookup.set(team.name_fa, team);
    });
    return lookup;
  }, [teams]);

  const getTeamDisplayName = (team) => favoriteDisplayName(team, lang) || t.favoriteUnavailableTeam;

  const teamFromMatch = (match, side) => ({
    id: match[`${side}_team_id`] || match[`${side}_en`] || match[`${side}_fa`] || `${match.id}-${side}`,
    team_key: normalizeTeamKey(match[`${side}_en`] || match[`${side}_fa`] || match[`${side}_team`]),
    team_name: match[`${side}_en`] || match[`${side}_fa`] || match[`${side}_team`],
    name_en: match[`${side}_en`] || match[`${side}_team`] || "",
    name_fa: match[`${side}_fa`] || match[`${side}_en`] || "",
    emoji: match[`${side}_flag`] || "\u26bd",
    flag: match[`${side}_flag`] || "\u26bd",
  });

  const futureMatches = useMemo(
    () => matches
      .map((match, originalIndex) => ({ match, originalIndex }))
      .filter(
        ({ match }) =>
          match.is_finished !== true &&
          match.is_live !== true &&
          !isFinishedMatch(match) &&
          !isLiveMatch(match) &&
          isFutureMatchStatus(match),
      )
      .map(({ match, originalIndex }) => ({ match, originalIndex, kickoffTime: getKickoffTime(match) }))
      .filter(({ match, kickoffTime }) => (
        Number.isFinite(kickoffTime)
          ? kickoffTime > currentTime
          : normalizeMatchStatus(match) === "upcoming"
      ))
      .sort((first, second) => {
        const firstHasKickoff = Number.isFinite(first.kickoffTime);
        const secondHasKickoff = Number.isFinite(second.kickoffTime);

        if (firstHasKickoff && secondHasKickoff) return first.kickoffTime - second.kickoffTime;
        if (firstHasKickoff) return -1;
        if (secondHasKickoff) return 1;
        return first.originalIndex - second.originalIndex;
      })
      .map(({ match }) => match),
    [currentTime, matches],
  );

  const upcomingOnlyMatches = futureMatches;

  const pastOnlyMatches = useMemo(
    () => matches
      .filter((match) => isResultTabMatch(match))
      .map((match) => ({ match, kickoffTime: getKickoffTime(match) }))
      .sort((first, second) => second.kickoffTime - first.kickoffTime)
      .map(({ match }) => match),
    [matches],
  );

  const upcomingMatchGroups = useMemo(
    () => groupMatchesByDate(upcomingOnlyMatches, lang),
    [lang, upcomingOnlyMatches],
  );

  const pastMatchGroups = useMemo(
    () => groupMatchesByDate(pastOnlyMatches, lang),
    [lang, pastOnlyMatches],
  );

  useEffect(() => {
    if (!pastOnlyMatches.length) return;

    const firstResult = pastOnlyMatches[0];
    const lastResult = pastOnlyMatches[pastOnlyMatches.length - 1];
    console.debug(
      "[RESULTS_DEBUG]",
      `first_result=${firstResult?.home_en || ""} vs ${firstResult?.away_en || ""}`,
      `last_result=${lastResult?.home_en || ""} vs ${lastResult?.away_en || ""}`,
      `count=${pastOnlyMatches.length}`,
    );
  }, [pastOnlyMatches]);

  useEffect(() => {
    const telegramWebApp = window.Telegram?.WebApp;
    if (!telegramWebApp) return;

    try {
      telegramWebApp.ready?.();
      telegramWebApp.expand?.();
      telegramWebApp.disableVerticalSwipes?.();
    } catch (error) {
      console.warn("Telegram WebApp initialization was not fully available:", error);
    }
  }, []);

  useEffect(() => {
    if (!shouldLoadLegacyWorldCupSummary) return undefined;
    const controller = new AbortController();

    // Existing behavior intentionally resets the archive request state when this effect starts.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setIsLoadingWorldcupSummary(true);
    setWorldcupSummaryError("");

    fetchWorldCupSummary({ signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(`World Cup summary request failed: ${response.status}`);
        return response.json();
      })
      .then((data) => {
        setWorldcupSummary(data);
        setWorldcupSummaryError("");
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        console.error("Failed to load World Cup summary:", error);
        setWorldcupSummaryError(t.worldcupArchiveError);
      })
      .finally(() => {
        if (!controller.signal.aborted) setIsLoadingWorldcupSummary(false);
      });

    return () => controller.abort();
  }, [shouldLoadLegacyWorldCupSummary, t.worldcupArchiveError]);

  useEffect(() => {
    if (!shouldLoadLegacyMatches) return undefined;
    const scoreTimeouts = scoreChangeTimeouts.current;
    const requestController = new AbortController();

    const markScoreChanged = (matchId) => {
      setScoreChangedMatchIds((currentIds) => new Set(currentIds).add(matchId));

      const existingTimeout = scoreTimeouts.get(matchId);
      if (existingTimeout) window.clearTimeout(existingTimeout);

      const timeout = window.setTimeout(() => {
        setScoreChangedMatchIds((currentIds) => {
          const nextIds = new Set(currentIds);
          nextIds.delete(matchId);
          return nextIds;
        });
        scoreTimeouts.delete(matchId);
      }, 1800);

      scoreTimeouts.set(matchId, timeout);
    };

    const updateMatches = (nextMatches) => {
      setMatches((currentMatches) => {
        const currentById = new Map(currentMatches.map((match) => [match.id, match]));
        let didChange = currentMatches.length !== nextMatches.length;

        const mergedMatches = nextMatches.map((nextMatch) => {
          const currentMatch = currentById.get(nextMatch.id);

          if (!currentMatch) {
            didChange = true;
            return nextMatch;
          }

          if (matchesAreEqual(currentMatch, nextMatch)) {
            return currentMatch;
          }

          didChange = true;

          if (
            currentMatch.status === "live" &&
            nextMatch.status === "live" &&
            getMatchScoreSignature(currentMatch) !== getMatchScoreSignature(nextMatch)
          ) {
            markScoreChanged(nextMatch.id);
          }

          return nextMatch;
        });

        return didChange ? mergedMatches : currentMatches;
      });
    };

    const loadMatches = (isInitialLoad = false) => {
      if (isInitialLoad) {
        setIsLoadingMatches(true);
        setMatchesError("");
      }

      return fetchCompetitionMatches(selectedCompetition, { signal: requestController.signal })
        .then((response) => {
          if (!response.ok) {
            throw new Error(`Matches request failed: ${response.status}`);
          }

          return response.json();
        })
        .then((data) => {
          setCurrentTime(Date.now());
          const normalizedMatches = Array.isArray(data.matches)
            ? data.matches.map(normalizeMatchPayload)
            : [];
          updateMatches(normalizedMatches);
          setMatchesError("");
        })
        .catch((error) => {
          if (error.name === "AbortError") return;
          console.error("Failed to load matches:", error);
          setMatchesError(t.matchesError);
        })
        .finally(() => {
          if (isInitialLoad && !requestController.signal.aborted) setIsLoadingMatches(false);
        });
    };

    loadMatches(true);
    const matchRefresh = window.setInterval(loadMatches, 30000);

    return () => {
      requestController.abort();
      window.clearInterval(matchRefresh);
      scoreTimeouts.forEach((timeout) => window.clearTimeout(timeout));
      scoreTimeouts.clear();
    };
  }, [selectedCompetition, shouldLoadLegacyMatches, t.matchesError]);

  useEffect(() => {
    if (!shouldLoadLegacyTeams) return undefined;
    const requestController = new AbortController();

    fetchCompetitionTeams(selectedCompetition, { signal: requestController.signal })
      .then((response) => {
        if (!response.ok) throw new Error(`Teams request failed: ${response.status}`);
        return response.json();
      })
      .then((data) => setTeams(Array.isArray(data.teams) ? data.teams : []))
      .catch((error) => {
        if (error.name !== "AbortError") console.error("Failed to load teams:", error);
      });

    return () => requestController.abort();
  }, [selectedCompetition, shouldLoadLegacyTeams]);

  useEffect(() => () => {
    eventRequestController.current?.abort();
    favoriteRequestController.current?.abort();
    favoriteMutationControllers.current.forEach((controller) => controller.abort());
    favoriteMutationControllers.current.clear();
  }, []);

  useEffect(() => {
    const reminderRequestVersion = ++reminderLoadVersion.current;
    if (!telegramId) return;

    saveTelegramUser(telegramId, telegramUser)
      .then((response) => {
        if (!response.ok) throw new Error(`User request failed: ${response.status}`);
        return response.json();
      })
      .then((data) => setIsUserSaved(Boolean(data.success)))
      .catch((error) => {
        console.error("Failed to save Telegram user:", error);
        setIsUserSaved(false);
      });

    const reminderMutationVersionAtRequest = reminderMutationVersion.current;
    fetchReminders(telegramId)
      .then((response) => {
        if (!response.ok) throw new Error(`Reminders request failed: ${response.status}`);
        return response.json();
      })
      .then((data) => {
        if (
          reminderLoadVersion.current !== reminderRequestVersion
          || reminderMutationVersion.current !== reminderMutationVersionAtRequest
        ) return;
        setReminders(Array.isArray(data.reminders) ? data.reminders : []);
      })
      .catch((error) => {
        if (reminderLoadVersion.current === reminderRequestVersion) {
          console.error("Failed to load reminders:", error);
        }
      });

    const predictionFetchVersion = predictionMutationVersion.current;
    fetchPredictions(telegramId)
      .then((response) => {
        if (!response.ok) throw new Error(`Predictions request failed: ${response.status}`);
        return response.json();
      })
      .then((data) => {
        if (predictionMutationVersion.current !== predictionFetchVersion) return;
        const predictions = Array.isArray(data.predictions) ? data.predictions : [];
        setPredictionsByMatch(Object.fromEntries(
          predictions.map((prediction) => [String(prediction.match_id), prediction.prediction]),
        ));
      })
      .catch((error) => console.error("Failed to load predictions:", error));

  }, [telegramId, telegramUser]);

  useEffect(() => {
    if (activeTab !== "profile" || !telegramId) return undefined;
    let cancelled = false;
    const refresh = async () => {
      if (document.hidden) return;
      const version = ++reminderLoadVersion.current;
      const mutation = reminderMutationVersion.current;
      try {
        const response = await fetchReminders(telegramId);
        if (!response.ok) throw new Error("Active reminders unavailable");
        const data = await response.json();
        if (!cancelled && version === reminderLoadVersion.current && mutation === reminderMutationVersion.current) {
          setReminders(Array.isArray(data.reminders) ? data.reminders : []);
          setReminderMessage("");
        }
      } catch {
        if (!cancelled && version === reminderLoadVersion.current) setReminderMessage(t.reminderProviderError);
      }
    };
    refresh();
    const timer = setInterval(refresh, 60000);
    document.addEventListener("visibilitychange",refresh);
    return () => { cancelled = true; clearInterval(timer); document.removeEventListener("visibilitychange",refresh); };
  }, [activeTab, telegramId, t.reminderProviderError]);

  useEffect(() => {
    favoriteRequestController.current?.abort();
    if (!telegramId) {
      return undefined;
    }

    const controller = new AbortController();
    const requestVersion = favoriteMutationVersion.current;
    favoriteRequestController.current = controller;

    fetchFavoriteTeams(telegramId, { signal: controller.signal })
      .then(async (response) => {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          const error = new Error(`Favorites request failed: ${response.status}`);
          error.status = response.status;
          throw error;
        }
        return data;
      })
      .then((data) => {
        if (controller.signal.aborted || favoriteMutationVersion.current !== requestVersion) return;
        setFavoriteTeams(Array.isArray(data.favorite_teams) ? data.favorite_teams : []);
        setFavoriteMeta({
          resolutionErrors: Number(data.resolution_errors) || 0,
          unresolvedCount: Number(data.unresolved_count) || 0,
        });
        setFavoriteStatus("ready");
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        if (favoriteMutationVersion.current !== requestVersion) return;
        console.error("Failed to load favorite teams:", error);
        setFavoriteStatus(favoriteFailureStatus(error.status));
      })
      .finally(() => {
        if (favoriteRequestController.current === controller) {
          favoriteRequestController.current = null;
        }
      });

    return () => controller.abort();
  }, [telegramId]);

  useEffect(() => {
    if (!telegramId || !predictionResultsVersion) return;

    fetchPredictionStats(telegramId)
      .then((response) => {
        if (!response.ok) throw new Error(`Prediction stats refresh failed: ${response.status}`);
        return response.json();
      })
      .then((data) => setPredictionStats({
        points: Number(data.points) || 0,
        correct: Number(data.correct) || 0,
        wrong: Number(data.wrong) || 0,
        pending: Number(data.pending) || 0,
        total: Number(data.total) || 0,
      }))
      .catch((error) => console.error("Failed to refresh prediction stats:", error));
  }, [predictionResultsVersion, telegramId]);

  const toggleLang = () => {
    setLang((current) => (current === "fa" ? "en" : "fa"));
  };

  const handleCompetitionChange = (competitionKey) => {
    if (!COMPETITIONS[competitionKey] || competitionKey === selectedCompetitionKey) return;

    eventRequestController.current?.abort();
    eventRequestController.current = null;
    scoreChangeTimeouts.current.forEach((timeout) => window.clearTimeout(timeout));
    scoreChangeTimeouts.current.clear();
    setMatches([]);
    setTeams([]);
    setIsLoadingMatches(true);
    setMatchesError("");
    setSelectedMatchId(null);
    setMatchEventsById({});
    setEventUnavailableMatchIds(new Set());
    setEventFailedMatchIds(new Set());
    setLoadingEventsId(null);
    setScoreChangedMatchIds(new Set());
    setReminderMessage("");
    setFavoriteMessage("");
    setSelectedCompetitionKey(competitionKey);
  };

  const readFavoriteResponse = async (response, operation) => {
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(`${operation} failed: ${response.status}`);
      error.status = response.status;
      throw error;
    }
    return data;
  };

  const favoriteMutationFailed = (error, fallbackMessage) => {
    if (error.name === "AbortError") return;
    console.error("Favorite mutation failed:", error);
    if (error.status === 503) {
      setFavoriteStatus("migration");
      setFavoriteMessage(t.favoriteMigrationRequired);
    } else if (error.status === 502) {
      setFavoriteMessage(t.favoriteProviderError);
    } else {
      setFavoriteMessage(fallbackMessage);
    }
  };

  const addScopedFavorite = (competitionKey, team) => {
    if (!telegramId) {
      setFavoriteMessage(t.favoriteIdentityRequired);
      return;
    }
    if (!competitionKey || team?.id === undefined || team?.id === null) return;

    const teamId = String(team.id);
    const identityKey = favoriteIdentityKey(competitionKey, teamId);
    if (favoritePendingKeysRef.current.has(identityKey)) return;
    favoritePendingKeysRef.current.add(identityKey);
    const displayName = getTeamDisplayName(team);
    const controller = new AbortController();
    favoriteMutationVersion.current += 1;
    favoriteMutationControllers.current.add(controller);
    setFavoritePendingKeys((current) => new Set(current).add(identityKey));
    setFavoriteMessage("");

    addFavoriteTeam({
      telegram_id: telegramId,
      competition_key: competitionKey,
      team_id: teamId,
    }, { signal: controller.signal })
      .then((response) => readFavoriteResponse(response, "Favorite add"))
      .then((data) => {
        const favorite = data.favorite;
        if (favorite?.competition_key && favorite?.team_id !== undefined) {
          setFavoriteTeams((current) => {
            const next = current.filter(
              (item) => favoriteIdentityKey(item.competition_key, item.team_id) !== identityKey,
            );
            next.push(favorite);
            return next;
          });
        }
        setFavoriteMeta({
          resolutionErrors: Number(data.resolution_errors) || 0,
          unresolvedCount: Number(data.unresolved_count) || 0,
        });
        setFavoriteStatus("ready");
        setFavoriteMessage(`${displayName} ${t.addedFavorite}`.trim(), "success");
      })
      .catch((error) => favoriteMutationFailed(error, t.favoriteAddError))
      .finally(() => {
        favoritePendingKeysRef.current.delete(identityKey);
        favoriteMutationControllers.current.delete(controller);
        setFavoritePendingKeys((current) => {
          const next = new Set(current);
          next.delete(identityKey);
          return next;
        });
      });
  };

  const removeScopedFavorite = (favorite) => {
    if (!telegramId) {
      setFavoriteMessage(t.favoriteIdentityRequired);
      return;
    }
    if (!favorite?.competition_key || favorite.team_id === undefined || favorite.team_id === null) return;

    const teamId = String(favorite.team_id);
    const identityKey = favoriteIdentityKey(favorite.competition_key, teamId);
    if (favoritePendingKeysRef.current.has(identityKey)) return;
    favoritePendingKeysRef.current.add(identityKey);
    const displayName = getTeamDisplayName(favorite);
    const controller = new AbortController();
    favoriteMutationVersion.current += 1;
    favoriteMutationControllers.current.add(controller);
    setFavoritePendingKeys((current) => new Set(current).add(identityKey));
    setFavoriteMessage("");

    deleteFavoriteTeam({
      telegram_id: telegramId,
      competition_key: favorite.competition_key,
      team_id: teamId,
    }, { signal: controller.signal })
      .then((response) => readFavoriteResponse(response, "Favorite delete"))
      .then((data) => {
        setFavoriteTeams((current) => current.filter(
          (item) => favoriteIdentityKey(item.competition_key, item.team_id) !== identityKey,
        ));
        setFavoriteMeta({
          resolutionErrors: Number(data.resolution_errors) || 0,
          unresolvedCount: Number(data.unresolved_count) || 0,
        });
        setFavoriteStatus("ready");
        setFavoriteMessage(`${displayName} ${t.removedFavorite}`.trim(), "success");
      })
      .catch((error) => favoriteMutationFailed(error, t.favoriteRemoveError))
      .finally(() => {
        favoritePendingKeysRef.current.delete(identityKey);
        favoriteMutationControllers.current.delete(controller);
        setFavoritePendingKeys((current) => {
          const next = new Set(current);
          next.delete(identityKey);
          return next;
        });
      });
  };

  const toggleScopedFavorite = (competition, team) => {
    const competitionKey = competition?.competition_key;
    if (!competitionKey || team?.id === undefined || team?.id === null) return;
    const identityKey = favoriteIdentityKey(competitionKey, team.id);
    if (favoriteIdentityKeys.has(identityKey)) {
      const favorite = favoriteTeams.find(
        (item) => favoriteIdentityKey(item.competition_key, item.team_id) === identityKey,
      );
      if (favorite) removeScopedFavorite(favorite);
    } else if (supportsNewCompetitionAction(competition, "supports_favorites")) {
      addScopedFavorite(competitionKey, team);
    }
  };

  const reminderFailureMessage = (status) => (
    t[reminderErrorTranslationKey(status)] || t.reminderError || t.unavailable
  );
  const beginReminderMutation = (identityKey) => {
    if (!tryBeginReminderMutation(reminderPendingKeysRef.current, identityKey)) {
      return false;
    }
    setReminderPendingKeys(new Set(reminderPendingKeysRef.current));
    return true;
  };
  const endReminderMutation = (identityKey) => {
    finishReminderMutation(reminderPendingKeysRef.current, identityKey);
    setReminderPendingKeys(new Set(reminderPendingKeysRef.current));
  };
  const reminderResponse = (response) => {
    if (response.ok) return response.json();
    const error = new Error("Reminder request failed");
    error.status = response.status;
    throw error;
  };

  const addReminder = (competition, match) => {
    const identity = reminderIdentityFromMatch(competition, match);
    const identityKey = reminderIdentityKey(identity);
    if (
      !identity
      || !supportsNewCompetitionAction(competition, "supports_reminders")
      || !isReminderEligibleMatch(match)
    ) {
      setReminderMessage(t.reminderIneligible);
      return;
    }
    if (!telegramId) {
      setReminderMessage(t.unavailable);
      return;
    }
    if (!beginReminderMutation(identityKey)) return;

    setReminderMessage("");
    createReminder(telegramId, identity)
      .then(reminderResponse)
      .then((data) => {
        const serverReminders = Array.isArray(data.reminders) ? data.reminders : [];
        const serverReminder = serverReminders.find(
          (item) => reminderIdentityKeyFromRecord(item) === identityKey,
        );
        if (!serverReminder) throw new Error("Reminder response unavailable");
        reminderMutationVersion.current += 1;
        setReminders((current) => [
          ...current.filter(
            (item) => reminderIdentityKeyFromRecord(item) !== identityKey,
          ),
          serverReminder,
        ]);
        setReminderMessage(t.addedReminder);
      })
      .catch((error) => {
        console.error("Failed to add reminder", { status: error.status || 0 });
        setReminderMessage(reminderFailureMessage(error.status));
      })
      .finally(() => endReminderMutation(identityKey));
  };

  const removeReminder = (reminder) => {
    const identity = reminderIdentityFromRecord(reminder);
    const identityKey = reminderIdentityKey(identity);
    if (!identity) {
      setReminderMessage(t.reminderStale);
      return;
    }
    if (!telegramId) {
      setReminderMessage(t.unavailable);
      return;
    }
    if (!beginReminderMutation(identityKey)) return;

    setReminderMessage("");
    deleteReminder(telegramId, identity)
      .then(reminderResponse)
      .then(() => {
        reminderMutationVersion.current += 1;
        setReminders((current) => current.filter(
          (item) => reminderIdentityKeyFromRecord(item) !== identityKey,
        ));
        setReminderMessage(t.removedReminder);
      })
      .catch((error) => {
        console.error("Failed to remove reminder", { status: error.status || 0 });
        setReminderMessage(reminderFailureMessage(error.status));
      })
      .finally(() => endReminderMutation(identityKey));
  };

  const toggleReminder = (competition, match) => {
    const identity = reminderIdentityFromMatch(competition, match);
    const identityKey = reminderIdentityKey(identity);
    if (!identityKey) return;
    if (reminderIdentityKeys.has(identityKey)) {
      removeReminder(identity);
    } else {
      addReminder(competition, match);
    }
  };

  const saveMatchPrediction = (matchId, prediction) => {
    if (!LEGACY_INLINE_MATCH_ACTIONS_ENABLED) return;

    const matchKey = String(matchId);

    if (!telegramId) {
      setFavoriteMessage(t.unavailable);
      setPredictionErrorMatchIds((currentIds) => new Set(currentIds).add(matchKey));
      return;
    }

    const previousPrediction = predictionsByMatch[matchKey] || "";
    const requestVersion = predictionMutationVersion.current + 1;
    predictionMutationVersion.current = requestVersion;
    predictionSaveRequests.current.set(matchKey, requestVersion);
    const isCurrentSave = () => predictionSaveRequests.current.get(matchKey) === requestVersion;

    setPredictionsByMatch((current) => ({ ...current, [matchKey]: prediction }));
    setSavingPredictionMatchId(matchKey);
    setPredictionSavedMatchId(null);
    setPredictionErrorMatchIds((currentIds) => {
      const nextIds = new Set(currentIds);
      nextIds.delete(matchKey);
      return nextIds;
    });

    savePrediction(telegramId, matchId, prediction)
      .then(async (response) => {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          if (!isCurrentSave()) return null;
          if (response.status === 409) {
            setPredictionLockedMatchIds((currentIds) => new Set(currentIds).add(matchKey));
          }
          throw new Error(data.detail || `Prediction request failed: ${response.status}`);
        }
        return data;
      })
      .then((data) => {
        if (!data || !isCurrentSave()) return;

        const predictions = Array.isArray(data.predictions) ? data.predictions : [];
        setPredictionsByMatch((current) => ({
          ...current,
          ...Object.fromEntries(
            predictions.map((item) => [String(item.match_id), item.prediction]),
          ),
        }));
        setPredictionSavedMatchId(matchKey);
        setPredictionErrorMatchIds((currentIds) => {
          const nextIds = new Set(currentIds);
          nextIds.delete(matchKey);
          return nextIds;
        });

        fetchPredictionStats(telegramId)
          .then((response) => {
            if (!response.ok) throw new Error(`Prediction stats request failed: ${response.status}`);
            return response.json();
          })
          .then((statsData) => {
            if (!isCurrentSave()) return;
            setPredictionStats({
              points: Number(statsData.points) || 0,
              correct: Number(statsData.correct) || 0,
              wrong: Number(statsData.wrong) || 0,
              pending: Number(statsData.pending) || 0,
              total: Number(statsData.total) || 0,
            });
          })
          .catch((error) => {
            console.warn("Prediction was saved, but stats refresh failed:", error);
          });
      })
      .catch((error) => {
        if (!isCurrentSave()) return;

        setPredictionsByMatch((current) => {
          const next = { ...current };
          if (previousPrediction) next[matchKey] = previousPrediction;
          else delete next[matchKey];
          return next;
        });
        setPredictionErrorMatchIds((currentIds) => new Set(currentIds).add(matchKey));
        console.error("Failed to save prediction:", error);
      })
      .finally(() => {
        if (isCurrentSave()) setSavingPredictionMatchId(null);
      });
  };

  const handleMatchDetailsClick = (match) => {
    if (!match?.id) return;

    setSelectedMatchId((currentId) => (currentId === match.id ? null : match.id));

    if ((matchEventsById[match.id] || []).length > 0) return;

    setEventUnavailableMatchIds((currentIds) => {
      const nextIds = new Set(currentIds);
      nextIds.delete(match.id);
      return nextIds;
    });
    setEventFailedMatchIds((currentIds) => {
      const nextIds = new Set(currentIds);
      nextIds.delete(match.id);
      return nextIds;
    });
    setLoadingEventsId(match.id);
    eventRequestController.current?.abort();
    const requestController = new AbortController();
    eventRequestController.current = requestController;

    fetchMatchEvents(selectedCompetition, match.id, { signal: requestController.signal })
      .then((response) => {
        if (!response.ok) {
          throw new Error(`Events request failed: ${response.status}`);
        }

        return response.json();
      })
      .then((data) => {
        const events = Array.isArray(data.events) ? data.events : [];
        setMatchEventsById((currentEvents) => ({
          ...currentEvents,
          [match.id]: events,
        }));

        if (events.length === 0 && (data.warning || data.error || data.warnings?.length)) {
          setEventUnavailableMatchIds((currentIds) => new Set(currentIds).add(match.id));
        }
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        console.error("Failed to load match events:", error);
        setEventFailedMatchIds((currentIds) => new Set(currentIds).add(match.id));
      })
      .finally(() => {
        if (eventRequestController.current === requestController) {
          eventRequestController.current = null;
          setLoadingEventsId(null);
        }
      });
  };

  const getMatchTeams = (match) => ({
    homeTeam: teamsByName.get(match.home_en) || teamsByName.get(match.home_fa) || teamFromMatch(match, "home"),
    awayTeam: teamsByName.get(match.away_en) || teamsByName.get(match.away_fa) || teamFromMatch(match, "away"),
  });

  const heroStats = selectedCompetition.fixedStats
    ? [
        { key: "teams", value: selectedCompetition.fixedStats.teams, label: t.teams },
        { key: "matches", value: selectedCompetition.fixedStats.matches, label: t.matches },
        { key: "cities", value: selectedCompetition.fixedStats.cities, label: t.cities },
      ]
    : [
        { key: "teams", value: teams.length, label: t.teams },
        { key: "matches", value: matches.length, label: t.matches },
      ];
  const formatStatValue = (value) => (lang === "fa" ? toPersianDigits(value) : String(value));

  const renderMatchCard = (match, options = {}) => {
    const { homeTeam, awayTeam } = getMatchTeams(match);
    const matchKey = String(match.id);

    return (
      <MatchCard
        key={match.id}
        match={match}
        t={t}
        lang={lang}
        isReminderActive={false}
        homeTeam={homeTeam}
        awayTeam={awayTeam}
        favoriteTeamIds={EMPTY_SET}
        favoriteTeamKeys={EMPTY_SET}
        onDetailsClick={handleMatchDetailsClick}
        isExpanded={selectedMatchId === match.id}
        events={matchEventsById[match.id] || []}
        isLoadingEvents={loadingEventsId === match.id}
        eventsUnavailable={eventUnavailableMatchIds.has(match.id)}
        eventsFailed={eventFailedMatchIds.has(match.id)}
        isScoreChanged={scoreChangedMatchIds.has(match.id)}
        prediction={predictionsByMatch[matchKey] || ""}
        onPredictionSelect={saveMatchPrediction}
        isPredictionSaving={savingPredictionMatchId === matchKey}
        predictionWasSaved={predictionSavedMatchId === matchKey}
        predictionSaveFailed={predictionErrorMatchIds.has(matchKey)}
        predictionForceLocked={predictionLockedMatchIds.has(matchKey)}
        {...options}
        showReminder={LEGACY_INLINE_MATCH_ACTIONS_ENABLED && (options.showReminder ?? true)}
        showFavorites={false}
        showPredictions={LEGACY_INLINE_MATCH_ACTIONS_ENABLED}
      />
    );
  };

  const [trail, updateTrail] = useState([]);
  const panel = trail.at(-1);
  function setPanel(next) {
    updateTrail(previous=>next ? [...previous.slice(-7), next] : []);
  }
  useEffect(()=>{
    const back=window.Telegram?.WebApp?.BackButton;
    if(!back || !panel) return;
    const pop=()=>updateTrail(previous=>previous.slice(0,-1));
    back.onClick(pop);
    back.show();
    return ()=>{back.offClick(pop);back.hide();};
  },[panel]);
  const [expired,setExpired] = useState(false);
  useEffect(()=>{
    const expire = ()=>setExpired(true);
    window.addEventListener("mp-session-expired",expire);
    return ()=>window.removeEventListener("mp-session-expired",expire);
  },[]);
  useEffect(()=>{
    if (!reminderMessage) return;
    const timeout=setTimeout(()=>setReminderMessage(""),4500);
    return ()=>clearTimeout(timeout);
  },[reminderMessage]);
  function navigate(tab, key="") {
    setPanel(null);
    setInitialCompetitionKey(key);
    setActiveTab(tab);
    window.scrollTo(0,0);
  }
  const actions={favoriteMessage,favoriteIdentityKeys, favoritePendingKeys, favoritesDisabled: !telegramId, onFavoriteToggle: toggleScopedFavorite,
    telegramId,reminderIdentityKeys,reminderPendingKeys,toggleReminder,
    openLeague:key=>navigate("competitions",key),
    openMatch:match=>setPanel({type:"match",match}),
    team:(key,id,name,logo,season)=>setPanel({type:"team",key,id,name,logo,season}),
    openTeam:(match,side)=>setPanel({type:"team",key:match.competition_key,id:match[side+"_team_id"],
      name:match[side+"_"+lang] || match[side+"_fa"] || match[side+"_en"],logo:match[side+"_logo"],season:match.season_key})
  };
  return (
    <ExploreContext.Provider value={actions}>
    <main className={`app ${lang}`} dir={t.dir}>
      <AppHeader
        langButton={t.langButton}
        onProfileOpen={() => navigate("profile")} lang={lang} onSearch={()=>setPanel({type:"search"})}
        onToggleLanguage={toggleLang}
        telegramUser={telegramUser}
      />

      {!['home', 'live', 'competitions', 'news', 'predictions', 'profile'].includes(activeTab) && (
        <section className="hero legacy-hero">
          <div className="hero-toolbar">
            <BrandLogo key={selectedCompetition.competitionKey} competition={selectedCompetition} lang={lang} />
            <div className="brand-copy">
              <strong>{t.title}</strong>
              <small>{selectedCompetitionKey === "worldcup2026" ? t.brandLabel : selectedCompetitionLabel}</small>
            </div>
          </div>

          <div className="competition-selector" aria-label={t.competitionSelector} role="group">
            {Object.values(COMPETITIONS).map((competition) => (
              <button
                className={selectedCompetitionKey === competition.competitionKey ? "active" : ""}
                key={competition.competitionKey}
                onClick={() => handleCompetitionChange(competition.competitionKey)}
                type="button"
              >
                {competition.labels[lang] || competition.labels.en}
              </button>
            ))}
          </div>

          <div>
            <p className="eyebrow">{heroEyebrow}</p>
            <h1>{t.title}</h1>
            <p className="subtitle">{heroSubtitle}</p>
          </div>

          <div className={`stats-row ${heroStats.length === 2 ? "two-stats" : ""}`}>
            {heroStats.map((stat) => (
              <div key={stat.key}>
                <strong>{formatStatValue(stat.value)}</strong>
                <span>{stat.label}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {favoriteMessage && !panel && (
        <div className={`status-message favorite-feedback ${favoriteFeedback.kind}`} role={favoriteFeedback.kind === "error" ? "alert" : "status"} key={favoriteFeedback.id}>
          <span dir="auto">{favoriteMessage}</span>
          <button type="button" onClick={dismissFavoriteFeedback} aria-label={t.dismissFeedback} title={t.dismissFeedback}><span aria-hidden="true">×</span></button>
        </div>
      )}
      {activeTab === "home" && <HomePage lang={lang} t={t} favoriteProps={actions} />}

      {activeTab === "live" && <LivePage lang={lang} t={t} favoriteProps={actions} />}

      {activeTab === "competitions" && (
        <CompetitionsPage key={initialCompetitionKey}
          initialCompetitionKey={initialCompetitionKey}
          favoriteIdentityKeys={favoriteIdentityKeys}
          favoritePendingKeys={favoritePendingKeys}
          lang={lang}
          onFavoriteToggle={toggleScopedFavorite}
          onReminderToggle={toggleReminder}
          reminderIdentityKeys={reminderIdentityKeys}
          reminderMessage={reminderMessage}
          reminderPendingKeys={reminderPendingKeys}
          t={t}
          telegramId={telegramId}
        />
      )}

      {activeTab === "news" && <NewsPage lang={lang} t={t} telegramId={telegramId} favoriteTeams={favoriteTeams} />}

      {activeTab === "predictions" && (
        <PredictionsPage lang={lang} t={t} telegramId={telegramId} />
      )}

      {activeTab === "upcoming" && (
        <section className="section">
          <div className="section-header">
            <h2>{t.nextMatches}</h2>
          </div>

          <div className="matches">
            {isLoadingMatches && <p>{t.loadingMatches}</p>}
            {!isLoadingMatches && matchesError && <p>{matchesError}</p>}
            {!isLoadingMatches && !matchesError && upcomingOnlyMatches.length === 0 && (
              <p>{t.noUpcomingMatches}</p>
            )}
            {upcomingMatchGroups.map((group) => (
              <section className="match-day-group" key={group.dateKey}>
                <h3 className="match-day-header">{group.label}</h3>
                <div className="match-day-list">
                  {group.matches.map((match) => renderMatchCard(match))}
                </div>
              </section>
            ))}
          </div>

          {reminderMessage && (
            <p className="status-message">{reminderMessage}</p>
          )}
        </section>
      )}

      {activeTab === "past" && (
        <section className="section">
          <div className="section-header">
            <h2>{t.pastMatches}</h2>
          </div>

          <div className="matches">
            {isLoadingMatches && <p>{t.loadingMatches}</p>}
            {!isLoadingMatches && matchesError && <p>{matchesError}</p>}
            {!isLoadingMatches && !matchesError && pastOnlyMatches.length === 0 && (
              <p>{t.noPastMatches}</p>
            )}
            {pastMatchGroups.map((group) => (
              <section className="match-day-group" key={group.dateKey}>
                <h3 className="match-day-header">{group.label}</h3>
                <div className="match-day-list">
                  {group.matches.map((match) => renderMatchCard(match, { showReminder: false }))}
                </div>
              </section>
            ))}
          </div>
        </section>
      )}

      {activeTab === "worldcup" && (
        <section className="section archive-section">
          <div className="section-header">
            <div>
              <p className="eyebrow">{t.worldcupArchiveSubtitle}</p>
              <h2>{t.worldcupArchiveTitle}</h2>
            </div>
          </div>

          <WorldCupArchive
            summary={worldcupSummary}
            isLoading={isLoadingWorldcupSummary}
            error={worldcupSummaryError}
            lang={lang}
            t={t}
          />
        </section>
      )}

      {activeTab === "profile" && (
        <ProfilePage personal={telegramId && !expired ? <Personal lang={lang}/> : null}
          canRemoveReminders
          favoriteMeta={favoriteMeta}
          favoritePendingKeys={favoritePendingKeys}
          favoriteStatus={favoriteStatus}
          favoriteTeams={favoriteTeams}
          isUserSaved={isUserSaved}
          lang={lang}
          onRemoveFavorite={removeScopedFavorite}
          onChooseFavorites={() => setActiveTab("competitions")}
          onRemoveReminder={removeReminder}
          predictionStats={predictionStats}
          reminderMessage={reminderMessage}
          reminderPendingKeys={reminderPendingKeys}
          reminders={reminders}
          t={t}
          telegramUser={telegramUser}
        />
      )}


      {expired && <div role="alert" className="mp-session">{lang==="fa"?"برای دسترسی به حساب، برنامه را از تلگرام دوباره باز کن.":"Reopen in Telegram to access your account."}</div>}
      {reminderMessage && ["home","live"].includes(activeTab) && <div role="status" className="mp-session">{reminderMessage}</div>}
      {panel && <Explore key={[panel.type,panel.key,panel.id,panel.match?.id].join(":")} panel={panel} actions={actions} lang={lang} t={t} close={()=>setPanel(null)} back={trail.length>1 ? ()=>updateTrail(trail.slice(0,-1)) : null}/>}
      <BottomNav activeTab={activeTab} onChange={tab=>navigate(tab)} t={t} lang={lang} />
    </main></ExploreContext.Provider>
  );
}

export default App;
