import sqlite3
import json
from pathlib import Path

from favorite_schema import ensure_favorite_teams_v2_schema, favorite_teams_schema_state
from prediction_schema import ensure_prediction_v2_schema
from prediction_evaluation_service import canonical_prediction_result, calculate_prediction_stats
from reminder_schema import (
    ensure_reminders_v2_schema,
    reminders_schema_state,
    reminders_v2_migration_recorded,
)

DB_PATH = Path(__file__).parent / "matchpulse.db"


class FavoriteTeamsV2RequiredError(RuntimeError):
    pass


def get_connection():
    return sqlite3.connect(DB_PATH)


def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            telegram_id INTEGER PRIMARY KEY,
            first_name TEXT,
            last_name TEXT,
            username TEXT,
            language_code TEXT
        )
        """
    )

    reminders_migration_recorded = reminders_v2_migration_recorded(conn)
    favorite_teams_schema = ensure_favorite_teams_v2_schema(conn)
    reminders_schema = ensure_reminders_v2_schema(conn)

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS match_score_overrides (
            match_id INTEGER PRIMARY KEY,
            external_match_id INTEGER,
            status TEXT,
            home_score INTEGER,
            away_score INTEGER,
            result TEXT,
            last_updated TEXT,
            source TEXT
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS sent_notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            notification_key TEXT UNIQUE,
            user_id INTEGER,
            match_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    ensure_live_notification_tables(conn)

    prediction_schema = ensure_prediction_v2_schema(conn)
    from pulse_service import ensure_tables
    ensure_tables(conn)

    conn.commit()
    conn.close()

    print("Database initialized...")
    if prediction_schema == "legacy":
        print("Legacy predictions schema detected; run the explicit prediction_v2 migration.")
    elif prediction_schema == "unknown":
        print("Unknown predictions schema detected; it was left untouched.")
    if favorite_teams_schema == "legacy":
        print("Legacy favorites schema detected; run the explicit favorite_teams_v2 migration.")
    elif favorite_teams_schema == "unknown":
        print("Unknown favorites schema detected; it was left untouched.")
    if reminders_schema == "legacy":
        print("Legacy reminders schema detected; run the explicit reminders_v2 migration.")
    elif reminders_schema == "unknown":
        print("Unknown reminders schema detected; it was left untouched.")
    elif reminders_schema == "v2" and not reminders_migration_recorded:
        print("Reminders V2 schema has no migration marker; it was left untouched.")


def normalize_team_key(value):
    return (
        "".join(str(value or "").strip().lower().split())
        .replace("\u200c", "")
        .replace("-", "")
        .replace("_", "")
    )


ALLOWED_PREDICTIONS = {"home", "draw", "away"}
ALLOWED_PREDICTION_TYPES = {"result", "exact_score"}


def derived_prediction_result(home_score, away_score):
    if home_score > away_score:
        return "home"
    if home_score < away_score:
        return "away"
    return "draw"


def validate_prediction_shape(prediction_type, predicted_result, home_score, away_score):
    if prediction_type not in ALLOWED_PREDICTION_TYPES:
        raise ValueError("Invalid prediction type")

    if prediction_type == "result":
        if predicted_result not in ALLOWED_PREDICTIONS or home_score is not None or away_score is not None:
            raise ValueError("Invalid result prediction")
        return predicted_result, None, None

    if (
        not isinstance(home_score, int)
        or isinstance(home_score, bool)
        or not isinstance(away_score, int)
        or isinstance(away_score, bool)
        or home_score < 0
        or away_score < 0
    ):
        raise ValueError("Invalid exact score prediction")

    derived_result = derived_prediction_result(home_score, away_score)
    if predicted_result not in {None, derived_result}:
        raise ValueError("Invalid exact score result")
    return derived_result, home_score, away_score


PREDICTION_V2_SELECT = """
    SELECT id, telegram_id, competition_key, season_key, match_id,
           prediction_type, predicted_result, home_score, away_score,
           points_awarded, evaluated_at, created_at, updated_at
    FROM predictions
