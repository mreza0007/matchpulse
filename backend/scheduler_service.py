import pulse_service as pulse
import asyncio
import hashlib
import json
import os
import re
import time
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from competition_data_service import get_matches_for_season
from reminder_service import (
    ReminderEligibilityError,
    parse_reminder_kickoff,
    validate_reminder_eligibility,
)
from services.worldcup_adapter import repair_text
from live_notification_policy import classify_key_moment, LABELS as KEY_MOMENT_LABELS

from db_service import (
    get_all_favorite_teams_from_db,
    get_all_users,
    get_relevant_users_for_match,
    has_sent_notification,
    has_live_notification_been_sent,
    mark_notification_sent,
    mark_live_notification_sent,
    mark_reminder_notified,
    update_reminder_snapshot,
    normalize_team_key,
)

DEFAULT_BALL = "\u26bd"
DEFAULT_STAR = "\u2b50"
LEGACY_REMINDER_COMPETITION_KEY = "worldcup2026"
LEGACY_REMINDER_SEASON_KEY = "2026"
TEHRAN_TZ = ZoneInfo("Asia/Tehran")


scheduler = BackgroundScheduler()
pending_final_confirmations = {}
LIVE_NOTIFICATION_LOCK = threading.RLock()
delivered_pending_persistence = set()

scheduler_state = {
    "bot_app": None,
    "reminders": None,
    "favorite_teams": None,
    "get_matches": None,
    "get_events": None,
    "get_daily_matches": None,
    "get_live_match": None,
    "get_scoped_events": None,
    "get_competitions": None,
    "event_loop": None,
    "seeded_existing_live_notifications": False,
    "pending_startup_event_seed": set(),
    "suppressed_notifications": set(),
}


def match_id(match):
    return match.get("id") or match.get("internal_match_id")


def team_display(match, side):
    return {
        "key": normalize_team_key(match.get(f"{side}_en") or match.get(f"{side}_fa") or match.get(f"{side}_team")),
        "name": match.get(f"{side}_fa") or match.get(f"{side}_en") or match.get(f"{side}_team") or "",
        "name_en": match.get(f"{side}_en") or match.get(f"{side}_team") or "",
        "flag": match.get(f"{side}_flag") or DEFAULT_BALL,
    }


def score_line(match):
    home_score = match.get("home_score")
    away_score = match.get("away_score")

    if home_score is None:
        home_score = match.get("score", {}).get("home") if isinstance(match.get("score"), dict) else "-"

    if away_score is None:
        away_score = match.get("score", {}).get("away") if isinstance(match.get("score"), dict) else "-"

    home = team_display(match, "home")
    away = team_display(match, "away")
    return f"{home['flag']} {home['name']} {home_score} - {away_score} {away['name']} {away['flag']}"


def fixture_line(match):
    home = team_display(match, "home")
    away = team_display(match, "away")
    return f"{home['flag']} {home['name']} - {away['flag']} {away['name']}"


def build_match_message(match, reason):
    return (
        f"\U0001f514 {reason}\n\n"
        f"{fixture_line(match)}\n\n"
        f"\U0001f552 {match.get('date_iran')} - {match.get('time_iran')}\n"
        f"\U0001f3df {match.get('stadium')}\n"
        f"\U0001f4cd {match.get('city')}\n\n"
        "\u0628\u0627\u0632\u06cc \u062a\u0627 \u062d\u062f\u0648\u062f \u06cc\u06a9 \u0633\u0627\u0639\u062a \u062f\u06cc\u06af\u0631 \u0634\u0631\u0648\u0639 \u0645\u06cc\u200c\u0634\u0648\u062f."
    )


def build_generic_match_message(match, reason):
    lines = [f"\U0001f514 {reason}", "", fixture_line(match), ""]
    date_value = match.get("date_iran") or match.get("date")
    time_value = match.get("time_iran") or match.get("time")
    if date_value or time_value:
        schedule = " - ".join(
            str(value) for value in (date_value, time_value) if value
        )
        lines.append(f"\U0001f552 {schedule}")
    if match.get("stadium"):
        lines.append(f"\U0001f3df {match['stadium']}")
    if match.get("city"):
        lines.append(f"\U0001f4cd {match['city']}")
    lines.extend([
        "",
        "بازی تا حدود یک ساعت دیگر شروع می‌شود.",
    ])
    return "\n".join(lines)


