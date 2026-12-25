# NBA stats query engine

Ask NBA questions in plain English; Claude answers with SQL against a possession-level DuckDB
warehouse. Deployed on one Hetzner server (deploy/), https://beyond-the-boxscore.com. Open link
since 2026-12-17 (`ACCESS_OPEN=1`, no code), capped at 60 questions a day in total: every
question spends the owner's Anthropic key, so never run it without a cap.

Work phase by phase. Stop for the user's review at the end of each phase.

## Stack
- Python 3.11+, managed with `uv`. DuckDB + Parquet for storage.
- sqlglot for SQL validation, the Anthropic SDK for the agent.
- Later phases: FastAPI, then a Next.js UI.

## Scope
- Seasons: 1996-97 (the start of NBA play-by-play) through 2025-26, plus 2026-27 (current season).
- Season types: Regular Season and Playoffs only. Play-in games (game_id prefix `005`) and the
  NBA Cup championship game (it does not count toward regular-season stats) are excluded.

## Conventions
- **Season format:** always the string `'2025-26'` (start year, hyphen, 2-digit end year).
  Never a bare `2025`. Sources that key seasons by start year (nba_data: `2025` = 2025-26)
  are converted at load time.
- **season_type:** `'Regular Season'` or `'Playoffs'`.
- **Team abbreviations:** NBA official tricodes, uppercase:
  ATL BOS BKN CHA CHI CLE DAL DEN DET GSW HOU IND LAC LAL MEM MIA MIL MIN NOP NYK OKC ORL
  PHI PHX POR SAC SAS TOR UTA WAS. Always `BKN` (not BRK), `PHX` (not PHO), `CHA` (not CHO),
  `GSW`, `NOP`, `NYK`, `SAS`, `UTA`, `WAS`. Map any other *spelling* at load time.
- **Historical teams (decided 2026-12-17):** `team` is the tricode the team played under that
  season (SEA, VAN, NJN, CHH, NOH, NOK, ...), never rewritten to today's code. `teams.franchise`
  maps every tricode to today's franchise by NBA team id (SEA -> OKC, VAN -> MEM, NJN -> BKN,
  CHH -> CHA, NOH/NOK -> NOP); `teams.is_current` marks today's 30.
- **game_id:** 10-character string with leading zeros (`'0022400001'`), never an int.
- **Current season:** 2026-27. Queries default to it, and answers say so.

## Possession definition
A possession is a continuous stretch in which one team has the ball. It ends on:
- a made field goal (unless an and-one free throw follows: it then ends after that FT),
- the last free throw of a trip when made, or the ball changes hands after a missed one,
- a defensive rebound (player or team),
- a turnover,
- the end of the period.

An offensive rebound does **not** start a new possession. `had_off_rebound` and
`n_off_rebounds` record it, and every shot in the possession counts, including shots taken
after offensive rebounds.

`start_reason` is one of `'made_fg'`, `'made_ft'`, `'def_rebound'`, `'turnover'`,
`'period_start'`, `'other'` ('other' = held-ball jump balls, loose-ball fouls, feed resyncs).

- Technical FTs never create or end a possession: points go to the shooting team's current
  possession if it has the ball, else its next one.