"""


def prediction_v2_from_row(row):
    prediction = {
        "id": row[0],
        "telegram_id": row[1],
        "competition_key": row[2],
        "season_key": row[3],
        "match_id": row[4],
        "prediction_type": row[5],
        "predicted_result": row[6],
        "home_score": row[7],
        "away_score": row[8],
        "points_awarded": row[9],
        "evaluated_at": row[10],
        "created_at": row[11],
        "updated_at": row[12],
    }
    if prediction["prediction_type"] == "result":
        prediction["prediction"] = prediction["predicted_result"]
    return prediction


def save_prediction_v2(
    telegram_id,
    competition_key,
    season_key,
    match_id,
    prediction_type,
    predicted_result=None,
    home_score=None,
    away_score=None,
):
    predicted_result, home_score, away_score = validate_prediction_shape(
        prediction_type, predicted_result, home_score, away_score
    )
    canonical_match_id = str(match_id)
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO predictions (
                telegram_id, competition_key, season_key, match_id,
                prediction_type, predicted_result, home_score, away_score
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(telegram_id, competition_key, season_key, match_id) DO UPDATE SET
                prediction_type = excluded.prediction_type,
                predicted_result = excluded.predicted_result,
                home_score = excluded.home_score,
                away_score = excluded.away_score,
                points_awarded = NULL,
                evaluated_at = NULL,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                telegram_id,
                competition_key,
                season_key,
                canonical_match_id,
                prediction_type,
                predicted_result,
                home_score,
                away_score,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_prediction_v2(telegram_id, competition_key, season_key, canonical_match_id)


def get_prediction_v2(telegram_id, competition_key, season_key, match_id):
    conn = get_connection()
    try:
        row = conn.execute(
            PREDICTION_V2_SELECT
            + " WHERE telegram_id = ? AND competition_key = ? AND season_key = ? AND match_id = ?",
            (telegram_id, competition_key, season_key, str(match_id)),
        ).fetchone()
    finally:
        conn.close()
    return prediction_v2_from_row(row) if row else None


def get_user_predictions_v2(telegram_id, competition_key=None, season_key=None):
    clauses = ["telegram_id = ?"]
    parameters = [telegram_id]
    if competition_key is not None:
        clauses.append("competition_key = ?")
        parameters.append(competition_key)
    if season_key is not None:
        clauses.append("season_key = ?")
        parameters.append(season_key)

    query = PREDICTION_V2_SELECT + " WHERE " + " AND ".join(clauses)
    query += " ORDER BY updated_at DESC, id DESC"
    conn = get_connection()
    try:
        rows = conn.execute(query, parameters).fetchall()
    finally:
        conn.close()
    return [prediction_v2_from_row(row) for row in rows]


def get_predictions_v2(competition_key=None, season_key=None):
    clauses = []
    parameters = []
    if competition_key is not None:
        clauses.append("competition_key = ?")
        parameters.append(competition_key)
    if season_key is not None:
        clauses.append("season_key = ?")
        parameters.append(season_key)

    query = PREDICTION_V2_SELECT
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY updated_at DESC, id DESC"
    conn = get_connection()
    try:
        rows = conn.execute(query, parameters).fetchall()
    finally:
        conn.close()
    return [prediction_v2_from_row(row) for row in rows]


def get_users_by_telegram_ids(telegram_ids):
    normalized_ids = sorted(set(telegram_ids))
    if not normalized_ids:
        return {}

    placeholders = ", ".join("?" for _ in normalized_ids)
    conn = get_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT telegram_id, first_name, last_name, username
            FROM users
            WHERE telegram_id IN ({placeholders})
            """,
            normalized_ids,
        ).fetchall()
    finally:
        conn.close()
    return {
        row[0]: {
            "telegram_id": row[0],
            "first_name": row[1],
            "last_name": row[2],
            "username": row[3],
        }
        for row in rows
    }


def team_key_from_data(team):
    return normalize_team_key(
        team.get("team_key")
        or team.get("name_en")
        or team.get("home_en")
        or team.get("away_en")
        or team.get("name_fa")
        or team.get("team_name")
        or team.get("name")
        or team.get("id")
    )


