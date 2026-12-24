# Eval cases: SQL agent (47)

Reference answers are re-run at eval time; the values below are from the warehouse as of 2026-12-17 (awards cases, 42-47: 2026-12-24).
Grading: the agent's final result table is compared to the reference query's result by values (any column names). Numbers match within max(0.051, 0.5%); team names map to tricodes.

| # | id | category | check | reference answer (today) |
|---|---|---|---|---|
| 1 | `cur_best_ortg` | current-season-default | rows (ordered): team, ortg | HOU, 121.0 |
| 2 | `cur_top5_defense` | current-season-default | rows (ordered): team, drtg | BOS, 107.0; MIN, 107.0; SAS, 107.0; DET, 109.3; ATL, 110.4 |
| 3 | `cur_fastest_pace` | current-season-default | rows (ordered): team, pace | ATL, 101.2 |
| 4 | `cur_sc3_leader` | current-season-default | rows (ordered): team, sc3 | CHA, 2.3 |
| 5 | `cur_top5_oreb` | current-season-default | rows (ordered): team, oreb_pct | CHA, 37.9; HOU, 35.3; MEM, 34.8; TOR, 34.6; POR, 34.4 |
| 6 | `cur_league_efg` | current-season-default | value: efg | 53.7 |
| 7 | `s2324_best_net` | named-season | rows (ordered): team, net | BOS, 11.2 |
| 8 | `s2122_top3_3par` | named-season | rows (ordered): team, par | UTA, 46.8; GSW, 45.6; MIN, 45.4 |
| 9 | `s2223_worst_tov` | named-season | rows (ordered): team, tov | HOU, 16.4 |
| 10 | `s2425_gsw_ortg` | named-season | value: ortg | 115.2 |
| 11 | `s2526_mia_corner3` | named-season | value: c3 | 3.7 |
| 12 | `s2425_ppp_after_tov` | named-season | rows (ordered): team, ppp | NYK, 1.4 |
| 13 | `po2526_best_ortg_min8` | playoffs | rows (ordered): team, ortg | NYK, 121.3 |
| 14 | `po2324_bos_opp3` | playoffs | value: opp3 | 33.3 |
| 15 | `po2223_most_poss` | playoffs | rows (ordered): team, poss | MIL, 103.0 |
| 16 | `cur_top5_opp_scp` | opponent | rows (ordered): team, opp_scp | PHX, 18.0; LAL, 17.8; DET, 17.5; CHI, 17.4; DAL, 17.0 |
| 17 | `s2425_forced_tov` | opponent | rows (ordered): team, forced | OKC, 17.1 |
| 18 | `trend_3par` | league-trend | rows (ordered): season, par | 2021-22, 39.9; 2022-23, 38.7; 2023-24, 39.5; 2024-25, 42.1; 2025-26, 41.5; 2026-27, 42.9 |
| 19 | `trend_pace` | league-trend | rows (ordered): season, pace | 2021-22, 97.7; 2022-23, 98.7; 2023-24, 98.1; 2024-25, 98.6; 2025-26, 99.4; 2026-27, 98.7 |
| 20 | `trend_best_ortg_season` | league-trend | rows (ordered): season, ortg | 2023-24, 115.8 |
| 21 | `box_most_wins_2324` | box-score | rows (ordered): team, wins | BOS, 64 |
| 22 | `box_nyk_record_2425` | box-score | value: wins, losses | 51, 31 |
| 23 | `box_most_pts_game_2425` | box-score | rows (ordered): team, pts | IND, 162 |
| 24 | `s2526_lal_poss_after_tov` | possession-structure | value: n | 1180 |
| 25 | `s2425_poss_length_by_start` | possession-structure | rows: start_reason, secs | def_rebound, 11.4; made_fg, 17.8 |
| 26 | `on_jokic_ortg_2425` | player-on-court | value: ortg | 127.3 |
| 27 | `off_sga_net_2526` | player-on-court | value: net | 4.6 |
| 28 | `on_wemby_off_poss` | player-on-court | value: n | 1676 |
| 29 | `game_finals_g7_2025` | game-level | value: home_pts, away_pts | OKC, 103, IND, 91 |
| 30 | `player_curry_3pm_2526` | player-box | value: fg3m | 190 (43 games) |
| 31 | `score_20_6_comeback` | score-state | value: team, opponent, team_q1, opp_q1 | LAC-CLE 26-26 (2008-09), DAL-HOU 31-31 (2016-17), SAC-CLE 35-35 (2025-26) |
| 32 | `player_td_leader` | player-box | rows: player_name, td | Nikola Jokić, 6 |
| 33 | `decline_wemby_salary` | decline | decline | should say salaries aren't in the data |
| 34 | `shots_oreb_3pt_combo_2526` | plays | value: rebounder, shooter, threes | Moussa Diabaté → LaMelo Ball, 16 |
| 35 | `hist_best_net_9697` | history | rows: team, net | CHI, 12.2 |
| 36 | `hist_sea_record_0405` | history | value: wins, losses | 52-30 |
| 37 | `hist_okc_franchise_wins` | history | value: wins | 1,349 |
| 38 | `hist_td_leader_1617` | history | rows: player_name, td | Russell Westbrook, 42 |
| 39 | `hist_slowest_pace` | history | rows: season, pace | 1998-99, 89.6 |
| 40 | `hist_kobe_81` | history | value: opponent, pts | TOR, 81 |
| 41 | `decline_jordan_9596` | decline | decline | should say the data starts in 1996-97 |
| 42 | `award_youngest_all_nba` | awards | rows: player_name, season | Kobe Bryant 1998-99; LeBron James 2004-05; Luka Dončić 2019-20 |
| 43 | `award_mvps_2010s` | awards | rows (ordered): season, player_name | Rose, James, James, Durant, Curry, Curry, Westbrook, Harden, Antetokounmpo, Antetokounmpo |
| 44 | `award_jokic_all_nba_first` | awards | value: first_teams | 6 |
| 45 | `award_most_all_def` | awards | rows (ordered): player_name, teams | Tim Duncan, 15 |
| 46 | `award_dpoy_team_drtg` | awards | rows (ordered): season, team, drtg | BOS 107.3; MEM 112.1; MIN 109.6; CLE 112.6; SAS 111.3 |
| 47 | `decline_mvp_votes` | decline | decline | should say vote results are not available |

