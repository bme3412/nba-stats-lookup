#!/usr/bin/env bash
# Daily job on the Mac: pull new current-season games, rebuild the warehouse and the question
# pages, upload to the server, then ping IndexNow.
#   deploy/nightly_publish.sh root@<server-ip>
# Run by launchd (see deploy/README.md, "Daily update"); logs to ~/Library/Logs/nba-stats-nightly.log.
set -euo pipefail
HOST=${1:?usage: deploy/nightly_publish.sh user@host}
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$(dirname "$0")/.."
echo "=== $(date '+%Y-%m-%d %H:%M:%S') nightly publish to $HOST"
make publish HOST="$HOST"
# Tell search engines the pages changed. Never fails the job.
deploy/indexnow.sh || echo "indexnow ping failed (the upload itself succeeded)"
echo "=== $(date '+%Y-%m-%d %H:%M:%S') done"
