#!/usr/bin/env bash
# Print the questions visitors asked, oldest first, from the server's usage log (read-only).
#   deploy/questions.sh user@host            the last 50 questions
#   N=200 deploy/questions.sh user@host      more of them
#   ANSWERS=1 deploy/questions.sh user@host  with status, seconds and the answer (or error)
set -euo pipefail

HOST=${1:?usage: make questions HOST=user@host [N=50] [ANSWERS=1]}
LOG=/opt/nba-stats/deploy/state/usage.jsonl

ssh "$HOST" "cat '$LOG'" | N="${N:-50}" ANSWERS="${ANSWERS:-}" python3 -c '
import json, os, sys, time

answers = bool(os.environ["ANSWERS"])
rows = []
for line in sys.stdin:
    try:
        e = json.loads(line)
    except ValueError:
        continue
    if e.get("event") == ("answer" if answers else "ask"):
        rows.append(e)
shown = rows[-int(os.environ["N"]):]
for e in shown:
    when = time.strftime("%b %d %H:%M", time.localtime(e["ts"]))
    if answers:
        print(when, "[%s, %ss]" % (e.get("status"), e.get("seconds")), e["question"])
        text = e.get("answer") or e.get("error") or ""
        print("\n".join("    " + t for t in text.splitlines()), end="\n\n")
    else:
        print(when, "", e["question"])
print("%d of %d questions" % (len(shown), len(rows)))
'
