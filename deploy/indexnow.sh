#!/usr/bin/env bash
# Tell IndexNow (Bing, and the engines that share its feed) that the site's pages changed.
#   deploy/indexnow.sh [https://beyond-the-boxscore.com]
# Sends every URL in the live sitemap. The key is the name of the 32-hex .txt file in
# web/public/ (served at /<key>.txt, which is how IndexNow checks the sender owns the site).
# Run by deploy/nightly_publish.sh after the daily upload; safe to run by hand.
set -euo pipefail
SITE=${1:-https://beyond-the-boxscore.com}
cd "$(dirname "$0")/.."
KEYFILE=$(ls web/public | grep -E '^[0-9a-f]{32}\.txt$' | head -n 1 || true)
test -n "$KEYFILE" || { echo "indexnow: no key file in web/public" >&2; exit 1; }
KEY=${KEYFILE%.txt}
HOST=${SITE#https://}
# Before the key file is deployed there is nothing to verify against: skip quietly.
curl -fsS --max-time 30 "$SITE/$KEY.txt" 2>/dev/null | grep -q "^$KEY\$" \
  || { echo "indexnow: $SITE/$KEY.txt is not live yet, nothing sent"; exit 0; }
URLS=$(curl -fsS --max-time 30 "$SITE/sitemap.xml" | grep -o '<loc>[^<]*</loc>' | sed -e 's/<loc>//' -e 's/<\/loc>//')
test -n "$URLS" || { echo "indexnow: no URLs in $SITE/sitemap.xml" >&2; exit 1; }
BODY=$(printf '%s\n' "$URLS" | python3 -c '
import json, sys
host, key = sys.argv[1], sys.argv[2]
print(json.dumps({"host": host, "key": key, "keyLocation": f"https://{host}/{key}.txt",
                  "urlList": [u.strip() for u in sys.stdin if u.strip()]}))' "$HOST" "$KEY")
CODE=$(curl -sS --max-time 30 -o /dev/null -w '%{http_code}' -X POST https://api.indexnow.org/indexnow \
  -H 'content-type: application/json; charset=utf-8' --data "$BODY")
echo "indexnow: $(printf '%s\n' "$URLS" | wc -l | tr -d ' ') URLs sent, HTTP $CODE"
case "$CODE" in 200|202) ;; *) exit 1 ;; esac
