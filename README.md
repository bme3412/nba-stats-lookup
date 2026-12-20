# Beyond the Boxscore

Ask questions about the NBA in plain English and get answers built from every possession since
1996-97.

**Live:** https://beyond-the-boxscore.com

> *"How much does the Nuggets' offensive rating drop when Jokić sits this season?"*
> *"Where did Stephen Curry and Ray Allen take their threes, and how well did each shoot from each spot?"*
> *"Which teams have come back from 15+ down in the first half to win most often?"*

Each answer comes with a chart, the result table, the exact SQL, the definition of every metric
used, and links to the NBA.com box scores it rests on. Tag a team with `@` or a player with `#` to
point at an exact team or player.

## How it works

```
NBA play-by-play ──> possession parser ──> DuckDB warehouse ──> Claude writes SQL ──> answer + chart
  (1996-97 → today)   (one row per          (possessions,        (checked by a guard,
                       possession)            shots, box scores)    run read-only)
```

### 1. The data

- **Source:** NBA play-by-play for every regular-season and playoff game since 1996-97:
  ~38,000 games, 7.3M possessions, 6.4M shots. Past seasons come from bulk archives; the current
  season is pulled nightly from NBA.com.
- **Possessions, not estimates:** a parser walks each game event by event and splits it into
  possessions: who had the ball, who was on the floor for both teams, the score, how it started
  and ended, every shot, rebound and turnover. Most stat sites *estimate* possessions from box
  totals; here they are counted.
- **Shots:** one row per field-goal attempt with location, zone, shooter, assister, and the
  offensive rebound (if any) that led to it.
- **Player and team box scores** from NBA.com, used both for answers and as the truth to check
  against.

### 2. Checking the data

Every build compares each team's points, made shots, threes and offensive rebounds, game by
game, against the official box score. **95.8–100% of games match exactly** depending on the
season, and every remaining difference is traced to the source feed (usually a stat correction
that never reached the play-by-play), never to the parser. Player shot totals are checked against
player box scores the same way.

### 3. Answering a question

1. **Claude** (Anthropic's model) reads the warehouse schema and the metric definitions.
2. It **writes a SQL query**. Named metrics such as offensive rating, pace or eFG% are never
   improvised: they come from one shared definitions file (`metrics.yaml`) and are inserted
   verbatim.
3. A **guard** checks the SQL before it runs: read-only, a single SELECT, approved tables only,
   row and time limits.
4. Claude **answers from the rows** it got back, and the UI picks a chart from the shape of the
   result: ranked bars, lines over seasons, before/after dumbbells, or a half-court shot chart.
5. With no season named, it uses the current season (regular season) and says so.

### 4. Testing the answers

A suite of 41 questions with known answers (team and player stats, lineups, comebacks, shot
locations, older eras, and a question it should decline) is run against the agent. Current
result: **41/41**.

## Stack

| Part | Tech |
|---|---|
| Data pipeline | Python, DuckDB, Parquet |
| Agent | Anthropic SDK (Claude), sqlglot for SQL checks |
| API | FastAPI, streaming answers over SSE |
| UI | Next.js, React, hand-drawn SVG charts |
| Hosting | One Hetzner server, Docker Compose, Caddy for HTTPS |

## Repository layout

```
src/etl/       download, parse play-by-play into possessions, build + validate the warehouse
src/metrics/   metric registry (metrics.yaml → SQL)
src/agent/     SQL guard, tools, the Claude tool loop, shot-chart binning
src/api/       FastAPI server, access + daily caps
web/           Next.js UI
evals/         test questions and grader
deploy/        Dockerfiles, Compose, Caddy, server runbook
```

## Running it locally

```bash
uv sync                    # Python deps
make etl                   # download and build the warehouse (long: every season since 1996-97)
export ANTHROPIC_API_KEY=...
make api                   # http://127.0.0.1:8000
make web                   # http://localhost:3000
```

`make ask Q="..."` asks from the terminal, `uv run pytest` runs the tests, `make evals` runs the
question suite. Deployment: [deploy/README.md](deploy/README.md).

## Limits

- Coverage starts in 1996-97, when NBA play-by-play begins.
- Before 2020-21 the feed has no fast-break or second-chance tags on shots.
- Because possessions are counted rather than estimated, ratings can differ slightly from
  NBA.com or Basketball-Reference.

Data from NBA.com. Not affiliated with the NBA.