def prepare_favorite_team(team):
    item = dict(team)
    item["team_key"] = item.get("team_key") or team_key_from_data(item)
    item["team_name"] = item.get("team_name") or item.get("name_en") or item.get("name_fa") or item.get("name")
    return item


def save_user_to_db(user):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        INSERT OR REPLACE INTO users (
            telegram_id,
            first_name,
            last_name,
            username,
            language_code
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            user.telegram_id,
            user.first_name,
            user.last_name,
            user.username,
            user.language_code,
        ),
    )

    conn.commit()
    conn.close()


def get_all_users_from_db():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT telegram_id, first_name, last_name, username, language_code
        FROM users
        """
    )

    rows = cursor.fetchall()
    conn.close()

    users = []

    for row in rows:
        users.append(
            {
                "telegram_id": row[0],
                "first_name": row[1],
                "last_name": row[2],
                "username": row[3],
                "language_code": row[4],
            }
        )

    return users


def require_favorite_teams_v2(conn):
    state = favorite_teams_schema_state(conn)
    if state != "v2":
        raise FavoriteTeamsV2RequiredError(state)


def save_favorite_team_v2_to_db(telegram_id, competition_key, team_id):
    conn = get_connection()
    try:
        require_favorite_teams_v2(conn)
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO favorite_teams (
                telegram_id, competition_key, team_id
            ) VALUES (?, ?, ?)
            """,
            (telegram_id, competition_key, str(team_id)),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def get_favorite_team_identities_v2_from_db(telegram_id):
    conn = get_connection()
    try:
        require_favorite_teams_v2(conn)
        rows = conn.execute(
            """
            SELECT id, competition_key, team_id, created_at
            FROM favorite_teams
            WHERE telegram_id = ?
            ORDER BY created_at, id
            """,
            (telegram_id,),
        ).fetchall()
    finally:
        conn.close()

    return [
        {
            "id": row[0],
            "competition_key": row[1],
            "team_id": row[2],
            "created_at": row[3],
        }
        for row in rows
    ]


def delete_favorite_team_v2_from_db(telegram_id, competition_key, team_id):
    conn = get_connection()
    try:
        require_favorite_teams_v2(conn)
        cursor = conn.execute(
            """
            DELETE FROM favorite_teams
            WHERE telegram_id = ?
              AND competition_key = ?
              AND team_id = ?
            """,
            (telegram_id, competition_key, str(team_id)),
        )
        deleted = cursor.rowcount > 0
        conn.commit()
        return deleted
    finally:
        conn.close()


def save_favorite_team_to_db(telegram_id, team):
    conn = get_connection()
    cursor = conn.cursor()
    favorite_team = prepare_favorite_team(team)

    cursor.execute(
        """
        INSERT OR IGNORE INTO favorite_teams (
            telegram_id,
            team_id,
            team_key,
            team_name,
            team_data
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            telegram_id,
            favorite_team["id"],
            favorite_team["team_key"],
            favorite_team["team_name"],
            json.dumps(favorite_team, ensure_ascii=False),
        ),
    )

    conn.commit()
    conn.close()


def get_favorite_teams_from_db(telegram_id):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT team_data
        FROM favorite_teams
        WHERE telegram_id = ?
        """,
        (telegram_id,),
    )

    rows = cursor.fetchall()
    conn.close()

    return [prepare_favorite_team(json.loads(row[0])) for row in rows]


