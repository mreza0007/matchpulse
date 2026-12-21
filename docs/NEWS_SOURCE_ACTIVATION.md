# MatchPulse News: source activation

The existing news engine already supports storage, pagination, attribution, favorites and polling. Its live source candidates are **Varzesh3 (.ir)**, **Sky Sports** and **BBC Sport**.

Public RSS availability is not authorization to republish publisher metadata. BBC specifically requires a license for business use. The configuration below deliberately starts disabled and must **not** be changed to approved without a genuine review of licensing terms. Never enable summaries, images or Telegram pushes on the basis of RSS availability.

## Diagnose the source endpoints before changing production

Run from `/opt/matchpulse/backend` on VPS:

```bash
venv/bin/python -m news_probe
```

This reports HTTP status and number of usable football articles without inserting them into the SQLite database. It also checks that the RSS content format and article URLs fit the configured host allowlist. Test from VPS because external networks can produce different results.

## Production setup after publisher permission has been confirmed

* Do not edit tracked runtime files such as `backend/data/varzesh3-match-map.json`.
* Create `/etc/matchpulse/news-approvals.json` with permissions 0600. Keep commercial metadata rights references, a reviewer name and expiry in that local file; do not commit it. Point `NEWS_APPROVALS_FILE` to the path in `backend/.env`. For consistent local/server operation, use the same documented configuration on local.
* Approve sources independently, starting with one technically verified publisher. Example **schema only**, not an actual license:

```json
{
  "sources": {
    "varzesh3": {
      "enabled": false,
      "commercial_metadata_approved": false,
      "approval_reference": "",
      "reviewed_by": "",
      "approval_expires_at": "",
      "summary_approved": false,
      "image_approved": false,
      "push_reference": "",
      "mapping_review_reference": "",
      "team_mappings": [],
      "aliases": []
    },
    "sky": {"enabled": false},
    "bbc": {"enabled": false}
  }
}
```

* For favorites, retrieve the real canonical team ID from `/competitions/la_liga/seasons/2026-2027/teams`; never guess one from a publisher's internal ID. After manually verifying that exact ID, a Varzesh3 mapping may include (in `team_mappings`) `{"publisher_id":"real_madrid","targets":[["la_liga","mp_team_VERIFIED_ID"]]}` and (in `aliases`) `[["رئال مادرید","real_madrid"],["Real Madrid","real_madrid"]]`. Use the actual ID, not the example.
* Back up the production database `/opt/matchpulse/backend/matchpulse.db` before any manual ingestion. The additive `news_engine_v1` migration must already exist.
* From `/opt/matchpulse/backend`, run `venv/bin/python -m news_ingestion --db matchpulse.db`, check `/news` for newly ingested entries and `/news/favorites/{telegram_id}` inside an authenticated client. Verify that article links open their original publisher website, and that only correctly mapped favorites appear.
* Restart `matchpulse.service` only after successful manual ingestion and backend tests. The scheduler polls each approved source at its configured cadence (currently fifteen minutes).
* Keep `ENABLE_NEWS_PUSH` off and `NOTIFICATION_DRY_RUN=true`; news push has separate source permissions, editorial review and opt-in rules.

No changes to the match wrapper, Telegram tokens, database schema or existing favorites are required to install the source configuration. A source without verified commercial metadata permission remains disabled regardless of the `enabled` field.

## Optional non-commercial, headline-and-link-only feed

While publisher commercial rights are unconfirmed, an operator can explicitly opt into a restricted, non-commercial headline-and-link-only preview for **Varzesh3 and Sky Sports**. This is **not** a commercial-content license, and you must check each publisher's current rules for your actual use. The BBC feed stays excluded unless documented authorization exists. The preview forbids article summaries, publisher images and Telegram pushes.

* Add `"enabled": true, "link_only_noncommercial": true` under each reviewed Varzesh3 or Sky Sports JSON source entry.
* Set `NEWS_NONCOMMERCIAL_LINKS=1` in backend environment after checking that the app really operates noncommercially. Set `MATCHPULSE_COMMERCIAL_MODE=1` if ads/monetization are introduced: this immediately disables any unlicensed link-only source.
* Run `news_probe`, then one manual ingestion from the production backend directory with the correct existing database. A failed or unusable source will report an error rather than invent articles.
* No full articles, summaries, images, or Telegram notifications may be ingested in link-only mode.
* Existing explicit commercial metadata approvals remain separate and are not synthesized from this flag.

If publisher terms do not permit headline syndication, leave that source disabled. Do not use an arbitrary third-party RSS mirror to evade provider restrictions.

## Build a reviewed candidate team alias map

After the running backend's team endpoints are verified, you may propose mappings from its **canonical team IDs**, never from guessed provider IDs. `news_team_bootstrap` uses only the six domestic league team endpoints on localhost. Run from `backend/`:

```bash
venv/bin/python -m news_team_bootstrap --approvals /etc/matchpulse/news-approvals.json
```

It prints the number of candidate aliases and whether Real Madrid exists. Only after inspecting the result and verifying the team identities, run the same command with `--apply`; it backs up the existing approval manifest to `*.before-aliases` before writing. It does not grant license permission, change match data, or send notifications.

**Real Madrid example**: an item about "رئال مادرید" or "Real Madrid" is linked to the `la_liga` team's actual `mp_team_...` identity from the backend. An injury headline without the club name can match when the RSS description contains it, but no injury is inferred from a player's name alone.
