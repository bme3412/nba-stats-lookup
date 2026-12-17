#!/usr/bin/env bash
# Upload the warehouse built on this machine to the server, swap it in, restart the API.
#   deploy/push_data.sh root@203.0.113.5 [/opt/nba-stats/deploy]
# Run after `make etl` or `make nightly` (they write data/warehouse.duckdb).
set -euo pipefail
HOST=${1:?usage: deploy/push_data.sh user@host [remote deploy dir]}
DIR=${2:-/opt/nba-stats/deploy}
cd "$(dirname "$0")/.."
test -f data/warehouse.duckdb || { echo "no data/warehouse.duckdb: run make etl first" >&2; exit 1; }
ssh "$HOST" "mkdir -p '$DIR/data'"
rsync -z --partial --progress data/warehouse.duckdb "$HOST:$DIR/data/warehouse.duckdb.new"
ssh "$HOST" "cd '$DIR' && mv data/warehouse.duckdb.new data/warehouse.duckdb && docker compose restart api"
echo "warehouse deployed to $HOST"
