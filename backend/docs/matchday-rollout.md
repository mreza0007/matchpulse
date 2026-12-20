# Matchday release

The mobile shell now includes match details, event-based stats, same-season head-to-head, team form, filters and search. Clock data requires football-wrapper PR #2. A failed daily request can retain the last successful in-memory result with a warning. A valid day without supported games stays empty. Observed events are incomplete by nature. Lineups and additional stats require verified operator entry.

## Before rollout

1. Test the wrapper and app together in staging. Keep the existing provider override. Use a disposable SQLite copy, a test bot and NOTIFICATION_DRY_RUN=true. Build the frontend with npm ci and npm run build. Serve the matching frontend and backend together. Older clients lack signed headers.
2. Back up the active SQLite file using SQLite backup, verify integrity on both files and check news_engine_v1 from the backend directory. Startup adds pulse_* tables. Do not rerun news migrations on an existing v1 schema.
3. Configure BOT_TOKEN only on the backend. Set MATCHPULSE_ORIGINS to exact comma-separated web origins if different from the default production host. Forward X-Telegram-Init-Data on personal API calls, never log it or cache private responses. Verify /user/* and /matches/insights/* reach FastAPI. Reopen Telegram after six hours to renew the signed launch data. Public schedules remain readable without Telegram.
4. Set MATCHPULSE_ADMIN_IDS to a comma-separated list of trusted Telegram IDs for reports, editorial approval and service diagnostics. ENABLE_OPERATOR_ALERTS defaults off. Keep a single scheduler process. Throttling and failure counters are process-local.
5. Check on Telegram iOS and Android in both languages. Verify normal, empty and failed days, live clock, event refresh, favorites, reminders, private rankings, settings and denied cross-user requests. Check return from background and the bottom safe area. Confirm dry-run logs before allowing real delivery.

## Notifications and news

Prediction and confirmed-lineup alerts require opt-in. Test quiet hours in Tehran time. Explicit reminders remain independent. Existing live delivery flags still apply.

All publisher candidates are disabled. Verify each endpoint, commercial permissions and expiration, explicitly review scoped team mappings and aliases, and approve summary and image rights separately. Review the mixed sports filter against actual licensed samples. Push also requires a push_reference, ENABLE_NEWS_PUSH, editorial approval of a fresh story, matching favorites and individual consent. Keep push disabled through initial ingestion and verify no backfill is queued. Check duplicate and uncertain delivery records manually before any retry. Telegram delivery and SQLite persistence cannot be atomic.

## Rollback

Disable new delivery flags, restore the previous frontend and backend pair and revert the wrapper separately if needed. Keep additive tables and user data intact. Avoid restoring an older database over new user activity. Recheck public daily data and private route protection after rollback, since earlier versions lack signed ownership checks.