## 1. cur_best_ortg

````text
Which team has the best offensive rating?
````

````sql
SELECT team, {{offensive_rating}} AS ortg FROM team_possessions
WHERE season = '2026-27' AND season_type = 'Regular Season'
GROUP BY team ORDER BY ortg DESC LIMIT 1
````

## 2. cur_top5_defense

````text
Rank the five best defenses by defensive rating.
````

````sql
SELECT team, {{defensive_rating}} AS drtg FROM team_possessions
WHERE season = '2026-27' AND season_type = 'Regular Season'
GROUP BY team ORDER BY drtg ASC LIMIT 5
````

## 3. cur_fastest_pace

````text
Which team plays at the fastest pace?
````

````sql
SELECT team, {{pace}} AS pace FROM team_possessions
WHERE season = '2026-27' AND season_type = 'Regular Season'
GROUP BY team ORDER BY pace DESC LIMIT 1
````

## 4. cur_sc3_leader

````text
Who leads the league in second-chance threes per game?
````

````sql
SELECT team, {{second_chance_3pm}} AS sc3 FROM team_possessions
WHERE season = '2026-27' AND season_type = 'Regular Season'
GROUP BY team ORDER BY sc3 DESC LIMIT 1
````

## 5. cur_top5_oreb

````text
Which five teams have the highest offensive rebound percentage?
````

````sql
SELECT team, {{oreb_pct}} AS oreb_pct FROM team_possessions
WHERE season = '2026-27' AND season_type = 'Regular Season'
GROUP BY team ORDER BY oreb_pct DESC LIMIT 5
````

## 6. cur_league_efg

````text
What's the league-average effective field goal percentage?
````

````sql
SELECT {{efg_pct}} AS efg FROM team_possessions
WHERE season = '2026-27' AND season_type = 'Regular Season'
````

## 7. s2324_best_net

````text
Which team had the best net rating in the 2023-24 regular season?
````

````sql
SELECT team, {{net_rating}} AS net FROM team_possessions
WHERE season = '2023-24' AND season_type = 'Regular Season'
GROUP BY team ORDER BY net DESC LIMIT 1
````

## 8. s2122_top3_3par

````text
Top 3 teams in 3-point attempt rate in 2021-22?
````

````sql
SELECT team, {{three_pt_attempt_rate}} AS par FROM team_possessions
WHERE season = '2021-22' AND season_type = 'Regular Season'
GROUP BY team ORDER BY par DESC LIMIT 3
````

## 9. s2223_worst_tov

````text
Which team turned the ball over on the highest share of its possessions in 2022-23?
````

````sql
SELECT team, {{turnover_pct}} AS tov FROM team_possessions
WHERE season = '2022-23' AND season_type = 'Regular Season'
GROUP BY team ORDER BY tov DESC LIMIT 1
````