def delete_favorite_team_from_db(telegram_id, team_id, team_key=None):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        DELETE FROM favorite_teams
        WHERE telegram_id = ?
          AND (
            team_id = ?
            OR team_key = ?
          )
        """,
        (telegram_id, team_id, team_key),
    )

    deleted_count = cursor.rowcount

    conn.commit()
    conn.close()

    return deleted_count > 0


LEGACY_REMINDER_COMPETITION_KEY = "worldcup2026"
LEGACY_REMINDER_SEASON_KEY = "2026"


def _canonical_reminder_identity(match_id, competition_key=None, season_key=None):
    if competition_key is None and season_key is None:
        competition_key = LEGACY_REMINDER_COMPETITION_KEY
        season_key = LEGACY_REMINDER_SEASON_KEY
    elif competition_key is None or season_key is None:
        raise ValueError("Reminder competition_key and season_key must be provided together")

    canonical_match_id = str(match_id).strip() if match_id is not None else ""
    if not canonical_match_id:
        raise ValueError("Reminder match_id is required")
    return str(competition_key), str(season_key), canonical_match_id


def _require_legacy_worldcup_identity(competition_key, season_key, match_id):
    if (
        competition_key != LEGACY_REMINDER_COMPETITION_KEY
        or season_key != LEGACY_REMINDER_SEASON_KEY
    ):
        raise RuntimeError("Scoped reminders require the explicit reminders_v2 migration")
    try:
        return int(match_id)
    except (TypeError, ValueError) as error:
        raise ValueError("Legacy World Cup reminder match_id must be an integer") from error


def _decode_reminder_row(row):
    competition_key, season_key, match_id, match_data, notified = row
    match = json.loads(match_data)
    match["competition_key"] = competition_key
    match["season_key"] = season_key
    match["match_id"] = match_id
    match.setdefault("id", match_id)
    match["notified"] = bool(notified)
    return match


def save_reminder_to_db(
    telegram_id, match, competition_key=None, season_key=None
):
    match_competition = competition_key
    match_season = season_key
    if match_competition is None and match_season is None:
        match_competition = match.get("competition_key")
        match_season = match.get("season_key")
    competition_key, season_key, match_id = _canonical_reminder_identity(
        match.get("id"), match_competition, match_season
    )
    match_data = json.dumps(match, ensure_ascii=False)

    conn = get_connection()
    try:
        state = reminders_schema_state(conn)
        if state == "v2":
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO reminders (
                    telegram_id, competition_key, season_key,
                    match_id, match_data, notified
                )
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (telegram_id, competition_key, season_key, match_id, match_data),
            )
            if cursor.rowcount == 0:
                existing = conn.execute(
                    "SELECT match_data, notified FROM reminders WHERE telegram_id = ? AND competition_key = ? AND season_key = ? AND match_id = ?",
                    (telegram_id, competition_key, season_key, match_id),
                ).fetchone()
                # Only explicit, validated creation may renew an unsent retired reminder.
                # Never reset a sent reminder or its persistent notification dedupe state.
                if existing and not existing[1] and json.loads(existing[0]).get("reminder_state") == "retired":
                    cursor = conn.execute(
                        "UPDATE reminders SET match_data = ? WHERE telegram_id = ? AND competition_key = ? AND season_key = ? AND match_id = ? AND notified = 0",
                        (match_data, telegram_id, competition_key, season_key, match_id),
                    )
        elif state == "legacy":
            legacy_match_id = _require_legacy_worldcup_identity(
                competition_key, season_key, match_id
            )
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO reminders (
                    telegram_id, match_id, match_data, notified
                )
                VALUES (?, ?, ?, 0)
                """,
                (telegram_id, legacy_match_id, match_data),
            )
        else:
            raise RuntimeError("Unsupported reminders schema")
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def get_reminders_from_db(telegram_id, competition_key=None, season_key=None):
    if (competition_key is None) != (season_key is None):
        raise ValueError("Reminder competition_key and season_key must be provided together")

    conn = get_connection()
    try:
        state = reminders_schema_state(conn)
        if state == "v2":
            query = """
                SELECT competition_key, season_key, match_id, match_data, notified
                FROM reminders
                WHERE telegram_id = ?
            """
            params = [telegram_id]
            if competition_key is not None:
                query += " AND competition_key = ? AND season_key = ?"
                params.extend((str(competition_key), str(season_key)))
            query += " ORDER BY id"
            rows = conn.execute(query, params).fetchall()
        elif state == "legacy":
            if competition_key is not None:
                _require_legacy_worldcup_identity(
                    str(competition_key), str(season_key), "0"
                )
            rows = conn.execute(
                """
                SELECT 'worldcup2026', '2026', CAST(match_id AS TEXT),
                       match_data, notified
                FROM reminders
                WHERE telegram_id = ?
                ORDER BY id
                """,
                (telegram_id,),
            ).fetchall()
        else:
            raise RuntimeError("Unsupported reminders schema")
    finally:
        conn.close()

    return [_decode_reminder_row(row) for row in rows]