- Flagrant, clear-path, transition-take and away-from-play FTs: the fouled team keeps the ball.
- Dead-ball team rebounds between free throws are ignored.
- A rebound logged after a made basket is ignored, except a player rebound labelled offensive by
  the scoring team (a putback's rebound logged late): it counts for the scoring possession.
- An offensive rebound (feed label) for a team that lost the ball at most 3 s earlier (turnover or
  opponent's rebound) was logged late: it counts for that team's just-finished possession.
- A held ball on a missed shot won by the defense, followed by a rebound the feed labels
  defensive, is a defensive rebound ending the shooting team's possession.
- `n_off_rebounds` counts player + team OREBs; `n_team_off_rebounds` is the team part.
  Box-score OREB = `n_off_rebounds - n_team_off_rebounds`.
- Time after a period's last logged event, when no further possession is logged (for example a
  team dribbling out the clock), belongs to no possession. Per-period `seconds` can sum to less
  than 720 (or 300 in overtime).
- Lineups are taken at the possession's first live action.
- Scoreboard: `off_score_start`/`def_score_start` and `off_score_end`/`def_score_end` (in
  `team_possessions`: `team_score_*`/`opp_score_*`) are the game score when the possession opens
  and closes. They are a running total of scoring actions in feed order (never the feed's
  scoreHome/scoreAway, which go stale on out-of-order live actions), so technical FTs move the
  scoreboard when shot even though their points go to a later possession. A period's last
  possession ends on the period's final score. Scores inside a possession (mid free-throw
  trip, and-one) are not stored. Checked: every period-end score matches the feed (28,253
  periods); the final score matches `games` except the 2 `source` points games.

- Shots (`shots` table) link to the possession's latest offensive rebound before them:
  `oreb_player_id` (NULL for a team rebound), `seconds_since_oreb`, `shots_since_oreb` (0 = the
  first attempt after that rebound). Heaves are not shots.

Full rules: the docstring of `src/etl/parse_possessions.py`. Keep it and this section in agreement.

## Data sources
- **Past seasons:** bulk files from github.com/shufinskiy/nba_data, downloaded once to
  `data/raw/<source>/<season>/`.
  - 2020-21 to 2025-26: `cdnnba` (cdn.nba.com play-by-play), the same format as the
    current-season feed.
  - 1996-97 to 2019-20: `nbastatsv3` (stats.nba.com PlayByPlayV3), translated to the cdn format
    by `src/etl/v3_adapter.py` so the same parser covers every season; shot zones/coordinates
    from `shotdetail` (joined on game_id + GAME_EVENT_ID = actionNumber, 100% match in
    1996-97). Calibrated on 2024-25, where both feeds exist: points/FGM/3PM/OREB match the box
    in 100% of team-games, possessions within 0.06% of the cdn parse, lineups identical on
    99.3% (offense) / 98.6% (both) of possessions. The old feed has no shot tags
    (2ndchance, fastbreak, ...): those shot columns are NULL before 2020-21.
  - Any game in the official game log that is missing from the bulk files (2025-26 playoffs:
    the bulk file stops partway through the second round) is fetched from the live cdn feed
    via nba_api and cached to `data/raw/nba_api/<season>/pbp/`. `games.pbp_source` records
    which source each game came from.
  - The 2026-27 live feed has no `area` field. `corner3m` then uses coordinates: |xLegacy| >= 220
    and yLegacy <= 92.
  - `pbpstats` (2021-22 to 2024-25 only) is a cross-check for possession counts.
  - `shotdetail` is a fallback for shot location (corner threes).
- **Current season (2026-27):** nba_api, pulled nightly. Cache every raw response to
  `data/raw/nba_api/<season>/`, sleep between requests, retry with backoff.
- **Validation truth:** official team box scores (nba_api) in the `team_box` table.
- **Shots:** the `shots` table has one row per field-goal attempt from the same play-by-play
  parse (shooter, assister, blocker, area/corner/distance, the feed's 2ndchance / fastbreak /
  fromturnover / paint tags, and the offensive rebound before it: `oreb_player_id`,
  `seconds_since_oreb`, `shots_since_oreb`, 0 = the first shot after the rebound). Each build
  checks each player's FGA/FGM/3PA/3PM per game against `player_box`
  (`shots_vs_player_box_*` in build_stats.json): makes match in every game; ±1-2 missed
  attempts differ in about 1 game in 60 (stat corrections, mostly tip attempts), and about 47
  team-games have a shot credited to a different teammate. These are `source` differences,
  accepted like the OREB ones. The 2ndchance tag agrees with the rebound link on 99.98% of
  shots.
