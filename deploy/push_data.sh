#!/usr/bin/env bash
# Upload the warehouse (and the question pages, data/pages/) built on this machine to the
# server, swap them in, restart the API.
#   deploy/push_data.sh root@203.0.113.5 [/opt/nba-stats/deploy]
# Run after `make etl` or `make nightly` (they write data/warehouse.duckdb).
set -euo pipefail
HOST=${1:?usage: deploy/push_data.sh user@host [remote deploy dir]}
DIR=${2:-/opt/nba-stats/deploy}
cd "$(dirname "$0")/.."
test -f data/warehouse.duckdb || { echo "no data/warehouse.duckdb: run make etl first" >&2; exit 1; }
ssh "$HOST" "mkdir -p '$DIR/data'"
rsync -z --partial --progress data/warehouse.duckdb "$HOST:$DIR/data/warehouse.duckdb.new"
if [ -f data/pages/index.json ]; then
  # small JSON files, read per request: no restart needed for them
  rsync -rz --delete data/pages/ "$HOST:$DIR/data/pages/"
else
  echo "no data/pages/index.json: question pages not uploaded (run make pages)" >&2
fi
ssh "$HOST" "cd '$DIR' && mv data/warehouse.duckdb.new data/warehouse.duckdb && docker compose restart api"
echo "warehouse deployed to $HOST"