def update_reminder_snapshot(
    telegram_id, match_id, competition_key, season_key, match
):
    competition_key, season_key, match_id = _canonical_reminder_identity(
        match_id, competition_key, season_key
    )
    snapshot = dict(match)
    snapshot.pop("notified", None)
    snapshot["competition_key"] = competition_key
    snapshot["season_key"] = season_key
    snapshot["match_id"] = match_id
    snapshot["id"] = match_id
    match_data = json.dumps(snapshot, ensure_ascii=False)

    conn = get_connection()
    try:
        state = reminders_schema_state(conn)
        if state != "v2":
            raise RuntimeError("Scoped reminder snapshots require reminders_v2")
        cursor = conn.execute(
            """
            UPDATE reminders
            SET match_data = ?
            WHERE telegram_id = ?
              AND competition_key = ?
              AND season_key = ?
              AND match_id = ?
            """,
            (match_data, telegram_id, competition_key, season_key, match_id),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def delete_reminder_from_db(
    telegram_id, match_id, competition_key=None, season_key=None
):
    competition_key, season_key, match_id = _canonical_reminder_identity(
        match_id, competition_key, season_key
    )
    conn = get_connection()
    try:
        state = reminders_schema_state(conn)
        if state == "v2":
            cursor = conn.execute(
                """
                DELETE FROM reminders
                WHERE telegram_id = ?
                  AND competition_key = ?
                  AND season_key = ?
                  AND match_id = ?
                """,
                (telegram_id, competition_key, season_key, match_id),
            )
        elif state == "legacy":
            legacy_match_id = _require_legacy_worldcup_identity(
                competition_key, season_key, match_id
            )
            cursor = conn.execute(
                "DELETE FROM reminders WHERE telegram_id = ? AND match_id = ?",
                (telegram_id, legacy_match_id),
            )
        else:
            raise RuntimeError("Unsupported reminders schema")
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def get_all_reminders_from_db():
    conn = get_connection()
    try:
        state = reminders_schema_state(conn)
        if state == "v2":
            rows = conn.execute(
                """
                SELECT telegram_id, competition_key, season_key,
                       match_id, match_data, notified
                FROM reminders
                ORDER BY id
                """
            ).fetchall()
        elif state == "legacy":
            rows = conn.execute(
                """
                SELECT telegram_id, 'worldcup2026', '2026',
                       CAST(match_id AS TEXT), match_data, notified
                FROM reminders
                ORDER BY id
                """
            ).fetchall()
        else:
            raise RuntimeError("Unsupported reminders schema")
    finally:
        conn.close()

    result = {}
    for row in rows:
        result.setdefault(row[0], []).append(_decode_reminder_row(row[1:]))
    return result


def mark_reminder_notified(
    telegram_id, match_id, competition_key=None, season_key=None
):
    competition_key, season_key, match_id = _canonical_reminder_identity(
        match_id, competition_key, season_key
    )
    conn = get_connection()
    try:
        state = reminders_schema_state(conn)
        if state == "v2":
            cursor = conn.execute(
                """
                UPDATE reminders
                SET notified = 1
                WHERE telegram_id = ?
                  AND competition_key = ?
                  AND season_key = ?
                  AND match_id = ?
                """,
                (telegram_id, competition_key, season_key, match_id),
            )
        elif state == "legacy":
            legacy_match_id = _require_legacy_worldcup_identity(
                competition_key, season_key, match_id
            )
            cursor = conn.execute(
                """
                UPDATE reminders SET notified = 1
                WHERE telegram_id = ? AND match_id = ?
                """,
                (telegram_id, legacy_match_id),
            )
        else:
            raise RuntimeError("Unsupported reminders schema")
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()

def get_all_favorite_teams_from_db():
    conn = get_connection()
    try:
        require_favorite_teams_v2(conn)
        rows = conn.execute(
            """
            SELECT id, telegram_id, competition_key, team_id, created_at
            FROM favorite_teams
            ORDER BY created_at, id
            """
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return {}

    identities = [
        {
            "id": row[0],
            "competition_key": row[2],
            "team_id": row[3],
            "created_at": row[4],
        }
        for row in rows
    ]

    from favorite_service import resolve_favorite_identities

    resolved = resolve_favorite_identities(identities)
    result = {}

    for row, team in zip(rows, resolved["favorite_teams"]):
        result.setdefault(row[1], []).append(team)

    return result


def has_sent_notification(notification_key):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT 1
        FROM sent_notifications
        WHERE notification_key = ?
        LIMIT 1
        """,
        (notification_key,),
    )

    row = cursor.fetchone()
    conn.close()

    return row is not None


def mark_notification_sent(notification_key, user_id=None, match_id=None):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        INSERT OR IGNORE INTO sent_notifications (
            notification_key,
            user_id,
            match_id
        )
        VALUES (?, ?, ?)
        """,
        (notification_key, user_id, str(match_id) if match_id is not None else None),
    )

    inserted = cursor.rowcount > 0
    conn.commit()
    conn.close()

    return inserted


def delete_live_notification_history():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        DELETE FROM sent_notifications
        WHERE notification_key LIKE 'global_match_start:%'
           OR notification_key LIKE 'global_match_finished:%'
           OR notification_key LIKE 'favorite_match_start:%'
           OR notification_key LIKE 'favorite_match_finished:%'
           OR notification_key LIKE 'favorite_goal_for:%'
           OR notification_key LIKE 'favorite_goal_against:%'
        """
    )

    deleted_count = cursor.rowcount
    conn.commit()
    conn.close()

    return deleted_count


def get_all_users():
    return get_all_users_from_db()


def add_favorite_team(user_id, team):
    save_favorite_team_to_db(user_id, team)
    return get_favorite_teams_from_db(user_id)


def remove_favorite_team(user_id, team):
    team_id = team.get("id") if isinstance(team, dict) else team
    delete_favorite_team_from_db(user_id, team_id)
    return get_favorite_teams_from_db(user_id)


def get_favorite_teams(user_id):
    return get_favorite_teams_from_db(user_id)


def get_users_by_favorite_team(team_name):
    requested_key = normalize_team_key(team_name)
    users = []

    for telegram_id, teams in get_all_favorite_teams_from_db().items():
        for team in teams:
            keys = {
                normalize_team_key(team.get("team_key")),
                normalize_team_key(team.get("team_name")),
                normalize_team_key(team.get("name_en")),
                normalize_team_key(team.get("name_fa")),
            }

            if requested_key in keys:
                users.append(telegram_id)
                break

    return users


def save_match_score_override_to_db(override):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        INSERT INTO match_score_overrides (
            match_id,
            external_match_id,
            status,
            home_score,
            away_score,
            result,
            last_updated,
            source
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(match_id) DO UPDATE SET
            external_match_id = excluded.external_match_id,
            status = excluded.status,
            home_score = excluded.home_score,
            away_score = excluded.away_score,
            result = excluded.result,
            last_updated = excluded.last_updated,
            source = excluded.source
        """,
        (
            override["match_id"],
            override.get("external_match_id"),
            override.get("status"),
            override.get("home_score"),
            override.get("away_score"),
            override.get("result"),
            override.get("last_updated"),
            override.get("source"),
        ),
    )

    conn.commit()
    conn.close()