- **Player box scores:** official per-game player lines from LeagueGameLog in player mode (one
  request per season and season type, cached like the team log) in the `player_box` table.
  `double_double`/`triple_double` are computed at load time with the standard rule (10+ in
  two/three of pts, reb, ast, stl, blk). Each build checks the players' totals against
  `team_box` for every team-game (`player_box_team_mismatches` in build_stats.json, expected
  empty): all stats must match exactly except turnovers, where the team total also includes
  team turnovers, so players <= team.
- **Awards and bio:** `src/etl/awards.py` fetches PlayerAwards and CommonPlayerInfo per player
  (every player_id in `player_box`; coaches have no CommonPlayerInfo), cached to
  `data/raw/nba_api/players/{awards,info}/<player_id>.json.gz`; first fill about 2 hours. The
  `awards` table keeps NBA seasons 1996-97 on (earlier awards would be known only for players
  who also played later), drops Olympic medals (bare-year seasons) and the feed's duplicate
  rows. `kind` = season_award / all_team / all_star / champion / monthly / weekly;
  `all_team_number` = First/Second/Third Team. `team` is matched to a team the player has a
  box-score line for that season (by full name, then nickname, then the only team), else NULL:
  All-Star rows have none, and the feed credits a few weekly honors to a team the player never
  played for (Harden's 2020-21 Nets weeks as "Milwaukee Bucks"). `players` gains birthdate,
  height_in, weight_lb, position, country, school, draft_year/round/number. Season age = age
  on February 1 of the season's end year. The nightly job fetches new players and refetches
  current players' awards when their cache is older than 7 days. No vote shares or finalists.
- **Raw file format:** nba_data files are kept as the published `.tar.xz` (read with
  `download.open_csv`); nba_api responses are cached as `.json.gz`. Never extract them in place.

## Validation policy (accepted 2026-12-17)
Possession-table team totals (points, FGM, 3PM, OREB) are checked against `team_box` per game.
The bar is **zero `parser` mismatches**. Mismatches tagged `source` (the raw feed itself
disagrees with the box) or `feed_label` (the feed tags a rebound "offensive" for the defending
team and the box inherits the tag) are accepted and not overridden. Nearly all of them are ±1
OREB: stat corrections to stats.nba.com that never reached the cdn feed. The cdn box score
agrees with the feed, which confirms this. Phase 1 baseline exact-match rates: 2021-22 95.8%,
2022-23 98.9%, 2023-24 99.0%, 2024-25 99.6%, 2025-26 99.5%. Points, FGM and 3PM are exact in all
but 2 games. Any new `parser` mismatch is a bug: fix the parser, or add an override only when
the feed is provably wrong.

**Older feed, 1996-97 to 2019-20 (accepted 2026-12-17):** the `nbastatsv3` feed sometimes logs
events out of order, so the possession logic can put an offensive rebound on the wrong side.
These are tagged `feed_order` and accepted, only for pre-2020-21 seasons and only when OREB is
the sole difference and the feed's own offensive/defensive labels (from its running counts)
match the box. Points, FGM and 3PM must still match; anything else stays `parser`.
Backfill baseline (2026-12-17): 1996-97 to 2019-20 exact-match 98.0-100% per season (2017-18
lowest, 2019-20 100%), 0 `parser` games in all 31 seasons, 79 `feed_order` games; the
metric-vs-box gaps stay under 0.1 for all 922 team-seasons. One logged game was never played
(BOS @ IND, 2013-04-16, cancelled) and is excluded.

## Data rules
- **Never hand-edit raw data.** Files under `data/raw/` are immutable once downloaded.
  Fix bad play-by-play with a file in `overrides/` (keyed by game_id and event number, with
  a note explaining why). The parser applies overrides at parse time.
- **Metrics come only from `metrics.yaml`** (Phase 2 onward). The agent, API and UI never
  invent metric formulas inline. A new metric is added to `metrics.yaml` first, with
  `sql`, `definition`, `normalize_by` and `caveat`.
- The agent's database connection is read-only. Only SELECT, only allowlisted tables.

## Metrics (Phase 2)
- `metrics.yaml` (repo root) holds every metric: `label`, `definition`, `sql`, `unit`,
  `normalize_by`, `decimals`, `caveat`. Each `sql` is ONE aggregate expression over the
  `team_possessions` view (one row per possession per team, `side` = 'offense'/'defense'),
  written with `{off}`/`{def}` placeholders, never literal side strings.
  Exception: `source: player_box` metrics (`true_shooting_pct`) aggregate the official player
  box scores (by player_id, or by team: player totals equal team_box). They have no sides, no
  `:opponent` version (the guard rejects it), must be rates, and are not in `render_query`.
- `src/metrics/registry.py`: `load_metrics()` validates (sqlglot parse, known columns, aggregate
  only, no subqueries); `render_query(names, group_by, where, perspective, normalize)` builds
  the SELECT. `perspective='opponent'` swaps sides (gives "allowed" numbers).
  `per_game` = per team-game.
- Answers must use metric `sql` verbatim (via the registry), and show `definition` and `caveat`.
- `make metrics` writes reports/metrics_league.csv and metrics_vs_box.csv (team-season gaps vs
  official box for points/eFG/3P%/3PA rate/FT rate, which must stay under 0.1).

## Agent (Phase 3)
- `src/agent/`: `guard.py` (SQL guardrails), `tools.py` (get_schema, list_metrics, run_sql),
  `agent.py` (the Messages API tool loop), `cli.py`.
- Model `claude-opus-5-5`, effort `medium`, adaptive thinking. Server-side refusal fallback
  (`fallbacks: "default"`) and prompt caching are on. Up to 12 tool rounds.
- Guardrails: read-only DuckDB with external access off and settings locked; sqlglot allows
  only a single SELECT/WITH/UNION over the allowlisted tables (possessions, team_possessions,
  games, teams, players, team_box, player_box, shots, awards), with no table functions or file paths; automatic
  LIMIT 200; 20-second timeout via `interrupt()`.
- Metric macros in run_sql (`{{offensive_rating}}`, `{{points:opponent:per_game}}`, ...) expand to
  metrics.yaml SQL verbatim. The answer lists the definitions and caveats of the macros its
  final query used.
- Defaults: no season means the current season, no season type means Regular Season, and
  the answer says so. If the final query has no season filter, the answer gets a note.
- Answer = text + rows of the LAST successful run_sql with purpose 'answer' + its SQL + metric
  definitions + sources (`Answer.to_dict()` is the JSON contract for the Phase 5 API).
- Shot charts: `run_sql` purpose 'shot_chart' returns one row per shot (x, y = shots.x_legacy /
  y_legacy, made, optional series; up to 25,000 rows). `src/agent/shotchart.py` bins them into
  hexagons and zones computed from coordinates (restricted area, paint, mid-range, corner 3,
  above the break 3); the model gets only the zone summary, `Answer.to_dict()["shot_chart"]`
  carries the bins, and the UI draws a half court per series (`web/src/app/shotchart.tsx`).
  Shots past half court, and near-rim "threes" (missing-location placeholders), are excluded.
- Sources: `run_sql` takes `purpose` ('answer' | 'sources' | 'shot_chart'). A 'sources' query lists the games
  an answer rests on (game_id column) and is never the answer table. Every game_id returned by
  a successful query is cited (first 25 listed, `sources.total` counts all) with an NBA.com link:
  `/box-score` when the answer query reads only box-score tables, `/play-by-play` when it reads
  possessions/team_possessions (those numbers are not on a box score).

## Evals (Phase 4)
- `evals/cases.yaml` (47 cases; readable copy `evals/cases.md`), `evals/grade.py` (compares the
  agent's final table / text to the re-run reference query), `evals/run.py` (`make evals`,
  `ONLY="id id"` for a subset; one agent run per case, costs API calls). Results go to
  `evals/results/<timestamp>.json`.
- Baseline 2026-12-17: 33/33 (median 8.5 s per question, 0 rejected queries). After the
  1996-97 backfill: 41/41, including 6 older-era cases and a pre-1996-97 decline. Most cases
  are synthetic; add real questions, especially ones the agent got wrong.

## API and UI (Phase 5)
- `src/api/server.py` (FastAPI, 127.0.0.1:8000 only, no auth): `GET /api/meta`, `POST /api/ask`,
  `POST /api/ask/stream` (SSE: `session`, `step`, `answer`, `error`), `POST /api/session/reset`.
  One `Agent` per session id (in memory, 6 h TTL, max 50), so follow-ups keep context.
- Tagging: `@` tags a team, `#` tags a player. `GET /api/entities?q=&kind=team|player` (all 30
  teams for a bare `@`; up to 12 players, accent-insensitive, current players first) feeds the
  picker in `web/src/app/composer.tsx`. Tags go to `/api/ask*` as `mentions` and
  `Agent.ask(mentions=...)` appends them to the question as exact tricodes / player_ids.
- `Agent.ask(q, on_event=...)` emits progress labels.
- `web/` (Next.js 16, App Router), titled "Beyond the Boxscore" (`SITE_NAME` in `src/app/site.ts`;
  one name everywhere, matching the domain, decided 2026-12-20): one client page (`src/app/desk.tsx`) that calls the API directly
  (`NEXT_PUBLIC_API_URL`, default http://127.0.0.1:8000; CORS allows localhost:3000). It shows the
  answer, a chart picked from the result table's shape (`src/app/chart.tsx`: ranked horizontal
  bars by default; a line for seasons in order; a dumbbell when two columns measure the same
  thing, such as this season vs last or on vs off), the table, metric definitions and caveats,
  and the SQL. `/how-it-works` is a short writeup of the data, what happens when you ask, how the numbers
  are checked, and the limits.
  This Next.js version differs from older ones: read `web/node_modules/next/dist/docs/` first.

## Question pages and SEO (Phase 6)
- `pages.yaml` (repo root): one entry per indexable page at `/q/<slug>`: a question, a fixed
  query, and an answer-sentence template. 18 league-wide pages plus one on/off page per team
  (`for_each: team`), all for the current regular season, on things box scores can't show
  (comebacks, on/off, lineups, shots after offensive rebounds, possession-based ratings).
- `make pages` (`src/pages/build.py`) runs every query through the agent's guard (same
  allowlist; rates come from metric macros, never inline formulas) and writes
  `data/pages/<slug>.json` + `index.json`. No Claude calls. `make publish` runs it after the
  nightly build and `deploy/push_data.sh` uploads `data/pages/`.
