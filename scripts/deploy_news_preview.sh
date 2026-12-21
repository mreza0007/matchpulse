#!/usr/bin/env bash
# Explicitly noncommercial RSS headline/link preview only.
# Does not enable BBC, publisher images/summaries, or Telegram news pushes.
set -Eeuo pipefail
ROOT=/opt/matchpulse
BACKEND=$ROOT/backend
PY=$BACKEND/venv/bin/python
SHA="$MP_NEWS_COMMIT"
test -n "$SHA"
STAMP=$(date +%Y%m%d-%H%M%S)
TMP_DIR=$(mktemp -d /tmp/mp-news-check-XXXXXX)
TEST_DIR=$TMP_DIR/worktree
GRANTS=$TMP_DIR/news-approvals.json
PROBE=$TMP_DIR/probe.json

cleanup() {
  if [ -d "$TEST_DIR" ]; then
    git -C "$ROOT" worktree remove --force "$TEST_DIR" >/dev/null 2>&1 || true
  fi
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

if grep -Eiq '^MATCHPULSE_COMMERCIAL_MODE=(1|true|yes|on)$' "$BACKEND/.env"; then
  echo 'STOP: commercial mode; publisher link-only preview requires separate permission.'
  exit 1
fi

echo '===== 1. CODE / TEST ====='
cd "$ROOT"
git fetch origin codex/matchpulse-matchday
git worktree add --detach "$TEST_DIR" "$SHA"
cd "$TEST_DIR/backend"
PYTHONPATH=. "$PY" -m unittest -q \
  test_news_topics test_news_related_teams test_news_sport_filter \
  test_news_approvals test_news_link_only test_news_team_bootstrap \
  test_news_http_fallback

echo '===== 2. PROBE ACTUAL PUBLISHER FEEDS ====='
PYTHONPATH=. "$PY" -m news_probe > "$PROBE"
cat "$PROBE"

echo '===== 3. SELECT FRESH WORKING SOURCES ====='
PROBE="$PROBE" GRANTS="$GRANTS" "$PY" - <<'PY'
import json, os
from datetime import datetime, timedelta, timezone
now=datetime.now(timezone.utc)
probe={item['source']:item for item in json.load(open(os.environ['PROBE']))}
settings={}
for key in ('varzesh3','sky'):
    entry=probe.get(key,{})
    try:
        stamp=datetime.fromisoformat(str(entry.get('latest_published')).replace('Z','+00:00'))
        fresh=(entry.get('status')=='ok' and entry.get('articles',0)>0
               and now-timedelta(days=4)<=stamp<=now+timedelta(minutes=5))
    except (TypeError,ValueError):
        fresh=False
    settings[key]={'enabled':fresh,'link_only_noncommercial':fresh}
    print(key,'READY' if fresh else 'DISABLED: no fresh usable feed')
settings['bbc']={'enabled':False}
if not any(value['enabled'] for value in settings.values()):
    raise SystemExit('STOP: No fresh RSS source. Existing app remains untouched.')
with open(os.environ['GRANTS'],'w',encoding='utf-8') as f:
    json.dump({'sources':settings},f,ensure_ascii=False,indent=2)
PY

echo '===== 4. VERIFIED TEAM IDENTITIES ====='
PYTHONPATH=. "$PY" -m news_team_bootstrap --approvals "$GRANTS" --apply
GRANTS="$GRANTS" "$PY" - <<'PY'
import json,os
from news_sources import fold
config=json.load(open(os.environ['GRANTS']))
aliases=config['sources']['varzesh3']['aliases']
names={fold(name) for name,_ in aliases}
if not {'رئال مادرید','real madrid'} & names:
    raise SystemExit('STOP: Real Madrid canonical ID not verified; no deployment.')
print('Real Madrid canonical mapping ready')
PY

echo '===== 5. BACK UP LIVE SQLITE AND .ENV ====='
mkdir -p /root/matchpulse-backups
cp -a "$BACKEND/matchpulse.db" "/root/matchpulse-backups/matchpulse-before-news-$STAMP.db"
cp -a "$BACKEND/.env" "/root/matchpulse-backups/matchpulse-env-before-news-$STAMP"
chmod 600 "/root/matchpulse-backups/matchpulse-env-before-news-$STAMP"

echo '===== 6. TRY INGESTION BEFORE DEPLOYMENT ====='
export NEWS_APPROVALS_FILE="$GRANTS"
export NEWS_NONCOMMERCIAL_LINKS=1
export MATCHPULSE_COMMERCIAL_MODE=0
PYTHONPATH=. "$PY" - <<'PY'
from datetime import datetime,timedelta,timezone
from news_ingestion import poll_approved_sources
from news_sources import approved_sources,parse_utc
from news_store import connect
sources=approved_sources()
print('Sources:',list(sources))
result=poll_approved_sources('/opt/matchpulse/backend/matchpulse.db')
print('Ingestion:',result)
if not any(status in ('updated','unchanged') for status in result.values()):
    raise SystemExit('STOP: No source ingested; production code not touched.')
with connect('/opt/matchpulse/backend/matchpulse.db',readonly=True) as db:
    sql='SELECT published_at FROM news_articles WHERE source_key IN ('+','.join('?' for _ in sources)+')'
    rows=db.execute(sql,tuple(sources)).fetchall()
    latest=max((parse_utc(row[0]) for row in rows),default=None)
    print('Publisher articles:',len(rows),'latest:',latest)
    if not latest or latest<datetime.now(timezone.utc)-timedelta(days=4):
        raise SystemExit('STOP: No recent publisher article persisted.')
PY

echo '===== 7. ACTIVATE VERIFIED CODE ====='
cd "$ROOT"
git switch --detach "$SHA"
cd "$BACKEND/frontend"
npm run build

echo '===== 8. INSTALL FEED CONFIG ====='
mkdir -p /etc/matchpulse
if [ -f /etc/matchpulse/news-approvals.json ]; then
  cp -a /etc/matchpulse/news-approvals.json "/root/matchpulse-backups/news-approvals-$STAMP.json"
fi
install -m 644 "$GRANTS" /etc/matchpulse/news-approvals.json

"$PY" - "$BACKEND/.env" "$SHA" <<'PY'
from pathlib import Path
import sys
path=Path(sys.argv[1])
sha=sys.argv[2][:7]
lines=path.read_text().splitlines()
updates={
  'NEWS_APPROVALS_FILE':'/etc/matchpulse/news-approvals.json',
  'NEWS_NONCOMMERCIAL_LINKS':'1',
  'MATCHPULSE_COMMERCIAL_MODE':'0',
  'ENABLE_NEWS_PUSH':'false',
  'WEBAPP_URL':f'https://wc.huvezumepte.company/?v={sha}',
}
out=[]
for line in lines:
    key=line.partition('=')[0]
    if key in updates:
        out.append(f'{key}={updates.pop(key)}')
    else:
        out.append(line)
out.extend(f'{key}={value}' for key,value in updates.items())
path.write_text('\n'.join(out)+'\n')
PY

echo '===== 9. RESTART ONLY MATCHPULSE ====='
systemctl restart matchpulse.service
READY=0
for _ in $(seq 1 25); do
  if curl -fsS --max-time 5 http://127.0.0.1:8000/competitions -o /dev/null 2>/dev/null; then
    READY=1; break
  fi
  sleep 2
done
if [ "$READY" != 1 ]; then
  echo 'Backend failed readiness; check journalctl -u matchpulse.service'
  exit 1
fi

echo '===== 10. VERIFY NEWS API ====='
curl -fsS --max-time 15 http://127.0.0.1:8000/news -o "$TMP_DIR/news.json"
NEWS_FILE="$TMP_DIR/news.json" "$PY" - <<'PY'
import json,os
items=json.load(open(os.environ['NEWS_FILE'])).get('news') or []
articles=[item for item in items if item.get('origin')=='publisher']
print('Total:',len(items),'Publisher articles:',len(articles))
for article in articles[:5]:
    print(article.get('source'),'|',article.get('title_fa') or article.get('title_en'))
if not articles:
    raise SystemExit('No publisher news returned. Check the source approval configuration.')
PY
echo 'NEWS LIVE. No publisher images, article bodies, or Telegram news push enabled.'