def get_all_match_score_overrides_from_db():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT
            match_id,
            external_match_id,
            status,
            home_score,
            away_score,
            result,
            last_updated,
            source
        FROM match_score_overrides
        """
    )

    rows = cursor.fetchall()
    conn.close()

    overrides = {}

    for row in rows:
        overrides[row[0]] = {
            "match_id": row[0],
            "external_match_id": row[1],
            "status": row[2],
            "home_score": row[3],
            "away_score": row[4],
            "result": row[5],
            "last_updated": row[6],
            "source": row[7],
        }

    return overrides


def ensure_live_notification_tables(conn=None):
    owns_connection = conn is None

    if owns_connection:
        conn = get_connection()

    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS live_notification_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            match_id INTEGER NOT NULL,
            notification_type TEXT NOT NULL,
            event_key TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(telegram_id, match_id, notification_type, event_key)
        )
        """
    )

    if owns_connection:
        conn.commit()
        conn.close()


def match_id_value(match):
    return match.get("id") or match.get("internal_match_id") or match.get("match_id")


def match_team_keys(match, side):
    values = [
        match.get(f"{side}_team_id"),
        match.get(f"{side}_id"),
        match.get(f"{side}_en"),
        match.get(f"{side}_fa"),
        match.get(f"{side}_name"),
        match.get(f"{side}_team"),
        match.get(f"{side}_team_name"),
        match.get(f"{side}_team_name_en"),
        match.get(f"{side}_team_name_fa"),
    ]

    return {
        normalize_team_key(value)
        for value in values
        if value is not None and str(value).strip()
    }