- Answer sentences must stand alone (number, season, "through" date) and use no pronouns for
  players. Count stats need `answer_tied`. Sample minimums are shares of the team's
  possessions, not fixed counts, so they hold all season.
- API: `GET /api/pages`, `GET /api/pages/{slug}` read those files (`NBA_PAGES_DIR`); they need
  no access code and are not counted against the caps.
- Web: `src/app/pages-data.ts` reads them server-side from `API_INTERNAL_URL` (`http://api:8000`
  in deploy/, localhost:8000 locally) with `use cache` (refresh 15 min; 1 min after a miss).
  `q/[slug]/page.tsx` is fully static HTML (`ensureStatic = 'navigation'`: no streamed holes,
  so crawlers without JavaScript get the answer and table), with FAQPage + Dataset +
  BreadcrumbList JSON-LD. `/q` lists all pages; the start screen links them ("Answered daily").
  `/?q=...` fills the composer without sending.
- The Docker build has no API: pages render on first request, and `/`, `/q`, `sitemap.xml` and
  `llms.txt` fill in a minute or two after a web deploy.
- `sitemap.ts` lists the pages from the API; `robots.ts` names the AI crawlers (allowed
  everywhere but `/api/`); `/llms.txt` lists every page with its current answer and all
  metric definitions.