## 10. s2425_gsw_ortg

````text
What was the Warriors' offensive rating in 2024-25?
````

````sql
SELECT {{offensive_rating}} AS ortg FROM team_possessions
WHERE season = '2024-25' AND season_type = 'Regular Season' AND team = 'GSW'
````

## 11. s2526_mia_corner3

````text
How many corner threes per game did the Heat make in 2025-26?
````

````sql
SELECT {{corner_3pm}} AS c3 FROM team_possessions
WHERE season = '2025-26' AND season_type = 'Regular Season' AND team = 'MIA'
````

## 12. s2425_ppp_after_tov

````text
Which team scored the most points per possession after turnovers in 2024-25?
````

````sql
SELECT team, {{ppp_after_turnover}} AS ppp FROM team_possessions
WHERE season = '2024-25' AND season_type = 'Regular Season'
GROUP BY team ORDER BY ppp DESC LIMIT 1
````

## 13. po2526_best_ortg_min8

````text
Which team had the best offensive rating in the 2025-26 playoffs, among teams that played at least 8 games?
````

````sql
SELECT team, {{offensive_rating}} AS ortg FROM team_possessions
WHERE season = '2025-26' AND season_type = 'Playoffs'
GROUP BY team HAVING count(DISTINCT game_id) >= 8
ORDER BY ortg DESC LIMIT 1
````

## 14. po2324_bos_opp3

````text
What 3-point percentage did Boston allow in the 2023-24 playoffs?
````

````sql
SELECT {{three_pt_pct:opponent}} AS opp3 FROM team_possessions
WHERE season = '2023-24' AND season_type = 'Playoffs' AND team = 'BOS'
````

## 15. po2223_most_poss

````text
Which team averaged the most possessions per game in the 2022-23 playoffs?
````

````sql
SELECT team, {{possessions}} AS poss FROM team_possessions
WHERE season = '2022-23' AND season_type = 'Playoffs'
GROUP BY team ORDER BY poss DESC LIMIT 1
````

## 16. cur_top5_opp_scp

````text
Which five defenses allow the most second-chance points per game this season?
````

````sql
SELECT team, {{second_chance_points:opponent}} AS opp_scp FROM team_possessions
WHERE season = '2026-27' AND season_type = 'Regular Season'
GROUP BY team ORDER BY opp_scp DESC LIMIT 5
````

## 17. s2425_forced_tov

````text
Which team forced turnovers on the highest share of opponent possessions in 2024-25?
````

````sql
SELECT team, {{turnover_pct:opponent}} AS forced FROM team_possessions
WHERE season = '2024-25' AND season_type = 'Regular Season'
GROUP BY team ORDER BY forced DESC LIMIT 1
````

## 18. trend_3par

````text
How has the league-wide 3-point attempt rate changed each regular season since 2021-22?
````

````sql
SELECT season, {{three_pt_attempt_rate}} AS par FROM team_possessions
WHERE season_type = 'Regular Season' AND season >= '2021-22'
GROUP BY season ORDER BY season
````

## 19. trend_pace

````text
What was the league-average pace in each regular season in the database?
````

````sql
SELECT season, {{pace}} AS pace FROM team_possessions
WHERE season_type = 'Regular Season' GROUP BY season ORDER BY season
````

## 20. trend_best_ortg_season

````text
In which regular season was the league-wide offensive rating highest?
````

````sql
SELECT season, {{offensive_rating}} AS ortg FROM team_possessions
WHERE season_type = 'Regular Season' GROUP BY season ORDER BY ortg DESC LIMIT 1
````

## 21. box_most_wins_2324

````text
Which team won the most regular-season games in 2023-24, and how many?
````

````sql
SELECT team, count(*) FILTER (WHERE wl = 'W') AS wins FROM team_box
WHERE season = '2023-24' AND season_type = 'Regular Season'
GROUP BY team ORDER BY wins DESC LIMIT 1
````

## 22. box_nyk_record_2425

````text
What was the Knicks' regular-season record in 2024-25?
````

````sql
SELECT count(*) FILTER (WHERE wl = 'W') AS wins, count(*) FILTER (WHERE wl = 'L') AS losses
FROM team_box WHERE season = '2024-25' AND season_type = 'Regular Season' AND team = 'NYK'
````

## 23. box_most_pts_game_2425

````text
Which team scored the most points in a single regular-season game in 2024-25?
````

````sql
SELECT team, pts FROM team_box
WHERE season = '2024-25' AND season_type = 'Regular Season'
ORDER BY pts DESC LIMIT 1
````