def favorite_team_keys(team):
    prepared = prepare_favorite_team(team)
    values = [
        prepared.get("id"),
        prepared.get("team_id"),
        prepared.get("team_key"),
        prepared.get("team_name"),
        prepared.get("name"),
        prepared.get("name_en"),
        prepared.get("name_fa"),
        prepared.get("short_name"),
        prepared.get("fifa_code"),
    ]

    return {
        normalize_team_key(value)
        for value in values
        if value is not None and str(value).strip()
    }


def favorite_team_matches_match(team, match):
    favorite_keys = favorite_team_keys(team)

    if not favorite_keys:
        return False

    return bool(
        favorite_keys.intersection(match_team_keys(match, "home"))
        or favorite_keys.intersection(match_team_keys(match, "away"))
    )


def get_relevant_users_for_match(match):
    match_id = match_id_value(match)
    relevant_users = set()

    if match_id is None:
        return []

    competition_key, season_key, canonical_match_id = _canonical_reminder_identity(
        match_id,
        match.get("competition_key"),
        match.get("season_key"),
    )
    conn = get_connection()
    try:
        state = reminders_schema_state(conn)
        if state == "v2":
            rows = conn.execute(
                """
                SELECT telegram_id
                FROM reminders
                WHERE competition_key = ?
                  AND season_key = ?
                  AND match_id = ?
                """,
                (competition_key, season_key, canonical_match_id),
            ).fetchall()
        elif state == "legacy":
            legacy_match_id = _require_legacy_worldcup_identity(
                competition_key, season_key, canonical_match_id
            )
            rows = conn.execute(
                "SELECT telegram_id FROM reminders WHERE match_id = ?",
                (legacy_match_id,),
            ).fetchall()
        else:
            raise RuntimeError("Unsupported reminders schema")
    finally:
        conn.close()

    relevant_users.update(row[0] for row in rows)

    for telegram_id, teams in get_all_favorite_teams_from_db().items():
        if any(favorite_team_matches_match(team, match) for team in teams):
            relevant_users.add(telegram_id)

    return sorted(relevant_users)


def has_live_notification_been_sent(telegram_id, match_id, notification_type, event_key):
    ensure_live_notification_tables()
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT 1
        FROM live_notification_log
        WHERE telegram_id = ?
          AND match_id = ?
          AND notification_type = ?
          AND event_key = ?
        LIMIT 1
        """,
        (telegram_id, match_id, notification_type, event_key),
    )

    row = cursor.fetchone()
    conn.close()
    return row is not None


def mark_live_notification_sent(telegram_id, match_id, notification_type, event_key):
    ensure_live_notification_tables()
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        INSERT OR IGNORE INTO live_notification_log (
            telegram_id,
            match_id,
            notification_type,
            event_key,
            created_at
        )
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (telegram_id, match_id, notification_type, event_key),
    )

    inserted = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return inserted
