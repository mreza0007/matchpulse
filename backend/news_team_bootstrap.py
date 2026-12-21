"""Bootstrap exact favorite-team aliases from MatchPulse's canonical team API.

Runs offline from the publisher's perspective: only calls local MatchPulse API.
Does not modify the production database or grant publisher permissions.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.request import urlopen

from news_sources import fold

SCOPES = (
    ("premier_league", "2026-2027"),
    ("persian_gulf_pro_league", "1405-1406"),
    ("la_liga", "2026-2027"),
    ("serie_a", "2026-2027"),
    ("bundesliga", "2026-2027"),
    ("ligue_1", "2026-2027"),
)
REJECT = {"united", "city", "real", "رئال", "یونایتد", "استقلال", "سیتی"}
CANONICAL_ID = re.compile(r"^mp_team_[A-Za-z0-9_-]+$")


def fetch_local_json(path):
    url = "http://127.0.0.1:8000" + path
    with urlopen(url, timeout=10) as response:
        if response.status != 200:
            raise RuntimeError("Team directory unavailable")
        return json.load(response)


def build_alias_config(fetcher=fetch_local_json, scopes=SCOPES):
    aliases = defaultdict(set)
    original = {}
    errors = []
    for competition, season in scopes:
        try:
            response = fetcher(f"/competitions/{competition}/seasons/{season}/teams")
            teams = response.get("teams")
            if not isinstance(teams, list):
                raise ValueError("Invalid team directory")
        except Exception as error:
            errors.append((competition, type(error).__name__))
            continue
        for team in teams:
            if not isinstance(team, dict):
                continue
            team_id = next((candidate for candidate in
                            (team.get("team_id"), team.get("id"),
                             team.get("canonical_team_id"), team.get("internal_team_id"))
                            if isinstance(candidate, str) and CANONICAL_ID.fullmatch(candidate)), None)
            if team_id is None:
                continue
            for key in ("name_fa", "name_en", "team_name_fa", "team_name_en", "name"):
                name = team.get(key)
                if not isinstance(name, str):
                    continue
                text = fold(name)
                if (len(text) < 5 or text in REJECT or
                        len(text.split()) == 1 and len(text) < 7):
                    continue
                aliases[text].add((competition, team_id))
                original.setdefault(text, " ".join(name.split()))
    records = []
    for name in sorted(aliases):
        targets = sorted(aliases[name])
        # Ignore a name shared by multiple unrelated clubs.
        if len(targets) > 1:
            continue
        ref = "canonical_" + hashlib.sha256(name.encode()).hexdigest()[:16]
        records.append((name, original[name], ref, targets))
    records = records[:250]
    return {
        "mapping_review_reference": "canonical-team-directory-" +
             datetime.now(timezone.utc).date().isoformat(),
        "team_mappings": [
            {"publisher_id": reference, "targets": targets}
            for _, _, reference, targets in records
        ],
        "aliases": [[display, reference] for _, display, reference, _ in records]
    }, errors


def apply_to_approvals(path, config):
    approvals = Path(path)
    if not approvals.is_file():
        raise FileNotFoundError("Approval manifest not found")
    if approvals.stat().st_size > 65536:
        raise ValueError("Approval manifest exceeds maximum size")
    data = json.loads(approvals.read_text(encoding="utf-8"))
    if not isinstance(data.get("sources"), dict):
        raise ValueError("Invalid approvals")
    for source in ("varzesh3", "sky"):
        item = data["sources"].setdefault(source, {})
        for key in ("mapping_review_reference", "team_mappings", "aliases"):
            item[key] = config[key]
    from news_sources import NEWS_SOURCES
    from dataclasses import replace
    for source in NEWS_SOURCES:
        grant = data["sources"].get(source.key, {})
        if source.key in ("varzesh3", "sky"):
            override = {
                "mapping_review_reference": grant["mapping_review_reference"],
                "team_mappings": tuple(
                    __import__("news_sources").TeamMapping(
                        m["publisher_id"], tuple(tuple(t) for t in m["targets"]))
                    for m in grant["team_mappings"]),
                "aliases": tuple(tuple(a) for a in grant["aliases"])
            }
            replace(source, **override).validate()
    encoded = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    if len(encoded) > 65536:
        raise ValueError("Generated approvals exceed maximum size")
    backup = approvals.with_name(approvals.name + ".before-aliases")
    if backup.exists():
        raise FileExistsError("Existing alias backup; do not overwrite")
    import shutil
    shutil.copy2(approvals, backup)
    temp = approvals.with_name(approvals.name + ".tmp")
    with open(temp, "wb") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(encoded)
    os.replace(temp, approvals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--approvals", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    config, errors = build_alias_config()
    print("Canonical aliases:", len(config["aliases"]), "team groups:", len(config["team_mappings"]))
    real = [m for m in config["aliases"] if fold(m[0]) in {"رئال مادرید", "real madrid"}]
    print("Real Madrid candidates:", len(real))
    print("Directory errors:", errors)
    if args.apply:
        if not config["aliases"]:
            raise SystemExit("Refusing empty team mapping")
        apply_to_approvals(args.approvals, config)
        print("Alias mapping saved; previous manifest backed up.")