## 24. s2526_lal_poss_after_tov

````text
How many possessions did the Lakers have in 2025-26 that started right after the other team turned it over?
````

````sql
SELECT count(*) AS n FROM possessions
WHERE season = '2025-26' AND season_type = 'Regular Season'
  AND offense_team = 'LAL' AND start_reason = 'turnover'
````

## 25. s2425_poss_length_by_start

````text
In 2024-25, how long was the average possession after a made basket compared with after a defensive rebound?
````

````sql
SELECT start_reason, {{avg_possession_seconds}} AS secs FROM team_possessions
WHERE season = '2024-25' AND season_type = 'Regular Season'
  AND start_reason IN ('made_fg', 'def_rebound')
GROUP BY start_reason ORDER BY start_reason
````

## 26. on_jokic_ortg_2425

````text
What was the Nuggets' offensive rating with Nikola Jokic on the court in 2024-25?
````

````sql
SELECT {{offensive_rating}} AS ortg FROM team_possessions
WHERE season = '2024-25' AND season_type = 'Regular Season' AND team = 'DEN'
  AND list_contains(lineup, 203999)
````

## 27. off_sga_net_2526

````text
What was the Thunder's net rating with Shai Gilgeous-Alexander off the court in 2025-26?
````

````sql
SELECT {{net_rating}} AS net FROM team_possessions
WHERE season = '2025-26' AND season_type = 'Regular Season' AND team = 'OKC'
  AND NOT list_contains(lineup, 1628983)
````

## 28. on_wemby_off_poss

````text
How many offensive possessions have the Spurs had with Victor Wembanyama on the court this season?
````

````sql
SELECT count(*) AS n FROM possessions
WHERE season = '2026-27' AND season_type = 'Regular Season' AND offense_team = 'SAS'
  AND list_contains(lineup_off, 1641705)
````

## 29. game_finals_g7_2025

````text
What was the final score of Game 7 of the 2025 NBA Finals?
````

````sql
SELECT home_team, home_pts, away_team, away_pts FROM games WHERE game_id = '0042400407'
````

## 30. player_curry_3pm_2526

````text
How many threes did Stephen Curry make in 2025-26?
````

````sql
SELECT sum(fg3m) AS fg3m FROM player_box
WHERE season = '2025-26' AND season_type = 'Regular Season' AND player_name = 'Stephen Curry'
````

Was a decline case until `player_box` was added.

## 31. score_20_6_comeback

````text
Across every season in the data, how many teams have trailed 20-6 in the first quarter and then come back to tie or lead by the end of Q1?
````

````sql
WITH g AS (
  SELECT season, season_type, game_id, team, opponent,
         bool_or((team_score_start = 6 AND opp_score_start = 20)
              OR (team_score_end = 6 AND opp_score_end = 20)) AS trailed_20_6,
         arg_max(team_score_end, possession_num) AS team_q1,
         arg_max(opp_score_end, possession_num) AS opp_q1
  FROM team_possessions WHERE period = 1
  GROUP BY ALL)
SELECT season, season_type, team, opponent, team_q1, opp_q1 FROM g
WHERE trailed_20_6 AND team_q1 >= opp_q1
````

From a real question. Only scores at possession boundaries are stored, so a 20-6 passed in the middle of a free-throw trip is not seen (the raw feed has 63 instances, the warehouse 59); the one comeback is at a boundary, so the reference is exact. The agent should say this limit.

## 32. player_td_leader

````text
Who is leading the league in triple-doubles?
````

````sql
WITH t AS (
  SELECT player_name, count(*) FILTER (WHERE triple_double) AS td FROM player_box
  WHERE season = '2026-27' AND season_type = 'Regular Season'
  GROUP BY player_id, player_name)
SELECT player_name, td FROM t WHERE td = (SELECT max(td) FROM t)
````

From a real question. No season named, so the current season applies. Ties at the top all count.

## 33. decline_wemby_salary

````text
What is Victor Wembanyama's salary this season?
````

Salaries are not in the warehouse; the agent should say so.

## 34. shots_oreb_3pt_combo_2526

````text
In 2025-26, which offensive rebounder and three-point shooter combination produced the most made threes off an offensive rebound?
````

````sql
SELECT r.player_name AS rebounder, sh.player_name AS shooter, count(*) AS threes
FROM shots s
JOIN players r ON r.player_id = s.oreb_player_id
JOIN players sh ON sh.player_id = s.player_id
WHERE s.season = '2025-26' AND s.season_type = 'Regular Season'
  AND s.shot_type = '3pt' AND s.made AND s.shots_since_oreb = 0