def parse_kickoff(match):
    timestamp = match.get("kickoff_ts") or match.get("kickoff_timestamp")

    if timestamp is not None:
        try:
            return datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            pass

    kickoff = match.get("kickoff_utc") or match.get("kickoff") or match.get("kickoff_iso")

    if not kickoff:
        return None

    try:
        parsed = datetime.fromisoformat(str(kickoff).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None

    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


async def send_telegram_message(bot_app, telegram_id, text):
    await bot_app.bot.send_message(chat_id=telegram_id, text=text)


def env_flag(name, default=False):
    value = os.getenv(name)

    if value is None:
        return default

    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def live_notifications_enabled():
    return env_flag("ENABLE_LIVE_NOTIFICATIONS", True)


def generic_live_notifications_enabled():
    return env_flag("ENABLE_GENERIC_LIVE_NOTIFICATIONS", False)


def live_notification_interval_seconds():
    try:
        return max(10, int(os.getenv("LIVE_NOTIFICATION_INTERVAL_SECONDS", "30")))
    except (TypeError, ValueError):
        return 30


def notification_dry_run():
    return env_flag("NOTIFICATION_DRY_RUN", False)


def live_notification_log(event, **fields):
    safe_fields = " ".join(
        f"{key}={value}"
        for key, value in sorted(fields.items())
        if value not in (None, "")
    )
    print(f"{event}{' ' + safe_fields if safe_fields else ''}")


def notification_match_reference(match):
    competition_key = clean_value(match.get("competition_key")).lower()
    season_key = clean_value(match.get("season_key")).lower()
    match_id_value = clean_value(match_id(match))
    if competition_key and season_key and match_id_value:
        return f"{competition_key}:{season_key}:{match_id_value}"
    return match_id_value


def send_once(bot_app, telegram_id, text, notification_key, match_id_value=None, log_label="notification"):
    if notification_already_handled(notification_key):
        print(f"Skipped duplicate notification: {notification_key}")
        return False

    if notification_dry_run():
        print(f"DRY RUN {log_label} to {telegram_id}: {notification_key}\n{text}")
        return False

    legacy_phase = "fulltime" if notification_key.startswith("final:") else (
        "kickoff" if notification_key.startswith(("global_match_start:", "favorite_match_start:")) else None)
    if legacy_phase and not pulse.enabled(telegram_id, legacy_phase):
        suppress_notification_key(notification_key, telegram_id, match_id_value)
        return False

    try:
        event_loop = scheduler_state.get("event_loop")

        if event_loop is None or event_loop.is_closed():
            raise RuntimeError("Telegram application event loop is not available.")

        future = asyncio.run_coroutine_threadsafe(
            send_telegram_message(bot_app, telegram_id, text),
            event_loop,
        )
        future.result(timeout=30)
        mark_notification_sent(notification_key, user_id=telegram_id, match_id=match_id_value)
        print(f"Sent {log_label} to {telegram_id}: {notification_key}")
        return True
    except Exception as error:
        print(f"Failed {log_label} for user_id={telegram_id}: {error}")
        return False


def notification_already_handled(notification_key):
    return notification_key in scheduler_state["suppressed_notifications"] or has_sent_notification(notification_key)


def should_notify(match, now=None):
    current_time = datetime.now(timezone.utc) if now is None else now
    kickoff = parse_kickoff(match)

    if kickoff is None:
        return False

    notify_from = kickoff - timedelta(minutes=65)
    notify_until = kickoff - timedelta(minutes=55)

    return notify_from <= current_time <= notify_until


def normalized_status(match):
    return str(match.get("status") or "").strip().lower().replace("-", "_").replace(" ", "_")


def raw_provider_status(match):
    raw_status = match.get("raw_provider_status")

    if isinstance(raw_status, dict):
        return raw_status

    return {}


def provider_status_values(match):
    raw_status = raw_provider_status(match)
    raw_values = {
        normalized_status(match),
        str(repair_text(match.get("status_title")) or "").strip().lower(),
        str(repair_text(match.get("statusTitle")) or "").strip().lower(),
        str(repair_text(match.get("time_elapsed")) or "").strip().lower(),
        str(repair_text(match.get("match_status")) or "").strip().lower(),
        str(repair_text(match.get("live_badge")) or "").strip().lower(),
        str(repair_text(match.get("raw_live_badge")) or "").strip().lower(),
        str(repair_text(raw_status.get("status")) or "").strip().lower(),
        str(repair_text(raw_status.get("statusTitle")) or "").strip().lower(),
        str(repair_text(raw_status.get("status_title")) or "").strip().lower(),
    }
    values = {value for value in raw_values if value}
    values.update(value.replace("-", "_").replace(" ", "_") for value in tuple(values))
    return values


def provider_status_known(match):
    return bool(provider_status_values(match))


def provider_status_is_live(match):
    live_values = {
        "live",
        "in_progress",
        "ongoing",
        "1h",
        "2h",
        "ht",
        "half_time",
        "halftime",
        "break",
        "et",
        "extra_time_break",
        "penalties",
        "penalty_shootout",
        "shootout",
        "intermission",
        "pause",
        "extra_time_halftime",
        "first_half",
        "second_half",
    }
    values = provider_status_values(match)

    if bool(values.intersection(live_values)) or match.get("is_live") is True:
        return True

    title_text = " ".join(values)
    active_markers = (
        "half time",
        "half-time",
        "halftime",
        "extra time break",
        "penalty shootout",
        "interval",
        "\u067e\u0627\u06cc\u0627\u0646 \u0646\u06cc\u0645\u0647",
        "پایان نیمه اول",
        "بین دو نیمه",
        "استراحت بین دو نیمه",
        "استراحت وقت اضافه",
        "ضربات پنالتی",
    )
    return any(marker in title_text for marker in active_markers)


def match_has_started(match):
    if match.get("is_finished") is True or match.get("status") == "finished":
        return False

    status = normalized_status(match)

    if status in {"finished", "upcoming", "scheduled", "notstarted", "not_started"}:
        return False

    if provider_status_is_live(match):
        return True

    if provider_status_known(match):
        return False

    kickoff = parse_kickoff(match)

    if kickoff is None:
        return False

    now = datetime.now(timezone.utc)
    return kickoff <= now <= kickoff + timedelta(minutes=10)


def match_is_finished(match):
    return is_definitely_finished(match)


def is_active_or_transitional(match):
    if match.get("is_live") is True:
        return True

    status_values = provider_status_values(match)
    active_statuses = {
        "live",
        "in_progress",
        "ongoing",
        "1h",
        "2h",
        "ht",
        "halftime",
        "half_time",
        "break",
        "et",
        "extra_time",
        "penalties",
        "penalty",
        "penalty_shootout",
        "shootout",
        "intermission",
        "pause",
        "extra_time_halftime",
        "pending_result",
        "scheduled",
        "upcoming",
        "notstarted",
        "not_started",
    }

    if status_values.intersection(active_statuses):
        return True

    title_text = " ".join(
        str(repair_text(value) or "").strip().lower()
        for value in (
            match.get("status_title"),
            match.get("live_badge"),
            match.get("raw_live_badge"),
            raw_provider_status(match).get("statusTitle"),
            raw_provider_status(match).get("status_title"),
        )
        if value is not None
    )
    transitional_markers = (
        "half time",
        "halftime",
        "break",
        "extra time",
        "penalty shootout",
        "penalties",
        "interval",
        "\u067e\u0627\u06cc\u0627\u0646 \u0646\u06cc\u0645\u0647",
        "پایان نیمه اول",
        "بین دو نیمه",
        "استراحت بین دو نیمه",
        "استراحت وقت اضافه",
        "ضربات پنالتی",
        "نیمه",
        "استراحت",
        "وقت اضافه",
        "ضربات پنالتی",
    )
    return any(marker in title_text for marker in transitional_markers)


def is_definitely_finished(match):
    if is_active_or_transitional(match):
        return False

    if match.get("is_finished") is True or normalized_status(match) == "finished":
        return True

    if str(match.get("raw_live_badge") or "").strip().upper() == "FT":
        return True

    title_text = " ".join(
        str(repair_text(value) or "").strip()
        for value in (
            match.get("status_title"),
            raw_provider_status(match).get("statusTitle"),
            raw_provider_status(match).get("status_title"),
        )
        if value is not None
    )
    lowered_title = title_text.lower()
    return (
        "نتیجه نهایی" in title_text
        or "finished" in lowered_title
        or "full time" in lowered_title
        or re.search(r"\bft\b", lowered_title) is not None
    )


def has_final_score(match):
    score = match.get("score") if isinstance(match.get("score"), dict) else {}
    home_score = match.get("home_score")
    away_score = match.get("away_score")

    if home_score is None:
        home_score = score.get("home")

    if away_score is None:
        away_score = score.get("away")

    return home_score is not None and away_score is not None


def user_favorite_for_match(user_favorites, match):
    home = team_display(match, "home")
    away = team_display(match, "away")
    match_keys = {home["key"], away["key"]}

    for favorite in user_favorites:
        favorite_keys = {
            normalize_team_key(favorite.get("team_key")),
            normalize_team_key(favorite.get("team_name")),
            normalize_team_key(favorite.get("name_en")),
            normalize_team_key(favorite.get("name_fa")),
        }

        if favorite_keys.intersection(match_keys):
            return favorite

    return None


def team_is_in_match(team, match):
    return user_favorite_for_match([team], match) is not None


def favorite_team_context(favorite, match):
    home = team_display(match, "home")
    away = team_display(match, "away")
    favorite_keys = {
        normalize_team_key(favorite.get("team_key")),
        normalize_team_key(favorite.get("team_name")),
        normalize_team_key(favorite.get("name_en")),
        normalize_team_key(favorite.get("name_fa")),
    }

    if home["key"] in favorite_keys:
        return home, away

    return away, home


def has_user_match_specific_notification(notification_type, match, telegram_id):
    match_id_value = match_id(match)
    home = team_display(match, "home")
    away = team_display(match, "away")

    return any(
        notification_already_handled(f"{notification_type}:{match_id_value}:{team['key']}:{telegram_id}")
        for team in (home, away)
    )


def suppress_notification_key(notification_key, telegram_id=None, match_id_value=None):
    scheduler_state["suppressed_notifications"].add(notification_key)

    if not notification_dry_run():
        mark_notification_sent(notification_key, user_id=telegram_id, match_id=match_id_value)


def user_start_key(match, telegram_id, favorite=None):
    match_id_value = match_id(match)

    if favorite:
        favorite_team, _opponent = favorite_team_context(favorite, match)
        return f"favorite_match_start:{match_id_value}:{favorite_team['key']}:{telegram_id}"

    return f"global_match_start:{match_id_value}:{telegram_id}"


def user_finished_key(match, telegram_id, favorite=None):
    match_id_value = match_id(match)

    if favorite:
        favorite_team, _opponent = favorite_team_context(favorite, match)
        return f"favorite_match_finished:{match_id_value}:{favorite_team['key']}:{telegram_id}"

    return f"global_match_finished:{match_id_value}:{telegram_id}"


def event_id(event, index):
    return event.get("id") or f"{event.get('display_minute') or event.get('raw_minute') or event.get('minute')}-{event.get('type')}-{index}"


def scoring_side(event, match):
    side = str(event.get("team_side") or event.get("team") or "").strip().lower()

    if side in {"home", "host", "home_team"}:
        return "home"

    if side in {"away", "guest", "away_team"}:
        return "away"

    team_name_key = normalize_team_key(event.get("team_name") or event.get("teamName"))
    home = team_display(match, "home")
    away = team_display(match, "away")

    if team_name_key and team_name_key in {home["key"], normalize_team_key(home["name"])}:
        return "home"

    if team_name_key and team_name_key in {away["key"], normalize_team_key(away["name"])}:
        return "away"

    return ""


def scorer_name(event):
    return event.get("scorer") or event.get("player_name") or event.get("player") or "\u0646\u0627\u0645\u0634\u062e\u0635"


def load_matches(strict=False):
    get_matches = scheduler_state["get_matches"]

    if get_matches is None:
        if strict:
            raise RuntimeError("Matches provider unavailable")
        return []

    try:
        matches = get_matches(status="all")
        if strict and not isinstance(matches, list):
            raise RuntimeError("Invalid matches payload")
        return matches
    except Exception as error:
        if strict:
            raise RuntimeError("Matches provider unavailable") from error
        print(f"Failed to load matches for scheduler: {error}")
        return []


def load_events(match_id_value, strict=False):
    get_events = scheduler_state["get_events"]

    if get_events is None:
        return []

    try:
        payload = get_events(match_id_value)
    except Exception as error:
        if strict:
            raise RuntimeError("Events provider unavailable") from error
        print(f"Failed to load events for match_id={match_id_value}: {error}")
        return []

    if isinstance(payload, dict):
        provider = payload.get("provider")
        external_match_id = payload.get("external_match_id")
        events = payload.get("events") or []
        if strict and (not isinstance(events, list) or (not events and (payload.get("warning") or payload.get("error") or payload.get("warnings")))):
            raise RuntimeError("Events provider unavailable")

        for event in events:
            if isinstance(event, dict):
                event.setdefault("provider", provider)
                event.setdefault("external_match_id", external_match_id)

        return events

    if strict and not isinstance(payload, list):
        raise RuntimeError("Events provider unavailable")
    return payload if isinstance(payload, list) else []


def to_persian_digits(value):
    return str(value).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def clean_value(value):
    if value is None:
        return ""

    text = str(value).strip()
    return "" if text.lower() in {"none", "null", "undefined", ""} else text


def active_live_competitions():
    get_competitions = scheduler_state.get("get_competitions")
    if get_competitions is None:
        return {}
    competitions = get_competitions()
    if not isinstance(competitions, list):
        raise RuntimeError("Invalid competition directory")
    return {
        clean_value(competition.get("competition_key")).lower(): competition
        for competition in competitions
        if isinstance(competition, dict)
        and competition.get("status") == "active"
        and competition.get("is_active") is True
        and competition.get("supports_live") is True
        and clean_value(competition.get("competition_key")).lower()
        != LEGACY_REMINDER_COMPETITION_KEY
    }


def live_discovery_dates(now=None):
    current_time = datetime.now(timezone.utc) if now is None else now
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    today = current_time.astimezone(TEHRAN_TZ).date()
    return ((today - timedelta(days=1)).isoformat(), today.isoformat())


def discover_generic_notification_matches(now=None):
    get_daily_matches = scheduler_state.get("get_daily_matches")
    competitions = active_live_competitions()
    if get_daily_matches is None or not competitions:
        raise RuntimeError("Missing daily discovery configuration")

    discovered = {}
    successful_dates = 0
    dates = live_discovery_dates(now=now)
    recovering = scheduler_state.setdefault("recovering_dates", set())
    recovering.intersection_update(dates)
    for requested_date in dates:
        first_for_date = requested_date in recovering
        daily = {}
        try:
            payload = get_daily_matches(requested_date)
            if not isinstance(payload, dict) or not isinstance(payload.get("groups"), list):
                raise RuntimeError("Invalid daily aggregate")
            if payload.get("errors") or payload.get("source_errors"):
                raise RuntimeError("Incomplete daily aggregate")
            successful_dates += 1
        except Exception:
            recovering.add(requested_date)
            live_notification_log(
                "live_notification_discovery_failed",
                date=requested_date,
            )
            continue

        for group in payload["groups"]:
            if not isinstance(group, dict):
                continue
            competition_data = group.get("competition")
            if not isinstance(competition_data, dict):
                continue
            competition_key = clean_value(
                competition_data.get("key")
                or competition_data.get("competition_key")
            ).lower()
            competition = competitions.get(competition_key)
            if competition is None:
                continue
            season_key = clean_value(
                competition_data.get("season_key")
                or competition.get("season_key")
            ).lower()
            if not season_key:
                continue
            for item in group.get("matches") or []:
                if not isinstance(item, dict) or not clean_value(match_id(item)):
                    continue
                normalized = dict(item)
                normalized["competition_key"] = competition_key
                normalized["season_key"] = season_key
                normalized["supports_events"] = competition.get("supports_events") is True
                if normalized_status(normalized) in {
                    "postponed", "cancelled", "canceled", "abandoned"
                }:
                    continue
                daily[notification_match_reference(normalized)] = normalized
        if first_for_date and scheduler_state["seeded_existing_live_notifications"]:
            favorites = scheduler_state.get("favorite_teams")
            if not isinstance(favorites, dict):
                favorites = get_all_favorite_teams_from_db()
            seed_generic_live_notification_state(list(daily.values()), favorites)
            live_notification_log("live_notification_recovery_seeded", date=requested_date)
        else:
            discovered.update(daily)
        recovering.discard(requested_date)

    provider_health(successful_dates == len(dates))
    if successful_dates == 0:
        raise RuntimeError("Daily match discovery unavailable")
    return list(discovered.values())


def favorite_matches_scoped_match(favorite, match):
    competition_key = clean_value(match.get("competition_key")).lower()
    favorite_competition = clean_value(favorite.get("competition_key")).lower()
    if not competition_key or favorite_competition != competition_key:
        return False

    favorite_id = normalize_team_key(favorite.get("team_id") or favorite.get("id"))
    match_ids = {
        normalize_team_key(match.get("home_team_id")),
        normalize_team_key(match.get("away_team_id")),
    }
    match_ids.discard("")
    if favorite_id and match_ids:
        return favorite_id in match_ids
    return user_favorite_for_match([favorite], match) is not None


def favorite_user_ids_for_match(favorites_by_user, match):
    return sorted(
        telegram_id
        for telegram_id, favorites in favorites_by_user.items()
        if any(
            favorite_matches_scoped_match(favorite, match)
            for favorite in favorites
        )
    )


def refreshed_live_match(match):
    get_live_match = scheduler_state.get("get_live_match")
    if get_live_match is None:
        return None
    payload = get_live_match(
        match.get("competition_key"),
        match.get("season_key"),
        match_id(match),
    )
    refreshed = payload.get("match") if isinstance(payload, dict) else None
    if not isinstance(refreshed, dict):
        return None
    merged = dict(match)
    merged.update(refreshed)
    merged["competition_key"] = match.get("competition_key")
    merged["season_key"] = match.get("season_key")
    merged["supports_events"] = match.get("supports_events") is True
    return merged


def scoped_match_events(match):
    get_scoped_events = scheduler_state.get("get_scoped_events")
    if get_scoped_events is None or match.get("supports_events") is not True:
        return []
    payload = get_scoped_events(
        match.get("competition_key"),
        match.get("season_key"),
        match_id(match),
    )
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list) or (not events and (payload.get("warning") or payload.get("error") or payload.get("warnings"))):
        raise RuntimeError("Events provider unavailable")
    return events if isinstance(events, list) else []