- IndexNow: `deploy/indexnow.sh` sends the live sitemap's URLs after the daily upload (key =
  the 32-hex `.txt` in `web/public/`; it sends nothing until that file is live).
- Not built yet: shareable links for visitors' own answers (noindex), per-page social cards.

## Deployment (deploy/)
- One Hetzner server, Docker Compose: Caddy (HTTPS, `/api/*` to the API unbuffered for SSE,
  the rest to the UI), `api` (deploy/Dockerfile.api), `web` (Next.js standalone build,
  deploy/Dockerfile.web). No domain yet: `SITE_ADDRESS=<ip-with-dashes>.sslip.io`.
- Access (`src/api/access.py`): `ACCESS_CODES` (name:code pairs) gates every endpoint except
  `/api/health`; caps per code (`DAILY_LIMIT_PER_CODE`) and per day overall
  (`DAILY_LIMIT_TOTAL`, US Eastern days), counted before the agent runs; `USAGE_LOG` keeps the
  counts across restarts, and gets an `answer` line per question when the agent finishes (answer
  text, final SQL, status, seconds, token usage; `server.log_answer`). `ACCESS_OPEN=1`: no code, caps still on (counted as "public"); the
  live server runs this way with both caps at 60. No codes and not open (local): no gate, no caps.