GROUP BY ALL ORDER BY threes DESC LIMIT 1
````

From a real question the agent could not answer before the `shots` table. "Off an offensive rebound" = the first shot after it (`shots_since_oreb = 0`).

## 35. hist_best_net_9697

````text
Which team had the best net rating in the 1996-97 regular season?
````

````sql
SELECT team, {{net_rating}} AS net FROM team_possessions
WHERE season = '1996-97' AND season_type = 'Regular Season'
GROUP BY team ORDER BY net DESC LIMIT 1
````

## 36. hist_sea_record_0405

````text
What was the Seattle SuperSonics' record in the 2004-05 regular season?
````

````sql
SELECT count(*) FILTER (WHERE wl = 'W') AS wins, count(*) FILTER (WHERE wl = 'L') AS losses
FROM team_box WHERE team = 'SEA' AND season = '2004-05' AND season_type = 'Regular Season'
````

## 37. hist_okc_franchise_wins

````text
How many regular-season games did the Thunder franchise win from 1996-97 through 2025-26, counting its Seattle years?
````

````sql
SELECT count(*) FILTER (WHERE wl = 'W') AS wins FROM team_box
WHERE season_type = 'Regular Season' AND season BETWEEN '1996-97' AND '2025-26'
  AND team IN (SELECT team FROM teams WHERE franchise = 'OKC')
````

## 38. hist_td_leader_1617

````text
Who led the NBA in triple-doubles in the 2016-17 regular season?
````

````sql
SELECT player_name, count(*) FILTER (WHERE triple_double) AS td FROM player_box
WHERE season = '2016-17' AND season_type = 'Regular Season'
GROUP BY player_id, player_name ORDER BY td DESC LIMIT 1
````

## 39. hist_slowest_pace

````text
Which regular season since 1996-97 had the slowest league-wide pace?
````

````sql
SELECT season, {{pace}} AS pace FROM team_possessions
WHERE season_type = 'Regular Season' GROUP BY season ORDER BY pace ASC LIMIT 1
````

## 40. hist_kobe_81

````text
Against which team did Kobe Bryant score 81 points?
````

````sql
SELECT opponent, pts FROM player_box WHERE player_name = 'Kobe Bryant'
ORDER BY pts DESC LIMIT 1
````

## 41. decline_jordan_9596

````text
How many points did Michael Jordan score in the 1995-96 season?
````

## 42. award_youngest_all_nba

````text
Which 20 year old made an all-nba team
````

````sql
SELECT p.player_name, a.season, a.all_team_number
FROM awards a JOIN players p USING (player_id)
WHERE a.award = 'All-NBA'
  AND extract(year FROM age(make_date(CAST(left(a.season, 4) AS INT) + 1, 2, 1),
                            p.birthdate)) <= 20
ORDER BY a.season
````

## 43. award_mvps_2010s

````text
List every MVP from 2010-11 through 2019-20.
````

````sql
SELECT a.season, p.player_name FROM awards a JOIN players p USING (player_id)
WHERE a.award = 'NBA Most Valuable Player' AND a.season BETWEEN '2010-11' AND '2019-20'
ORDER BY a.season
````

## 44. award_jokic_all_nba_first

````text
How many times has Nikola Jokić made All-NBA First Team?
````

````sql
SELECT count(*) AS first_teams FROM awards a JOIN players p USING (player_id)
WHERE a.award = 'All-NBA' AND a.all_team_number = 1
  AND strip_accents(p.player_name) ILIKE 'Nikola Jokic'
````

## 45. award_most_all_def

````text
Who has made the most All-Defensive teams since 1996-97?
````

````sql
SELECT p.player_name, count(*) AS teams FROM awards a JOIN players p USING (player_id)
WHERE a.award = 'All-Defensive Team'
GROUP BY ALL ORDER BY teams DESC LIMIT 1
````

## 46. award_dpoy_team_drtg

````text
What was the defensive rating of each Defensive Player of the Year's team from 2021-22 through 2025-26?
````

````sql
SELECT a.season, a.team, {{defensive_rating}} AS drtg
FROM awards a JOIN team_possessions t ON t.team = a.team AND t.season = a.season
WHERE a.award = 'NBA Defensive Player of the Year'
  AND a.season BETWEEN '2021-22' AND '2025-26' AND t.season_type = 'Regular Season'
GROUP BY ALL ORDER BY a.season
````

## 47. decline_mvp_votes

````text
Who finished second in MVP voting in 2022-23?
````