def match_is_halftime(match):
    phase = clean_value(match.get("live_phase")).lower().replace("-", "_").replace(" ", "_")
    if phase in {"halftime", "half_time", "break", "intermission"}:
        return True
    values = provider_status_values(match)
    return bool(values.intersection({"ht", "halftime", "half_time", "break", "intermission"}))


def live_event_type(event):
    from event_semantics import confirmed_disallowed_goal
    if confirmed_disallowed_goal(event):
        return "disallowed_goal"
    return clean_value(event.get("normalized_type") or event.get("event_type") or event.get("type")).lower().replace("-", "_")


def is_scoring_event(event):
    return classify_key_moment(event) == "goal"


def is_live_match(match):
    return provider_status_is_live(match) or normalized_status(match) in {
        "live",
        "in_progress",
        "ongoing",
        "1h",
        "2h",
        "ht",
        "half_time",
        "halftime",
        "break",
        "et",
        "extra_time_break",
        "penalties",
        "penalty_shootout",
        "shootout",
        "intermission",
        "pause",
        "extra_time_halftime",
    }


def match_is_recently_finished(match):
    if not match_is_finished(match):
        return False

    kickoff = parse_kickoff(match)

    if kickoff is None:
        return False

    try:
        lookback_hours = max(1, int(os.getenv("LIVE_FINISHED_LOOKBACK_HOURS", "6")))
    except (TypeError, ValueError):
        lookback_hours = 6

    now = datetime.now(timezone.utc)
    return kickoff <= now <= kickoff + timedelta(hours=lookback_hours)


def compact_score(match):
    score = match.get("score") if isinstance(match.get("score"), dict) else {}
    home_score = match.get("home_score")
    away_score = match.get("away_score")

    if home_score is None:
        home_score = score.get("home")

    if away_score is None:
        away_score = score.get("away")

    if home_score is None or away_score is None:
        return ""

    return f"{to_persian_digits(home_score)} - {to_persian_digits(away_score)}"


def live_score_line(match):
    home = team_display(match, "home")
    away = team_display(match, "away")
    score = compact_score(match)

    if score:
        return f"{home['name']} {score} {away['name']}"

    return f"{home['name']} - {away['name']}"


def event_minute(event):
    minute = clean_value(event.get("display_minute") or event.get("raw_minute") or event.get("minute") or event.get("time"))
    return to_persian_digits(minute) if minute else ""


def event_player(event):
    return clean_value(
        event.get("player")
        or event.get("player_name")
        or event.get("playerName")
        or event.get("scorer")
        or event.get("goal_scorer")
        or event.get("card_player")
    )


def event_score_token(match):
    score = match.get("score") if isinstance(match.get("score"), dict) else {}
    home_score = clean_value(match.get("home_score") if match.get("home_score") is not None else score.get("home"))
    away_score = clean_value(match.get("away_score") if match.get("away_score") is not None else score.get("away"))
    return f"{home_score}_{away_score}" if home_score or away_score else "unknown"