- Data is built on the Mac (stats.nba.com may block cloud servers) and uploaded with
  `make deploy-data HOST=...` / `make publish HOST=...` (nightly + upload); the API restarts
  to pick it up. Runbook: deploy/README.md. Secrets live only in deploy/.env on the server.
- Daily data: launchd agent `com.beyond-the-boxscore.nightly` on the Mac runs
  `deploy/nightly_publish.sh` (`make publish`) at 08:00; log `~/Library/Logs/nba-stats-nightly.log`.
- Analytics: Cloudflare Web Analytics beacon in `web/src/app/layout.tsx`, only when
  `CF_BEACON_TOKEN` is set in deploy/.env (a build arg of the web image). No cookies, no CSP to update.
- PostHog (`web/src/app/analytics.ts`, started by `web/src/instrumentation-client.ts`), only when
  `POSTHOG_KEY` is set in deploy/.env (build arg). Cookieless; page views plus `question_asked`,
  `answer_shown`, `answer_failed`, `limit_reached`. Never send question or answer text to it.

## Layout
- `src/etl/`: `download.py` (nba_data bulk), `nba_api_client.py` (cached/paced nba_api),
  `parse_possessions.py` (the possession state machine), `load.py` (Parquet + warehouse +
  validation), `awards.py` (awards + player bio), `nightly.py`
- `overrides/<game_id>.yaml`: `note:` plus `actions:` ops (`delete`, `set`, `insert_after`) keyed
  by feed `actionNumber`; applied in `load.apply_overrides`
- `src/pages/build.py` + `pages.yaml`: the question pages (`/q/<slug>`)
- `src/db/schema.sql`: warehouse DDL
- `data/raw/`, `data/parquet/`, `data/warehouse.duckdb`: data (git-ignored)
- `overrides/`: manual play-by-play fixes
- `reports/`: `validation_<season>.csv` (mismatched games only, with a `cause` column:
  `source` = the raw feed itself disagrees with the box, `parser` = our bug, `no_pbp`),
  `validation_summary.csv`, `build_stats.json`
- `tests/`: pytest, including hand-checked games

## Commands
- `make etl`: download (if missing) and build all seasons. The warehouse is built into a new
  file and swapped in, so a running API does not block it; restart the API afterwards.
  `possessions` and `shots` have no PRIMARY KEY (the index was ~40% of the file; ~475 MB
  without it): `build_warehouse` checks their keys are unique instead.
- `make nightly`: pull new current-season games and rebuild 2026-27
- `make awards`: fill the awards/bio cache for every player (then rebuild the warehouse)
- `make pages`: rebuild the question pages into `data/pages/`
- `make api` + `make web`: run the backend and the UI (http://localhost:3000)
- `make ask Q="..."` (or `make ask` for interactive; follow-ups keep context)
- `make questions HOST=...`: questions visitors asked on the live site (`ANSWERS=1` adds answers)
- `uv run pytest`