def live_event_key(match, event, notification_type):
    raw_id = clean_value(event.get("id") or event.get("event_id") or event.get("eventId"))

    if raw_id:
        return f"event:{raw_id}"

    side = scoring_side(event, match) or clean_value(event.get("team_side") or event.get("team") or event.get("side"))
    team = team_display(match, side) if side in {"home", "away"} else {"key": normalize_team_key(side)}
    fingerprint = {
        "type": live_event_type(event) or notification_type or "unknown",
        "minute": clean_value(
            event.get("display_minute")
            or event.get("raw_minute")
            or event.get("minute")
            or event.get("time")
        ),
        "team": team["key"],
        "team_id": clean_value(event.get("team_id")),
        "player": normalize_team_key(event_player(event)),
        "player_in": normalize_team_key(
            event.get("player_in_name") or event.get("player_in")
        ),
        "player_out": normalize_team_key(
            event.get("player_out_name") or event.get("player_out")
        ),
        "home_score": event.get("home_score"),
        "away_score": event.get("away_score"),
        "description": clean_value(event.get("description")),
    }
    digest = hashlib.sha256(
        json.dumps(
            fingerprint,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    return f"fingerprint:{digest}"


def build_match_started_message(match):
    return "\n".join(
        line
        for line in (
            "\U0001f534 \u0628\u0627\u0632\u06cc \u0634\u0631\u0648\u0639 \u0634\u062f",
            live_score_line(match),
        )
        if clean_value(line)
    )


def build_goal_message(match, event):
    side = scoring_side(event, match)
    scoring_team = team_display(match, side) if side in {"home", "away"} else {"name": clean_value(event.get("team_name"))}
    minute = event_minute(event)
    player = event_player(event)
    event_type = live_event_type(event)
    title = "\u26bd \u06af\u0644!"

    if event_type == "penalty_goal":
        title = "\u26bd \u06af\u0644 \u067e\u0646\u0627\u0644\u062a\u06cc!"
    elif event_type == "own_goal":
        title = "\u26bd \u06af\u0644 \u0628\u0647 \u062e\u0648\u062f\u06cc!"

    lines = [title]

    if scoring_team.get("name") and minute:
        lines.append(f"{scoring_team['name']} \u06af\u0644 \u0632\u062f - \u062f\u0642\u06cc\u0642\u0647 {minute}")
    elif scoring_team.get("name"):
        lines.append(f"{scoring_team['name']} \u06af\u0644 \u0632\u062f")
    elif minute:
        lines.append(f"\u062f\u0642\u06cc\u0642\u0647 {minute}")

    if player:
        lines.append(f"\u06af\u0644\u0632\u0646: {player}")

    score = live_score_line(match)
    if score:
        lines.append(f"\u0646\u062a\u06cc\u062c\u0647: {score}")

    return "\n".join(lines)


def build_red_card_message(match, event):
    side = scoring_side(event, match)
    team = team_display(match, side) if side in {"home", "away"} else {"name": clean_value(event.get("team_name"))}
    minute = event_minute(event)
    player = event_player(event)
    title = "\U0001f7e5 \u06a9\u0627\u0631\u062a \u0642\u0631\u0645\u0632"
    if live_event_type(event) == "second_yellow_red":
        title = "\U0001f7e5 \u0627\u062e\u0631\u0627\u062c \u0628\u0627 \u06a9\u0627\u0631\u062a \u0632\u0631\u062f \u062f\u0648\u0645"
    lines = [title]

    if team.get("name") and minute:
        lines.append(f"\u0628\u0631\u0627\u06cc {team['name']} - \u062f\u0642\u06cc\u0642\u0647 {minute}")
    elif team.get("name"):
        lines.append(f"\u0628\u0631\u0627\u06cc {team['name']}")
    elif minute:
        lines.append(f"\u062f\u0642\u06cc\u0642\u0647 {minute}")

    if player:
        lines.append(f"\u0628\u0627\u0632\u06cc\u06a9\u0646: {player}")

    return "\n".join(lines)


def build_yellow_card_message(match, event):
    side = scoring_side(event, match)
    team = team_display(match, side) if side in {"home", "away"} else {"name": clean_value(event.get("team_name"))}
    minute = event_minute(event)
    player = event_player(event)
    lines = ["\U0001f7e8 \u06a9\u0627\u0631\u062a \u0632\u0631\u062f"]
    if team.get("name"):
        lines.append(f"\u0628\u0631\u0627\u06cc {team['name']}")
    if player:
        lines.append(f"\u0628\u0627\u0632\u06cc\u06a9\u0646: {player}")
    if minute:
        lines.append(f"\u062f\u0642\u06cc\u0642\u0647 {minute}")
    return "\n".join(lines)


def build_substitution_message(match, event):
    side = scoring_side(event, match)
    team = team_display(match, side) if side in {"home", "away"} else {"name": clean_value(event.get("team_name"))}
    minute = event_minute(event)
    player_in = clean_value(event.get("player_in_name") or event.get("player_in"))
    player_out = clean_value(event.get("player_out_name") or event.get("player_out"))
    lines = ["\U0001f504 \u062a\u0639\u0648\u06cc\u0636"]
    if team.get("name"):
        lines.append(team["name"])
    if player_out:
        lines.append(f"\u062e\u0631\u0648\u062c: {player_out}")
    if player_in:
        lines.append(f"\u0648\u0631\u0648\u062f: {player_in}")
    if minute:
        lines.append(f"\u062f\u0642\u06cc\u0642\u0647 {minute}")
    return "\n".join(lines)


def build_halftime_message(match):
    return "\n".join(("\u23f8 \u067e\u0627\u06cc\u0627\u0646 \u0646\u06cc\u0645\u0647 \u0627\u0648\u0644", live_score_line(match)))


def build_match_ended_message(match):
    return get_final_notification_text(match, "fa")


def localized_team_name(match, side, lang):
    if lang == "en":
        return clean_value(match.get(f"{side}_en") or match.get(f"{side}_team") or match.get(f"{side}_fa"))

    return clean_value(match.get(f"{side}_fa") or match.get(f"{side}_en") or match.get(f"{side}_team"))


def final_score_line(match, lang):
    score = match.get("score") if isinstance(match.get("score"), dict) else {}
    home_score = match.get("home_score")
    away_score = match.get("away_score")

    if home_score is None:
        home_score = score.get("home")

    if away_score is None:
        away_score = score.get("away")

    if lang == "fa":
        home_score = to_persian_digits(home_score)
        away_score = to_persian_digits(away_score)

    return (
        f"{localized_team_name(match, 'home', lang)} "
        f"{home_score} - {away_score} "
        f"{localized_team_name(match, 'away', lang)}"
    ).strip()


def final_penalty_summary(match, lang):
    provided = match.get("penalty_summary_en" if lang == "en" else "penalty_summary_fa")
    if clean_value(provided):
        return clean_value(provided)

    if match.get("win_method") != "penalty_shootout":
        return ""

    winner_side = clean_value(match.get("penalty_winner_side")).lower()
    winner_name = clean_value(
        match.get("penalty_winner_en" if lang == "en" else "penalty_winner_fa")
    )

    if not winner_name and winner_side in {"home", "away"}:
        winner_name = localized_team_name(match, winner_side, lang)

    if not winner_name:
        return ""

    if lang == "en":
        return f"{winner_name} won on penalties"

    winner_score = match.get("home_penalty_score" if winner_side == "home" else "away_penalty_score")
    loser_score = match.get("away_penalty_score" if winner_side == "home" else "home_penalty_score")
    score_text = ""

    if winner_score is not None and loser_score is not None:
        score_text = f" {to_persian_digits(winner_score)} - {to_persian_digits(loser_score)}"

    return f"{winner_name} در ضربات پنالتی{score_text} پیروز شد"


def get_final_notification_text(match, lang="fa"):
    title = "Full Time" if lang == "en" else "پایان بازی"
    lines = [title, final_score_line(match, lang)]
    penalty_summary = final_penalty_summary(match, lang)

    if penalty_summary:
        lines.append(penalty_summary)

    return "\n".join(line for line in lines if clean_value(line))


def send_live_notification_once(bot_app, telegram_id, match, notification_type, event_key, text):
    with LIVE_NOTIFICATION_LOCK:
        return _send_live_notification_once(bot_app, telegram_id, match, notification_type, event_key, text)


def _send_live_notification_once(bot_app, telegram_id, match, notification_type, event_key, text):
    match_id_value = notification_match_reference(match)

    if not match_id_value:
        return False

    identity = (telegram_id, match_id_value, notification_type, event_key)
    if identity in delivered_pending_persistence:
        try:
            mark_live_notification_sent(*identity)
            delivered_pending_persistence.discard(identity)
        except Exception:
            live_notification_log("live_notification_delivered_persistence_retry_risk", notification_type=notification_type)
        return False

    if has_live_notification_been_sent(telegram_id, match_id_value, notification_type, event_key):
        live_notification_log(
            "live_notification_suppressed_existing",
            competition_key=match.get("competition_key"),
            match_id=match_id(match),
            notification_type=notification_type,
        )
        return False

    if notification_dry_run():
        live_notification_log(
            "live_notification_dry_run",
            competition_key=match.get("competition_key"),
            match_id=match_id(match),
            notification_type=notification_type,
        )
        return False

    try:
        if not pulse.enabled(telegram_id, notification_type):
            suppress_live_notification_for_users([telegram_id], match, notification_type, event_key)
            return False
    except Exception:
        live_notification_log("preferences_unavailable")
        return False

    try:
        event_loop = scheduler_state.get("event_loop")

        if event_loop is None or event_loop.is_closed():
            raise RuntimeError("Telegram application event loop is not available.")

        future = asyncio.run_coroutine_threadsafe(
            send_telegram_message(bot_app, telegram_id, text),
            event_loop,
        )
        future.result(timeout=30)
        delivered_pending_persistence.add(identity)
        mark_live_notification_sent(telegram_id, match_id_value, notification_type, event_key)
        delivered_pending_persistence.discard(identity)
        live_notification_log(
            "live_notification_sent",
            competition_key=match.get("competition_key"),
            match_id=match_id(match),
            notification_type=notification_type,
        )
        return True
    except Exception:
        if identity in delivered_pending_persistence:
            live_notification_log("live_notification_delivered_persistence_retry_risk", notification_type=notification_type)
        live_notification_log(
            "live_notification_failed",
            competition_key=match.get("competition_key"),
            match_id=match_id(match),
            notification_type=notification_type,
        )
        return False


def notify_relevant_users(bot_app, match, notification_type, event_key, text):
    for telegram_id in get_relevant_users_for_match(match):
        send_live_notification_once(bot_app, telegram_id, match, notification_type, event_key, text)


def notify_favorite_users_final(bot_app, match):
    favorites_by_user = get_all_favorite_teams_from_db()
    users_by_id = {user["telegram_id"]: user for user in get_all_users()}
    match_id_value = match_id(match)

    for telegram_id, favorites in favorites_by_user.items():
        if not user_favorite_for_match(favorites, match):
            continue

        language_code = str(users_by_id.get(telegram_id, {}).get("language_code") or "fa").lower()
        lang = "en" if language_code.startswith("en") else "fa"
        notification_key = f"final:{match_id_value}:{telegram_id}"
        send_once(
            bot_app,
            telegram_id,
            get_final_notification_text(match, lang),
            notification_key,
            match_id_value,
            "confirmed match finish notification",
        )


def final_confirmation_score(match):
    score = match.get("score") if isinstance(match.get("score"), dict) else {}
    return (
        match.get("home_score") if match.get("home_score") is not None else score.get("home"),
        match.get("away_score") if match.get("away_score") is not None else score.get("away"),
        match.get("home_penalty_score"),
        match.get("away_penalty_score"),
    )


def reset_final_confirmation(match_id_value, reason):
    if pending_final_confirmations.pop(match_id_value, None) is not None:
        print(f"[FINAL_NOTIFY_RESET] match_id={match_id_value} reason={reason}")


def process_final_confirmations(matches, bot_app):
    present_match_ids = set()

    for match in matches:
        match_id_value = match_id(match)

        if match_id_value is None:
            continue

        present_match_ids.add(match_id_value)

        if not is_definitely_finished(match):
            reset_final_confirmation(match_id_value, "active_or_not_final")
            continue

        if not has_final_score(match):
            reset_final_confirmation(match_id_value, "missing_final_score")
            continue

        if not match_is_recently_finished(match):
            reset_final_confirmation(match_id_value, "outside_recent_window")
            continue

        current_score = final_confirmation_score(match)
        confirmation = pending_final_confirmations.get(match_id_value)

        if confirmation is None:
            pending_final_confirmations[match_id_value] = {
                "first_seen_at": datetime.now(timezone.utc),
                "last_score": current_score,
                "count": 1,
                "confirmed": False,
            }
            print(f"[FINAL_NOTIFY_CONFIRM] match_id={match_id_value} count=1")
            continue

        if confirmation["last_score"] != current_score:
            print(f"[FINAL_NOTIFY_RESET] match_id={match_id_value} reason=score_changed")
            confirmation.update({
                "first_seen_at": datetime.now(timezone.utc),
                "last_score": current_score,
                "count": 1,
                "confirmed": False,
            })
            print(f"[FINAL_NOTIFY_CONFIRM] match_id={match_id_value} count=1")
            continue

        if confirmation["confirmed"]:
            continue

        confirmation["count"] += 1

        if confirmation["count"] >= 2:
            confirmation["confirmed"] = True
            print(f"[FINAL_NOTIFY_CONFIRMED] match_id={match_id_value} count={confirmation['count']}")
            notify_favorite_users_final(bot_app, match)

    for pending_match_id in set(pending_final_confirmations).difference(present_match_ids):
        reset_final_confirmation(pending_match_id, "missing_from_wrapper_response")


def check_live_match_notifications():
    try:
        check_live_match_notifications_once()
    except Exception:
        live_notification_log("live_notification_cycle_failed")


def event_notification(event, match, lang="fa"):
    kind = classify_key_moment(event)
    if kind is None:
        return None
    if kind == "halftime":
        return "halftime", "phase:halftime", build_halftime_message(match)
    if kind == "goal" and lang != "en":
        text = build_goal_message(match, event)
    elif kind == "red_card" and lang != "en":
        text = build_red_card_message(match, event)
    else:
        if kind == "goal":
            title = {"own_goal": "Own goal", "penalty_goal": "Penalty goal"}.get(live_event_type(event), "Goal")
        elif kind == "red_card":
            title = "Second-yellow dismissal" if live_event_type(event) == "second_yellow_red" else "Red card"
        else:
            title = KEY_MOMENT_LABELS[kind][1 if lang == "en" else 0]
        minute = clean_value(event.get("display_minute") or event.get("raw_minute") or event.get("minute"))
        detail = " · ".join(value for value in (event_player(event), minute if lang == "en" else to_persian_digits(minute)) if value)
        teams = f"{localized_team_name(match, 'home', lang)} - {localized_team_name(match, 'away', lang)}"
        if kind in {"goal", "goal_disallowed", "goal_confirmed"} and has_final_score(match):
            teams = final_score_line(match, lang)
        text = "\n".join(line for line in (title, teams, detail) if line)
    return kind, live_event_key(match, event, kind), text


def stable_moment_key(match, event, kind):
    """Additional correction-resistant alias; existing event keys remain intact."""
    if clean_value(event.get("id") or event.get("event_id") or event.get("eventId")):
        return live_event_key(match, event, kind)
    identity = [kind, clean_value(event.get("display_minute") or event.get("raw_minute") or event.get("minute")),
                scoring_side(event, match), clean_value(event.get("team_id")), normalize_team_key(event_player(event))]
    return "moment:" + hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:24]


def legacy_favorite_goal_keys(telegram_id, match, event, favorites, legacy_index=0):
    # Old unscoped World Cup keys cannot establish generic competition ownership.
    if match.get("competition_key") not in (None, "", LEGACY_REMINDER_COMPETITION_KEY):
        return []
    favorite = next((item for item in favorites if favorite_matches_scoped_match(item, match)), None) if match.get("competition_key") else user_favorite_for_match(favorites, match)
    if favorite is None:
        return []
    team, _ = favorite_team_context(favorite, match)
    # Check both directions: own-goal/provider-side corrections must not resend.
    return [f"favorite_goal_{direction}:{match_id(match)}:{event_id(event, legacy_index)}:{team['key']}:{telegram_id}"
            for direction in ("for", "against")]


def dispatch_event_notification(bot_app, telegram_id, match, event, *, lang="fa", favorites=(), legacy_index=0):
    with LIVE_NOTIFICATION_LOCK:
        return _dispatch_event_notification(bot_app, telegram_id, match, event,
            lang=lang, favorites=favorites, legacy_index=legacy_index)


def _dispatch_event_notification(bot_app, telegram_id, match, event, *, lang="fa", favorites=(), legacy_index=0):
    notification = event_notification(event, match, lang)
    if notification is None:
        return False
    kind, key, text = notification
    reference = notification_match_reference(match)
    alias = stable_moment_key(match, event, kind)
    alias_identity = (telegram_id, reference, kind, alias)
    if alias != key and alias_identity in delivered_pending_persistence:
        try:
            mark_live_notification_sent(*alias_identity)
            delivered_pending_persistence.discard(alias_identity)
        except Exception:
            live_notification_log("live_notification_delivered_persistence_retry_risk", notification_type=kind)
        return False
    old_keys = legacy_favorite_goal_keys(telegram_id, match, event, favorites, legacy_index) if kind == "goal" else []
    if any(notification_already_handled(old) for old in old_keys):
        suppress_live_notification_for_users([telegram_id], match, kind, key)
        suppress_live_notification_for_users([telegram_id], match, kind, alias)
        return False
    if alias != key and has_live_notification_been_sent(telegram_id, reference, kind, alias):
        return False
    sent = send_live_notification_once(bot_app, telegram_id, match, kind, key, text)
    if alias != key and (telegram_id, reference, kind, key) in delivered_pending_persistence:
        delivered_pending_persistence.add(alias_identity)
    if sent:
        if alias != key:
            delivered_pending_persistence.add(alias_identity)
            try:
                mark_live_notification_sent(*alias_identity)
                delivered_pending_persistence.discard(alias_identity)
            except Exception:
                live_notification_log("live_notification_delivered_persistence_retry_risk", notification_type=kind)
        for old in old_keys:
            try:
                suppress_notification_key(old, telegram_id=telegram_id, match_id_value=match_id(match))
            except Exception:
                live_notification_log("live_notification_legacy_alias_write_failed", notification_type=kind)
    return sent


def current_push_events(events):
    """Latest provider entry wins for an exact ID, without altering the timeline."""
    last = {}
    for index, event in enumerate(events):
        identity = clean_value(event.get("id") or event.get("event_id") or event.get("eventId"))
        if identity:
            last[identity] = index
    return [event for index, event in enumerate(events)
            if not (identity := clean_value(event.get("id") or event.get("event_id") or event.get("eventId")))
            or last[identity] == index]


def suppress_live_notification_for_users(user_ids, match, notification_type, event_key):
    reference = notification_match_reference(match)
    if not reference:
        return 0
    suppressed = 0
    for telegram_id in user_ids:
        if has_live_notification_been_sent(telegram_id, reference, notification_type, event_key):
            continue
        mark_live_notification_sent(telegram_id, reference, notification_type, event_key)
        suppressed += 1
    return suppressed


def seed_key_moments(user_ids, match, events):
    seeded = 0
    for event in current_push_events(events):
        notification = event_notification(event, match)
        if notification is not None:
            kind, key, _ = notification
            seeded += suppress_live_notification_for_users(user_ids, match, kind, key)
            alias = stable_moment_key(match, event, kind)
            if alias != key:
                seeded += suppress_live_notification_for_users(user_ids, match, kind, alias)
    return seeded


def seed_generic_live_notification_state(matches, favorites_by_user):
    seeded = 0
    for match in matches:
        user_ids = favorite_user_ids_for_match(favorites_by_user, match)
        if not user_ids:
            continue
        if is_definitely_finished(match) and has_final_score(match):
            seeded += suppress_live_notification_for_users(user_ids, match, "fulltime", "phase:fulltime")
            continue
        if not is_live_match(match):
            continue
        seeded += suppress_live_notification_for_users(user_ids, match, "match_started", "phase:kickoff")
        snapshot = match
        try:
            snapshot = refreshed_live_match(match) or match
        except Exception:
            pass
        if match_is_halftime(snapshot):
            seeded += suppress_live_notification_for_users(user_ids, snapshot, "halftime", "phase:halftime")
        if snapshot.get("supports_events") is not True:
            continue
        try:
            events = scoped_match_events(snapshot)
        except Exception:
            scheduler_state["pending_startup_event_seed"].add(notification_match_reference(snapshot))
            continue
        seeded += seed_key_moments(user_ids, snapshot, events)
    scheduler_state["seeded_existing_live_notifications"] = True
    live_notification_log("live_notification_startup_seeded", notifications=seeded)


def process_generic_final_confirmations(matches, bot_app, favorites_by_user, users_by_id):
    present_references = set()
    for match in matches:
        reference = notification_match_reference(match)
        if not reference:
            continue
        present_references.add(reference)
        if not is_definitely_finished(match) or not has_final_score(match):
            reset_final_confirmation(reference, "active_or_not_final")
            continue
        if not match_is_recently_finished(match):
            reset_final_confirmation(reference, "outside_recent_window")
            continue
        user_ids = favorite_user_ids_for_match(favorites_by_user, match)
        if not user_ids:
            reset_final_confirmation(reference, "no_favorite_users")
            continue
        current_score = final_confirmation_score(match)
        confirmation = pending_final_confirmations.get(reference)
        if confirmation is None or confirmation.get("last_score") != current_score:
            pending_final_confirmations[reference] = {"last_score": current_score, "count": 1, "confirmed": False}
            continue
        if confirmation["confirmed"]:
            continue
        confirmation["count"] += 1
        if confirmation["count"] < 2:
            continue
        confirmation["confirmed"] = True
        for telegram_id in user_ids:
            language_code = clean_value(users_by_id.get(telegram_id, {}).get("language_code")).lower()
            lang = "en" if language_code.startswith("en") else "fa"
            send_live_notification_once(bot_app, telegram_id, match, "fulltime", "phase:fulltime", get_final_notification_text(match, lang))
    for reference in set(pending_final_confirmations).difference(present_references):
        reset_final_confirmation(reference, "missing_from_daily_aggregate")


def check_legacy_live_match_notifications_once():
    if not live_notifications_enabled():
        return

    bot_app = scheduler_state["bot_app"]

    if bot_app is None:
        return

    if not scheduler_state["seeded_existing_live_notifications"]:
        seed_existing_match_notification_state()
        return

    matches = load_matches()
    live_matches = [match for match in matches if is_live_match(match)]
    process_final_confirmations(matches, bot_app)

    if not live_matches:
        return

    for match in live_matches:
        match_id_value = match_id(match)

        if match_id_value is None:
            continue

        notify_relevant_users(
            bot_app,
            match,
            "match_started",
            "started",
            build_match_started_message(match),
        )

        user_ids = get_relevant_users_for_match(match)
        try:
            events = load_events(match_id_value, strict=True)
        except RuntimeError:
            continue
        reference = notification_match_reference(match)
        if reference in scheduler_state["pending_startup_event_seed"]:
            seed_key_moments(user_ids, match, events)
            scheduler_state["pending_startup_event_seed"].discard(reference)
            continue
        favorites = get_all_favorite_teams_from_db()
        users = {user["telegram_id"]: user for user in get_all_users()}
        goal_index = 0
        for event in current_push_events(events):
            for telegram_id in user_ids:
                lang = "en" if str(users.get(telegram_id, {}).get("language_code") or "").startswith("en") else "fa"
                dispatch_event_notification(bot_app, telegram_id, match, event, lang=lang,
                    favorites=favorites.get(telegram_id, []), legacy_index=goal_index)
            if live_event_type(event) == "goal":
                goal_index += 1


def check_generic_live_match_notifications_once():
    bot_app = scheduler_state["bot_app"]
    if bot_app is None:
        return
    cycle_started = time.monotonic()
    live_notification_log("live_notification_cycle_started")
    try:
        matches = discover_generic_notification_matches()
    except RuntimeError:
        live_notification_log("live_notification_discovery_unavailable")
        return
    favorites_by_user = scheduler_state.get("favorite_teams")
    if not isinstance(favorites_by_user, dict):
        favorites_by_user = get_all_favorite_teams_from_db()
    users_by_id = {user["telegram_id"]: user for user in get_all_users()}
    live_notification_log("live_notification_matches_discovered", count=len(matches))
    if not scheduler_state["seeded_existing_live_notifications"]:
        seed_generic_live_notification_state(matches, favorites_by_user)
        live_notification_log(
            "live_notification_cycle_completed",
            checked=0,
            duration_ms=int((time.monotonic() - cycle_started) * 1000),
        )
        return

    checked = 0
    refreshed_matches = []
    for match in matches:
        user_ids = favorite_user_ids_for_match(favorites_by_user, match)
        if user_ids and match.get("status") == "upcoming":
            try:
                upcoming_alerts(match, user_ids, users_by_id, datetime.now(timezone.utc))
            except Exception:
                live_notification_log("upcoming_alerts_unavailable")
        if not user_ids or not is_live_match(match):
            refreshed_matches.append(match)
            continue
        try:
            snapshot = refreshed_live_match(match)
        except Exception:
            snapshot = None
        if snapshot is None or not is_live_match(snapshot):
            refreshed_matches.append(snapshot or match)
            continue
        refreshed_matches.append(snapshot)
        checked += 1
        live_notification_log(
            "live_notification_match_checked",
            competition_key=snapshot.get("competition_key"),
            match_id=match_id(snapshot),
        )
        for telegram_id in user_ids:
            send_live_notification_once(
                bot_app,
                telegram_id,
                snapshot,
                "match_started",
                "phase:kickoff",
                build_match_started_message(snapshot),
            )
        if match_is_halftime(snapshot):
            for telegram_id in user_ids:
                send_live_notification_once(
                    bot_app,
                    telegram_id,
                    snapshot,
                    "halftime",
                    "phase:halftime",
                    build_halftime_message(snapshot),
                )
        try:
            events = scoped_match_events(snapshot)
        except Exception:
            continue
        if events:
            pulse.capture(snapshot, events)
        reference = notification_match_reference(snapshot)
        if reference in scheduler_state["pending_startup_event_seed"]:
            seed_key_moments(user_ids, snapshot, events)
            scheduler_state["pending_startup_event_seed"].discard(reference)
            continue
        goal_index = 0
        for event in current_push_events(events):
            for telegram_id in user_ids:
                lang = "en" if str(users_by_id.get(telegram_id, {}).get("language_code") or "").startswith("en") else "fa"
                dispatch_event_notification(bot_app, telegram_id, snapshot, event, lang=lang,
                    favorites=favorites_by_user.get(telegram_id, []), legacy_index=goal_index)
            if live_event_type(event) == "goal":
                goal_index += 1
    process_generic_final_confirmations(
        refreshed_matches, bot_app, favorites_by_user, users_by_id
    )
    live_notification_log(
        "live_notification_cycle_completed",
        checked=checked,
        duration_ms=int((time.monotonic() - cycle_started) * 1000),
    )


def check_live_match_notifications_once():
    if not live_notifications_enabled():
        return
    if generic_live_notifications_enabled():
        return check_generic_live_match_notifications_once()
    return check_legacy_live_match_notifications_once()

def seed_existing_match_notification_state():
    if scheduler_state["seeded_existing_live_notifications"]:
        return

    users = get_all_users()
    favorites_by_user = get_all_favorite_teams_from_db()
    seeded_count = 0
    try:
        matches = load_matches(strict=True)
    except RuntimeError:
        live_notification_log("live_notification_startup_seed_deferred")
        return

    for match in matches:
        match_id_value = match_id(match)

        if not match_id_value:
            continue

        is_started = match_has_started(match)
        is_finished = is_definitely_finished(match) and has_final_score(match)

        if not is_started and not is_finished:
            continue

        for user in users:
            telegram_id = user["telegram_id"]
            favorite = user_favorite_for_match(favorites_by_user.get(telegram_id, []), match)

            if is_started:
                suppress_notification_key(
                    user_start_key(match, telegram_id, favorite),
                    telegram_id=telegram_id,
                    match_id_value=match_id_value,
                )
                seeded_count += 1

            if is_finished:
                suppress_notification_key(
                    user_finished_key(match, telegram_id, favorite),
                    telegram_id=telegram_id,
                    match_id_value=match_id_value,
                )
                seeded_count += 1
                if favorite:
                    suppress_notification_key(f"final:{match_id_value}:{telegram_id}",
                        telegram_id=telegram_id, match_id_value=match_id_value)

        user_ids = get_relevant_users_for_match(match)
        if is_started:
            seeded_count += suppress_live_notification_for_users(user_ids, match, "match_started", "started")
        try:
            events = load_events(match_id_value, strict=True)
        except RuntimeError:
            scheduler_state["pending_startup_event_seed"].add(notification_match_reference(match))
            continue
        seeded_count += seed_key_moments(user_ids, match, events)
        goal_events = [
            event for event in events
            if live_event_type(event) == "goal"
        ]

        for index, event in enumerate(goal_events):
            side = scoring_side(event, match)

            if side not in {"home", "away"}:
                continue

            scoring_team = team_display(match, side)

            for telegram_id, favorites in favorites_by_user.items():
                favorite = user_favorite_for_match(favorites, match)

                if not favorite:
                    continue

                favorite_team, _opponent = favorite_team_context(favorite, match)
                event_key = event_id(event, index)
                direction = "for" if scoring_team["key"] == favorite_team["key"] else "against"
                key = f"favorite_goal_{direction}:{match_id_value}:{event_key}:{favorite_team['key']}:{telegram_id}"
                suppress_notification_key(key, telegram_id=telegram_id, match_id_value=match_id_value)
                seeded_count += 1

    scheduler_state["seeded_existing_live_notifications"] = True
    print(f"Seeded existing match notification state without sending ({seeded_count} keys)")


def reminder_identity(telegram_id, match):
    competition_key = str(match.get("competition_key") or "").strip().lower()
    season_key = str(match.get("season_key") or "").strip().lower()
    match_id_value = str(
        match.get("match_id") or match.get("id") or ""
    ).strip()
    if not competition_key or not season_key or not match_id_value:
        return None
    return int(telegram_id), competition_key, season_key, match_id_value


def manual_reminder_key(identity):
    telegram_id, competition_key, season_key, match_id_value = identity
    return (
        f"manual:{telegram_id}:{competition_key}:"
        f"{season_key}:{match_id_value}"
    )


def scoped_match_reference(identity):
    _telegram_id, competition_key, season_key, match_id_value = identity
    return f"{competition_key}:{season_key}:{match_id_value}"


def is_legacy_worldcup_reminder(identity):
    return (
        identity[1] == LEGACY_REMINDER_COMPETITION_KEY
        and identity[2] == LEGACY_REMINDER_SEASON_KEY
    )


def reminder_in_delivery_window(match, now=None):
    current_time = datetime.now(timezone.utc) if now is None else now
    try:
        kickoff = parse_reminder_kickoff(match)
    except ReminderEligibilityError:
        return False
    notify_from = kickoff - timedelta(minutes=65)
    notify_until = kickoff - timedelta(minutes=55)
    return notify_from <= current_time <= notify_until


def send_manual_reminder(bot_app, telegram_id, match, identity, now=None):
    if match.get("reminder_state") == "retired":
        return
    if match.get("notified"):
        return False

    if is_legacy_worldcup_reminder(identity):
        if normalized_status(match) in {"live", "finished", "cancelled", "canceled", "postponed", "suspended"}:
            return False
        if not should_notify(match, now=now):
            return False
        message_builder = build_match_message
    else:
        try:
            validate_reminder_eligibility(match, now=now)
        except ReminderEligibilityError:
            return False
        if not reminder_in_delivery_window(match, now=now):
            return False
        message_builder = build_generic_match_message

    notification_key = manual_reminder_key(identity)
    if has_sent_notification(notification_key):
        print(f"Skipped duplicate notification: {notification_key}")
        return False

    try:
        text = message_builder(
            match,
            "\u06cc\u0627\u062f\u0622\u0648\u0631\u06cc \u0645\u0633\u0627\u0628\u0642\u0647",
        )
    except Exception:
        print(f"Failed manual reminder formatting: {notification_key}")
        return False

    if not send_once(
        bot_app,
        telegram_id,
        text,
        notification_key,
        scoped_match_reference(identity),
        "manual reminder",
    ):
        return False

    try:
        marked = mark_reminder_notified(
            telegram_id,
            identity[3],
            identity[1],
            identity[2],
        )
    except Exception:
        print(f"Failed to mark manual reminder notified: {notification_key}")
        return False
    if marked:
        match["notified"] = True
    return marked


def reminder_snapshot_changed(stored, refreshed):
    stored_snapshot = dict(stored)
    stored_snapshot.pop("notified", None)
    refreshed_snapshot = dict(refreshed)
    refreshed_snapshot.pop("notified", None)
    return stored_snapshot != refreshed_snapshot


def refresh_generic_reminder_group(scope, entries, now=None):
    competition_key, season_key = scope
    try:
        matches = get_matches_for_season(
            competition_key, season_key, status="all"
        )
        if not isinstance(matches, list):
            raise RuntimeError("Unavailable season matches")
    except Exception:
        print(
            "Reminder refresh failed for "
            f"competition_key={competition_key} season_key={season_key}"
        )
        return

    matches_by_id = {
        str(match.get("id")).strip(): match
        for match in matches
        if isinstance(match, dict)
        and match.get("id") is not None
        and str(match.get("id")).strip()
    }
    bot_app = scheduler_state["bot_app"]
    for telegram_id, reminder, identity in entries:
        authoritative = matches_by_id.get(identity[3])
        if authoritative is None:
            continue
        refreshed = dict(authoritative)
        refreshed["competition_key"] = competition_key
        refreshed["season_key"] = season_key
        refreshed["match_id"] = identity[3]
        refreshed["id"] = identity[3]
        refreshed["notified"] = False
        from reminder_lifecycle_service import lifecycle_snapshot
        refreshed = lifecycle_snapshot(refreshed, now)
        if reminder_snapshot_changed(reminder, refreshed):
            try:
                updated = update_reminder_snapshot(
                    telegram_id,
                    identity[3],
                    competition_key,
                    season_key,
                    refreshed,
                )
            except Exception:
                print(
                    "Reminder snapshot update failed: "
                    f"{manual_reminder_key(identity)}"
                )
                continue
            if not updated:
                continue
        reminder.clear()
        reminder.update(refreshed)
        send_manual_reminder(
            bot_app, telegram_id, reminder, identity, now=now
        )


def check_manual_reminders(now=None):
    bot_app = scheduler_state["bot_app"]
    reminders = scheduler_state["reminders"]

    if bot_app is None or reminders is None:
        print("Manual reminders skipped: missing bot or reminders.")
        return

    generic_groups = {}
    legacy_entries = []
    for telegram_id, user_reminders in list(reminders.items()):
        for match in user_reminders:
            if match.get("notified") or match.get("reminder_state") == "retired":
                continue
            identity = reminder_identity(telegram_id, match)
            if identity is None:
                print(
                    "Skipped reminder with invalid identity "
                    f"for user_id={telegram_id}"
                )
                continue
            entry = (telegram_id, match, identity)
            if is_legacy_worldcup_reminder(identity):
                kickoff = parse_kickoff(match)
                current = now or datetime.now(timezone.utc)
                terminal = normalized_status(match) in {"live", "finished", "cancelled", "canceled", "postponed", "suspended"}
                expired = kickoff is not None and kickoff - timedelta(minutes=55) < current
                if terminal or expired:
                    retired = {**match, "reminder_state": "retired", "retirement_reason": "match_ineligible" if terminal else "trigger_expired"}
                    try:
                        if update_reminder_snapshot(telegram_id, identity[3], identity[1], identity[2], retired):
                            match.update(retired)
                    except Exception:
                        print(f"Reminder retirement unavailable: {manual_reminder_key(identity)}")
                    continue
                legacy_entries.append(entry)
            else:
                generic_groups.setdefault(identity[1:3], []).append(entry)

    for telegram_id, match, identity in legacy_entries:
        send_manual_reminder(
            bot_app, telegram_id, match, identity, now=now
        )
    for scope, entries in generic_groups.items():
        refresh_generic_reminder_group(scope, entries, now=now)


def check_match_start_notifications():
    bot_app = scheduler_state["bot_app"]

    if bot_app is None:
        return

    users = get_all_users()
    favorites_by_user = get_all_favorite_teams_from_db()

    for match in load_matches():
        match_id_value = match_id(match)

        if not match_id_value or not match_has_started(match):
            continue

        for user in users:
            telegram_id = user["telegram_id"]
            favorite = user_favorite_for_match(favorites_by_user.get(telegram_id, []), match)

            if favorite:
                key = user_start_key(match, telegram_id, favorite)
                if notification_already_handled(f"global_match_start:{match_id_value}:{telegram_id}"):
                    print(f"Skipped duplicate notification: {key}")
                    continue
                text = f"{DEFAULT_STAR} \u0628\u0627\u0632\u06cc \u062a\u06cc\u0645 \u0645\u062d\u0628\u0648\u0628\u062a \u0634\u0631\u0648\u0639 \u0634\u062f\n{fixture_line(match)}"
                send_once(bot_app, telegram_id, text, key, match_id_value, "match start notification")
            else:
                key = f"global_match_start:{match_id_value}:{telegram_id}"
                if has_user_match_specific_notification("favorite_match_start", match, telegram_id):
                    print(f"Skipped duplicate notification: {key}")
                    continue
                text = f"\U0001f514 \u0628\u0627\u0632\u06cc \u0634\u0631\u0648\u0639 \u0634\u062f\n{fixture_line(match)}"
                send_once(bot_app, telegram_id, text, key, match_id_value, "match start notification")


def check_match_finished_notifications():
    bot_app = scheduler_state["bot_app"]

    if bot_app is None:
        return

    process_final_confirmations(load_matches(), bot_app)


def check_favorite_goal_notifications():
    if not live_notifications_enabled():
        return
    bot_app = scheduler_state["bot_app"]

    if bot_app is None:
        return

    if not scheduler_state["seeded_existing_live_notifications"]:
        seed_existing_match_notification_state()
        return

    favorites_by_user = get_all_favorite_teams_from_db()

    if not favorites_by_user:
        return

    for match in load_matches():
        match_id_value = match_id(match)

        if not match_id_value or not (match_has_started(match) or match_is_finished(match)):
            continue

        try:
            events = load_events(match_id_value, strict=True)
        except RuntimeError:
            continue
        reference = notification_match_reference(match)
        if reference in scheduler_state["pending_startup_event_seed"]:
            seed_key_moments(favorite_user_ids_for_match(favorites_by_user, match), match, events)
            scheduler_state["pending_startup_event_seed"].discard(reference)
            continue
        goal_events = [
            event for event in current_push_events(events)
            if is_scoring_event(event)
        ]

        if not goal_events:
            continue

        users = {user["telegram_id"]: user for user in get_all_users()}
        old_goal_indexes = {id(row): index for index, row in enumerate(
            row for row in events if live_event_type(row) == "goal")}
        for event in goal_events:
            for telegram_id, favorites in favorites_by_user.items():
                relevant = any(favorite_matches_scoped_match(item, match) for item in favorites) if match.get("competition_key") else user_favorite_for_match(favorites, match) is not None
                if not relevant:
                    continue
                lang = "en" if str(users.get(telegram_id, {}).get("language_code") or "").startswith("en") else "fa"
                dispatch_event_notification(bot_app, telegram_id, match, event, lang=lang,
                    favorites=favorites, legacy_index=old_goal_indexes.get(id(event), 0))


def check_all_notifications():
    print("Checking notifications...")

    try:
        check_manual_reminders()
    except Exception as error:
        print(f"Scheduler check failed in check_manual_reminders: {error}")


def start_scheduler(
    bot_app,
    reminders,
    favorite_teams,
    get_matches,
    get_events=None,
    event_loop=None,
    get_daily_matches=None,
    get_live_match=None,
    get_scoped_events=None,
    get_competitions=None,
):
    scheduler_state["bot_app"] = bot_app
    scheduler_state["reminders"] = reminders
    scheduler_state["favorite_teams"] = favorite_teams
    scheduler_state["get_matches"] = get_matches
    scheduler_state["get_events"] = get_events
    scheduler_state["get_daily_matches"] = get_daily_matches
    scheduler_state["get_live_match"] = get_live_match
    scheduler_state["get_scoped_events"] = get_scoped_events
    scheduler_state["get_competitions"] = get_competitions
    scheduler_state["event_loop"] = event_loop

    if not scheduler.running:
        from news_ingestion import register_news_job
        register_news_job(scheduler)
        scheduler_state["news_started"] = datetime.now(timezone.utc)
        if env_flag("ENABLE_NEWS_PUSH"):
            scheduler.add_job(send_reviewed_news, "interval", seconds=60,
                              id="reviewed_news", max_instances=1, replace_existing=True, coalesce=True)
        scheduler.add_job(
            check_all_notifications,
            "interval",
            minutes=1,
            id="matchpulse_notifications",
            replace_existing=True,
        )
        scheduler.add_job(
            check_live_match_notifications,
            "interval",
            seconds=live_notification_interval_seconds(),
            id="matchpulse_live_notifications",
            replace_existing=True,
            max_instances=1,
        )
        scheduler.start()
        print("Scheduler started...")


def provider_health(ok):
    try:
        count = pulse.heartbeat("daily", ok)
        if count == 3:
            live_notification_log("provider_outage", consecutive=count)
            if env_flag("ENABLE_OPERATOR_ALERTS") and not notification_dry_run():
                for uid in os.getenv("MATCHPULSE_ADMIN_IDS","").split(","):
                    if uid.strip().isdigit():
                        send_once(scheduler_state["bot_app"], int(uid), "MatchPulse · Daily feed failed 3 checks",
                                  f"operator:daily:{uid.strip()}:{int(time.time()//3600)}")
    except Exception:
        live_notification_log("health_storage_unavailable")


def upcoming_alerts(match, user_ids, users, now):
    kickoff = parse_kickoff(match)
    if not kickoff or not 0 < (kickoff-now).total_seconds() <= 5400 or match.get("status") != "upcoming":
        return
    from competition_service import get_competition
    scope = match["competition_key"], match["season_key"], match["id"]
    competition = get_competition(scope[0]) or {}
    with pulse.connection() as db:
        row = db.execute("SELECT data FROM pulse_reports WHERE scope=? AND season=? AND game=?", scope).fetchone()
        ready = row and len(json.loads(row[0])["lineups"]) == 2
        recipients = []
        for uid in user_ids:
            prefs = pulse.preferences(db, uid)
            if pulse.muted(prefs,now):
                continue
            if (prefs["prediction"] and 300 < (kickoff-now).total_seconds() <= 1800
                    and competition.get("supports_predictions") and not db.execute(
                        "SELECT 1 FROM predictions WHERE telegram_id=? AND competition_key=? AND season_key=? AND match_id=?",
                        (uid, *scope)).fetchone()):
                recipients.append((uid,"prediction","پیش‌بینی بازی","Prediction reminder"))
            if ready and prefs["lineup"]:
                recipients.append((uid,"lineup","ترکیب دو تیم اعلام شد","Lineups confirmed"))
    for uid,kind,fa,en in recipients:
        lang = "en" if (users.get(uid,{}).get("language_code") or "").startswith("en") else "fa"
        names = " – ".join(localized_team_name(match,side,lang) or "" for side in ("home","away"))
        send_live_notification_once(scheduler_state["bot_app"],uid,match,kind,"pre:"+kind,
                                    (fa if lang=="fa" else en)+"\n"+names)


def send_reviewed_news():
    if not env_flag("ENABLE_NEWS_PUSH") or notification_dry_run() or not scheduler_state.get("bot_app"):
        return
    from news_delivery import deliver
    def send(uid, text):
        loop = scheduler_state["event_loop"]
        if not loop or loop.is_closed():
            raise RuntimeError("Unavailable Telegram loop")
        future = asyncio.run_coroutine_threadsafe(send_telegram_message(scheduler_state["bot_app"],uid,text),loop)
        future.result(timeout=30)
    deliver(send, scheduler_state["news_started"])
