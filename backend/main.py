"""
FastAPI Backend for The Elemental League
Serves fantasy football data from SQLite database
"""

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional, List
import sqlite3
from pathlib import Path
from contextlib import contextmanager
from pydantic import BaseModel
import os
import re
from google import genai
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Database path
DB_PATH = Path(__file__).parent.parent / "data" / "espn_fantasy.db"

app = FastAPI(
    title="The Elemental League API",
    description="Fantasy Football History API",
    version="1.0.0"
)

# CORS for frontend.
# In production on Cloud Run the backend is private and called server-to-server
# by the SvelteKit proxy, so CORS is effectively unused. We still configure it
# so direct local dev (http://localhost:5173) keeps working, and expose an
# env-driven override for anyone who wants to whitelist additional origins.
_default_origins = [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://localhost:3000",
]
_extra_origins = [
    o.strip()
    for o in os.getenv("ALLOWED_ORIGINS", "").split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_default_origins + _extra_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz")
def healthz():
    """Lightweight liveness probe for Cloud Run."""
    return {"status": "ok"}

# ============================================
# Database utilities
# ============================================

@contextmanager
def get_db():
    """Context manager for database connections"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()

def rows_to_dicts(rows) -> List[dict]:
    """Convert sqlite3.Row objects to dictionaries"""
    return [dict(row) for row in rows]

# ============================================
# Pydantic Models
# ============================================

class Team(BaseModel):
    team_name: str
    owner: str
    rank: Optional[int] = None
    wins: int
    losses: int
    ties: int = 0
    points_for: float
    points_against: float
    season_year: int

class Champion(BaseModel):
    year: int
    team: str
    owner: str
    record: str
    points_for: float

class Matchup(BaseModel):
    week: int
    home_team: str
    home_score: float
    away_team: str
    away_score: float
    bracket_type: Optional[str] = None

class Manager(BaseModel):
    name: str
    all_time_record: str
    total_wins: int
    total_losses: int
    championships: int
    playoff_appearances: int
    avg_points_for: float
    seasons_played: int

class DraftPick(BaseModel):
    round: int
    pick: int
    overall_pick: int
    team: str
    player_name: str
    position: str

class Record(BaseModel):
    category: str
    value: str
    holder: str
    year: int

# ============================================
# API Endpoints
# ============================================

@app.get("/api/health")
def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "database": str(DB_PATH)}

@app.get("/api/seasons")
def get_seasons():
    """Get list of available seasons"""
    with get_db() as conn:
        cursor = conn.execute("SELECT DISTINCT season_year FROM teams ORDER BY season_year DESC")
        seasons = [row[0] for row in cursor.fetchall()]
    return {"seasons": seasons}

@app.get("/api/teams")
def get_teams(year: int = Query(..., description="Season year")):
    """Get team standings for a season"""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT team_name, owner, rank, wins, losses, ties, points_for, points_against, season_year
            FROM teams 
            WHERE season_year = ?
            ORDER BY rank ASC
        """, (year,))
        teams = rows_to_dicts(cursor.fetchall())
    return {"year": year, "teams": teams}

@app.get("/api/champions")
def get_champions():
    """Get all champions by year with avg points and playoff stats"""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT season_year, team_name, owner, wins, losses, points_for
            FROM teams 
            WHERE rank = 1
            ORDER BY season_year DESC
        """)
        rows = cursor.fetchall()
    
    champions = []
    for row in rows:
        year = row["season_year"]
        team = row["team_name"]
        
        # Calculate true avg points from all matchups (both home and away)
        with get_db() as conn:
            cursor = conn.execute("""
                SELECT 
                    SUM(score) as total_points,
                    COUNT(*) as games_played
                FROM (
                    SELECT home_score as score FROM matchups 
                    WHERE season_year = ? AND home_team = ?
                    UNION ALL
                    SELECT away_score as score FROM matchups 
                    WHERE season_year = ? AND away_team = ?
                )
            """, (year, team, year, team))
            stats = cursor.fetchone()
            
            if stats["games_played"] and stats["games_played"] > 0:
                avg_points = round(stats["total_points"] / stats["games_played"], 2)
            else:
                avg_points = 0
            
            # Calculate avg playoff points (Championship bracket only)
            cursor = conn.execute("""
                SELECT 
                    SUM(score) as total_points,
                    COUNT(*) as games_played
                FROM (
                    SELECT home_score as score FROM matchups 
                    WHERE season_year = ? AND home_team = ? AND bracket_type = 'Championship'
                    UNION ALL
                    SELECT away_score as score FROM matchups 
                    WHERE season_year = ? AND away_team = ? AND bracket_type = 'Championship'
                )
            """, (year, team, year, team))
            playoff_stats = cursor.fetchone()
            
            if playoff_stats["games_played"] and playoff_stats["games_played"] > 0:
                avg_playoff_points = round(playoff_stats["total_points"] / playoff_stats["games_played"], 2)
            else:
                avg_playoff_points = None
        
        champions.append({
            "year": year,
            "team": team,
            "owner": row["owner"],
            "record": f"{row['wins']}-{row['losses']}",
            "points_for": row["points_for"],
            "avg_points": avg_points,
            "avg_playoff_points": avg_playoff_points
        })
    return {"champions": champions}


@app.get("/api/playoff-bracket/{year}")
def get_playoff_bracket(year: int):
    """Get playoff bracket matchups for a specific year, handling two-week playoffs"""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT 
                week, bracket_type, round, 
                home_team, home_score, home_total_score,
                away_team, away_score, away_total_score,
                is_two_week_playoff
            FROM matchups 
            WHERE season_year = ? AND bracket_type IS NOT NULL
            ORDER BY bracket_type, round, week, home_team
        """, (year,))
        matchups = rows_to_dicts(cursor.fetchall())
    
    # Check if this is a two-week playoff year
    is_two_week = any(m.get("is_two_week_playoff") for m in matchups)
    
    # Organize matchups by bracket type and round
    brackets = {}
    
    if is_two_week:
        # Group matchups by bracket_type, round, and team pairing
        grouped = {}
        for m in matchups:
            bracket_type = m["bracket_type"]
            round_name = m["round"] or "Unknown"
            # Create a consistent key for the matchup (sorted team names)
            teams = tuple(sorted([m["home_team"], m["away_team"]]))
            key = (bracket_type, round_name, teams)
            
            if key not in grouped:
                grouped[key] = []
            grouped[key].append(m)
        
        # Combine weeks into single matchups
        for (bracket_type, round_name, teams), weeks in grouped.items():
            if bracket_type not in brackets:
                brackets[bracket_type] = {}
            if round_name not in brackets[bracket_type]:
                brackets[bracket_type][round_name] = []
            
            # Sort weeks by week number
            weeks.sort(key=lambda x: x["week"])
            
            # Use first week to establish home/away (they might flip between weeks)
            first_week = weeks[0]
            home_team = first_week["home_team"]
            away_team = first_week["away_team"]
            
            # Calculate totals and collect week scores
            week_scores = []
            home_total = 0
            away_total = 0
            
            for w in weeks:
                # Handle potential team position swaps between weeks
                if w["home_team"] == home_team:
                    home_total += w["home_score"]
                    away_total += w["away_score"]
                    week_scores.append({
                        "week": w["week"],
                        "home_score": w["home_score"],
                        "away_score": w["away_score"]
                    })
                else:
                    # Teams swapped positions
                    home_total += w["away_score"]
                    away_total += w["home_score"]
                    week_scores.append({
                        "week": w["week"],
                        "home_score": w["away_score"],
                        "away_score": w["home_score"]
                    })
            
            # Determine winner by total score
            winner = home_team if home_total > away_total else away_team
            
            brackets[bracket_type][round_name].append({
                "is_two_week": True,
                "weeks": [w["week"] for w in weeks],
                "home_team": home_team,
                "away_team": away_team,
                "week_scores": week_scores,
                "home_total": round(home_total, 2),
                "away_total": round(away_total, 2),
                "winner": winner
            })
    else:
        # Standard single-week playoffs
        for m in matchups:
            bracket_type = m["bracket_type"]
            round_name = m["round"] or "Unknown"
            
            if bracket_type not in brackets:
                brackets[bracket_type] = {}
            if round_name not in brackets[bracket_type]:
                brackets[bracket_type][round_name] = []
            
            # Determine winner
            winner = m["home_team"] if m["home_score"] > m["away_score"] else m["away_team"]
            
            brackets[bracket_type][round_name].append({
                "is_two_week": False,
                "week": m["week"],
                "home_team": m["home_team"],
                "home_score": m["home_score"],
                "away_team": m["away_team"],
                "away_score": m["away_score"],
                "winner": winner
            })
    
    return {"year": year, "is_two_week_playoff": is_two_week, "brackets": brackets}


@app.get("/api/matchups")
def get_matchups(
    year: int = Query(..., description="Season year"),
    week: Optional[int] = Query(None, description="Week number (optional)")
):
    """Get matchups for a season, optionally filtered by week"""
    with get_db() as conn:
        if week:
            cursor = conn.execute("""
                SELECT week, home_team, home_score, away_team, away_score, bracket_type
                FROM matchups 
                WHERE season_year = ? AND week = ?
                ORDER BY matchup_id
            """, (year, week))
        else:
            cursor = conn.execute("""
                SELECT week, home_team, home_score, away_team, away_score, bracket_type
                FROM matchups 
                WHERE season_year = ?
                ORDER BY week, matchup_id
            """, (year,))
        matchups = rows_to_dicts(cursor.fetchall())
    
    # Get max week for this year
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT MAX(week) as max_week FROM matchups WHERE season_year = ?
        """, (year,))
        max_week = cursor.fetchone()["max_week"] or 0
    
    return {"year": year, "week": week, "max_week": max_week, "matchups": matchups}

@app.get("/api/managers")
def get_managers():
    """Get all manager profiles with aggregate stats"""
    with get_db() as conn:
        # Playoff cutoff: 4 teams in 2019, 6 teams in 2020+
        cursor = conn.execute("""
            SELECT 
                owner,
                SUM(wins) as total_wins,
                SUM(losses) as total_losses,
                ROUND(AVG(points_for), 1) as avg_points_for,
                COUNT(DISTINCT season_year) as seasons_played,
                SUM(CASE WHEN rank = 1 THEN 1 ELSE 0 END) as championships,
                SUM(CASE 
                    WHEN season_year = 2019 AND rank <= 4 THEN 1
                    WHEN season_year > 2019 AND rank <= 6 THEN 1
                    ELSE 0 
                END) as playoff_appearances
            FROM teams
            GROUP BY owner
            ORDER BY total_wins DESC
        """)
        rows = cursor.fetchall()
    
    managers = []
    for row in rows:
        wins = row["total_wins"]
        losses = row["total_losses"]
        managers.append({
            "name": row["owner"],
            "all_time_record": f"{wins}-{losses}",
            "total_wins": wins,
            "total_losses": losses,
            "championships": row["championships"],
            "playoff_appearances": row["playoff_appearances"],
            "avg_points_for": row["avg_points_for"],
            "seasons_played": row["seasons_played"]
        })
    return {"managers": managers}

@app.get("/api/manager/{name}")
def get_manager(name: str):
    """Get detailed stats for a specific manager"""
    with get_db() as conn:
        # Get season history
        cursor = conn.execute("""
            SELECT season_year, team_name, rank, wins, losses, points_for, points_against
            FROM teams
            WHERE owner = ?
            ORDER BY season_year DESC
        """, (name,))
        seasons = rows_to_dicts(cursor.fetchall())

        if not seasons:
            raise HTTPException(status_code=404, detail=f"Manager '{name}' not found")

        # Aggregate stats (playoff cutoff: 4 teams in 2019, 6 teams 2020+)
        total_wins = sum(s["wins"] for s in seasons)
        total_losses = sum(s["losses"] for s in seasons)
        championships = sum(1 for s in seasons if s["rank"] == 1)
        playoffs = sum(1 for s in seasons if (s["season_year"] == 2019 and s["rank"] <= 4) or (s["season_year"] > 2019 and s["rank"] <= 6))
        avg_pf = sum(s["points_for"] for s in seasons) / len(seasons)

        # Per-game averages split by regular season vs playoffs. `bracket_type`
        # is NULL/'' for regular-season rows and one of
        # 'Championship' / 'Consolation' / "Winner's Consolation" / 'Toilet Bowl'
        # for postseason rows. Playoff PPG only counts the winner's bracket
        # ('Championship'); consolation-style games are excluded entirely so
        # they don't pad either average. 2019's two-week playoff weeks are
        # stored as separate matchup rows and each counts as a game.
        cursor = conn.execute("""
            SELECT
                m.bracket_type,
                m.home_score, m.away_score,
                t1.owner AS home_owner, t2.owner AS away_owner
            FROM matchups m
            JOIN teams t1 ON m.home_team = t1.team_name AND m.season_year = t1.season_year
            JOIN teams t2 ON m.away_team = t2.team_name AND m.season_year = t2.season_year
            WHERE t1.owner = ? OR t2.owner = ?
        """, (name, name))

        reg_pts = reg_games = 0
        po_pts = po_games = 0
        for row in cursor.fetchall():
            pts = row["home_score"] if row["home_owner"] == name else row["away_score"]
            if pts is None:
                continue
            bracket = row["bracket_type"]
            if not bracket:
                reg_pts += pts
                reg_games += 1
            elif bracket == "Championship":
                po_pts += pts
                po_games += 1
            # Consolation / Winner's Consolation / Toilet Bowl are excluded.

        avg_ppg_regular = round(reg_pts / reg_games, 1) if reg_games else 0
        avg_ppg_playoff = round(po_pts / po_games, 1) if po_games else 0

    return {
        "name": name,
        "all_time_record": f"{total_wins}-{total_losses}",
        "total_wins": total_wins,
        "total_losses": total_losses,
        "championships": championships,
        "playoff_appearances": playoffs,
        "avg_points_for": round(avg_pf, 1),
        "avg_ppg_regular": avg_ppg_regular,
        "avg_ppg_playoff": avg_ppg_playoff,
        "regular_games": reg_games,
        "playoff_games": po_games,
        "seasons_played": len(seasons),
        "season_history": seasons,
    }

@app.get("/api/draft")
def get_draft(year: int = Query(..., description="Season year")):
    """Get draft picks for a season"""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT round, pick, overall_pick, team, player_name, position, nfl_team
            FROM draft_picks
            WHERE season_year = ?
            ORDER BY overall_pick
        """, (year,))
        picks = rows_to_dicts(cursor.fetchall())
    return {"year": year, "picks": picks}

@app.get("/api/records")
def get_records():
    """Get all-time records"""
    records = []
    
    with get_db() as conn:
        # Highest single game score - get all tied holders
        cursor = conn.execute("""
            WITH max_score AS (
                SELECT MAX(score) as max_val FROM (
                    SELECT home_score as score FROM matchups
                    UNION ALL
                    SELECT away_score FROM matchups
                )
            )
            SELECT DISTINCT t.owner, m.home_score as score, m.season_year
            FROM matchups m
            JOIN teams t ON m.home_team = t.team_name AND m.season_year = t.season_year
            WHERE m.home_score = (SELECT max_val FROM max_score)
            UNION
            SELECT DISTINCT t.owner, m.away_score, m.season_year
            FROM matchups m
            JOIN teams t ON m.away_team = t.team_name AND m.season_year = t.season_year
            WHERE m.away_score = (SELECT max_val FROM max_score)
        """)
        rows = cursor.fetchall()
        if rows:
            owner_years = {}
            for row in rows:
                if not row['owner']: continue
                owner = row["owner"]
                year = str(row["season_year"])
                if owner not in owner_years:
                    owner_years[owner] = []
                owner_years[owner].append(year)

            holder_year_list = []
            for owner, years in sorted(owner_years.items()):
                years_str = ", ".join(sorted(years, reverse=True))
                holder_year_list.append(f"{owner} ({years_str})")
            
            holder_str = ", ".join(holder_year_list)
            records.append({
                "category": "Highest Single Game Score",
                "value": str(rows[0]["score"]),
                "holder": holder_str,
                "year": ""
            })
        
        # Lowest single game score - get all tied holders
        cursor = conn.execute("""
            WITH min_score AS (
                SELECT MIN(score) as min_val FROM (
                    SELECT home_score as score FROM matchups WHERE home_score > 0
                    UNION ALL
                    SELECT away_score FROM matchups WHERE away_score > 0
                )
            )
            SELECT DISTINCT t.owner, m.home_score as score, m.season_year
            FROM matchups m
            JOIN teams t ON m.home_team = t.team_name AND m.season_year = t.season_year
            WHERE m.home_score = (SELECT min_val FROM min_score)
            UNION
            SELECT DISTINCT t.owner, m.away_score, m.season_year
            FROM matchups m
            JOIN teams t ON m.away_team = t.team_name AND m.season_year = t.season_year
            WHERE m.away_score = (SELECT min_val FROM min_score)
        """)
        rows = cursor.fetchall()
        if rows:
            owner_years = {}
            for row in rows:
                if not row['owner']: continue
                owner = row["owner"]
                year = str(row["season_year"])
                if owner not in owner_years:
                    owner_years[owner] = []
                owner_years[owner].append(year)

            holder_year_list = []
            for owner, years in sorted(owner_years.items()):
                years_str = ", ".join(sorted(years, reverse=True))
                holder_year_list.append(f"{owner} ({years_str})")
            
            holder_str = ", ".join(holder_year_list)
            records.append({
                "category": "Lowest Single Game Score",
                "value": str(rows[0]["score"]),
                "holder": holder_str,
                "year": ""
            })
        
        # Highest avg points per game in a season - get all tied holders
        cursor = conn.execute("""
            WITH season_ppg AS (
                SELECT owner, season_year, 
                       ROUND(points_for / (wins + losses), 2) as avg_ppg,
                       wins, losses
                FROM teams
                WHERE (wins + losses) > 0
            )
            SELECT owner, avg_ppg, season_year
            FROM season_ppg
            WHERE avg_ppg = (SELECT MAX(avg_ppg) FROM season_ppg)
        """)
        rows = cursor.fetchall()
        if rows:
            owner_years = {}
            for row in rows:
                owner = row["owner"]
                year = str(row["season_year"])
                if owner not in owner_years:
                    owner_years[owner] = []
                owner_years[owner].append(year)

            holder_year_list = []
            for owner, years in sorted(owner_years.items()):
                years_str = ", ".join(sorted(years, reverse=True))
                holder_year_list.append(f"{owner} ({years_str})")
            
            holder_str = ", ".join(holder_year_list)
            records.append({
                "category": "Highest Avg PPG (Season)",
                "value": f"{rows[0]['avg_ppg']:.2f}",
                "holder": holder_str,
                "year": ""
            })
        
        # Best regular season record - get all tied holders
        cursor = conn.execute("""
            WITH best AS (
                SELECT MAX(wins) as max_wins FROM teams
            )
            SELECT owner, wins, losses, season_year
            FROM teams
            WHERE wins = (SELECT max_wins FROM best)
            AND losses = (SELECT MIN(losses) FROM teams WHERE wins = (SELECT max_wins FROM best))
        """)
        rows = cursor.fetchall()
        if rows:
            owner_years = {}
            for row in rows:
                owner = row["owner"]
                year = str(row["season_year"])
                if owner not in owner_years:
                    owner_years[owner] = []
                owner_years[owner].append(year)

            holder_year_list = []
            for owner, years in sorted(owner_years.items()):
                years_str = ", ".join(sorted(years, reverse=True))
                holder_year_list.append(f"{owner} ({years_str})")

            holder_str = ", ".join(holder_year_list)
            records.append({
                "category": "Best Regular Season Record",
                "value": f"{rows[0]['wins']}-{rows[0]['losses']}",
                "holder": holder_str,
                "year": ""
            })
        
        # Most championships - get ALL tied owners
        cursor = conn.execute("""
            WITH champ_counts AS (
                SELECT owner, COUNT(*) as titles
                FROM teams WHERE rank = 1
                GROUP BY owner
            ),
            max_titles AS (
                SELECT MAX(titles) as max_val FROM champ_counts
            )
            SELECT owner, titles
            FROM champ_counts
            WHERE titles = (SELECT max_val FROM max_titles)
        """)
        rows = cursor.fetchall()
        if rows:
            holders = sorted([row["owner"] for row in rows])
            records.append({
                "category": "Most Championships",
                "value": str(rows[0]["titles"]),
                "holder": ", ".join(holders),
                "year": "All-Time"
            })
        
        # Most playoff appearances - get ALL tied owners (4 teams in 2019, 6 teams 2020+)
        cursor = conn.execute("""
            WITH playoff_counts AS (
                SELECT owner, SUM(CASE 
                    WHEN season_year = 2019 AND rank <= 4 THEN 1
                    WHEN season_year > 2019 AND rank <= 6 THEN 1
                    ELSE 0 
                END) as appearances
                FROM teams
                GROUP BY owner
            ),
            max_appearances AS (
                SELECT MAX(appearances) as max_val FROM playoff_counts
            )
            SELECT owner, appearances
            FROM playoff_counts
            WHERE appearances = (SELECT max_val FROM max_appearances)
        """)
        rows = cursor.fetchall()
        if rows:
            holders = sorted([row["owner"] for row in rows])
            records.append({
                "category": "Most Playoff Appearances",
                "value": str(rows[0]["appearances"]),
                "holder": ", ".join(holders),
                "year": "All-Time"
            })

        # Longest winning streak - handles ties
        cursor = conn.execute("""
            WITH winning_streaks AS (
                WITH season_games AS (
                    SELECT season_year, week, home_team AS team, home_score AS score, away_score AS opponent_score FROM matchups
                    UNION ALL
                    SELECT season_year, week, away_team AS team, away_score AS score, home_score AS opponent_score FROM matchups
                ),
                game_outcomes AS (
                    SELECT season_year, week, team, CASE WHEN score > opponent_score THEN 'W' WHEN score < opponent_score THEN 'L' ELSE 'T' END AS outcome FROM season_games
                ),
                streak_groups AS (
                    SELECT *, CASE WHEN outcome != LAG(outcome, 1, 'S') OVER (PARTITION BY season_year, team ORDER BY week) THEN 1 ELSE 0 END AS new_streak FROM game_outcomes
                ),
                streak_ids AS (
                    SELECT *, SUM(new_streak) OVER (PARTITION BY season_year, team ORDER BY week) AS streak_id FROM streak_groups
                )
                SELECT
                    t.owner,
                    s.season_year,
                    COUNT(*) AS streak_length
                FROM streak_ids s
                JOIN teams t ON s.team = t.team_name AND s.season_year = t.season_year
                WHERE s.outcome = 'W'
                GROUP BY t.owner, s.season_year, s.streak_id
            )
            SELECT owner, season_year, streak_length
            FROM winning_streaks
            WHERE streak_length = (SELECT MAX(streak_length) FROM winning_streaks)
        """)
        rows = cursor.fetchall()
        if rows:
            owner_years = {}
            for row in rows:
                owner = row["owner"]
                year = str(row["season_year"])
                if owner not in owner_years:
                    owner_years[owner] = []
                owner_years[owner].append(year)

            holder_year_list = []
            for owner, years in sorted(owner_years.items()):
                years_str = ", ".join(sorted(years, reverse=True))
                holder_year_list.append(f"{owner} ({years_str})")
            
            holder_str = ", ".join(holder_year_list)
            records.append({
                "category": "Longest Winning Streak",
                "value": f"{rows[0]['streak_length']} games",
                "holder": holder_str,
                "year": ""
            })

        # Longest losing streak - handles ties
        cursor = conn.execute("""
            WITH losing_streaks AS (
                WITH season_games AS (
                    SELECT season_year, week, home_team AS team, home_score AS score, away_score AS opponent_score FROM matchups
                    UNION ALL
                    SELECT season_year, week, away_team AS team, away_score AS score, home_score AS opponent_score FROM matchups
                ),
                game_outcomes AS (
                    SELECT season_year, week, team, CASE WHEN score > opponent_score THEN 'W' WHEN score < opponent_score THEN 'L' ELSE 'T' END AS outcome FROM season_games
                ),
                streak_groups AS (
                    SELECT *, CASE WHEN outcome != LAG(outcome, 1, 'S') OVER (PARTITION BY season_year, team ORDER BY week) THEN 1 ELSE 0 END AS new_streak FROM game_outcomes
                ),
                streak_ids AS (
                    SELECT *, SUM(new_streak) OVER (PARTITION BY season_year, team ORDER BY week) AS streak_id FROM streak_groups
                )
                SELECT
                    t.owner,
                    s.season_year,
                    COUNT(*) AS streak_length
                FROM streak_ids s
                JOIN teams t ON s.team = t.team_name AND s.season_year = t.season_year
                WHERE s.outcome = 'L'
                GROUP BY t.owner, s.season_year, s.streak_id
            )
            SELECT owner, season_year, streak_length
            FROM losing_streaks
            WHERE streak_length = (SELECT MAX(streak_length) FROM losing_streaks)
        """)
        rows = cursor.fetchall()
        if rows:
            owner_years = {}
            for row in rows:
                owner = row["owner"]
                year = str(row["season_year"])
                if owner not in owner_years:
                    owner_years[owner] = []
                owner_years[owner].append(year)

            holder_year_list = []
            for owner, years in sorted(owner_years.items()):
                years_str = ", ".join(sorted(years, reverse=True))
                holder_year_list.append(f"{owner} ({years_str})")
            
            holder_str = ", ".join(holder_year_list)
            records.append({
                "category": "Longest Losing Streak",
                "value": f"{rows[0]['streak_length']} games",
                "holder": holder_str,
                "year": ""
            })

        # Most consecutive playoff berths
        cursor = conn.execute("""
            WITH playoff_appearances AS (
                SELECT
                    season_year,
                    owner,
                    CASE
                        WHEN (season_year = 2019 AND rank <= 4) OR (season_year > 2019 AND rank <= 6) THEN 1
                        ELSE 0
                    END AS made_playoffs
                FROM teams
                ORDER BY owner, season_year
            ),
            streak_groups AS (
                SELECT
                    owner,
                    season_year,
                    made_playoffs,
                    CASE
                        WHEN made_playoffs != LAG(made_playoffs, 1, -1) OVER (PARTITION BY owner ORDER BY season_year) THEN 1
                        ELSE 0
                    END AS new_streak
                FROM playoff_appearances
            ),
            streak_ids AS (
                SELECT
                    owner,
                    season_year,
                    made_playoffs,
                    SUM(new_streak) OVER (PARTITION BY owner ORDER BY season_year) AS streak_id
                FROM streak_groups
            ),
            berth_streaks AS (
                SELECT
                    owner,
                    streak_id,
                    COUNT(*) AS streak_length
                FROM streak_ids
                WHERE made_playoffs = 1
                GROUP BY owner, streak_id
            )
            SELECT owner, streak_length
            FROM berth_streaks
            WHERE streak_length = (SELECT MAX(streak_length) FROM berth_streaks)
        """)
        rows = cursor.fetchall()
        if rows:
            holders = sorted(list(set(row["owner"] for row in rows)))
            records.append({
                "category": "Most Consecutive Playoff Berths",
                "value": f"{rows[0]['streak_length']} seasons",
                "holder": ", ".join(holders),
                "year": "All-Time"
            })

        # Longest playoff drought
        cursor = conn.execute("""
            WITH playoff_appearances AS (
                SELECT
                    season_year,
                    owner,
                    CASE
                        WHEN (season_year = 2019 AND rank <= 4) OR (season_year > 2019 AND rank <= 6) THEN 1
                        ELSE 0
                    END AS made_playoffs
                FROM teams
                ORDER BY owner, season_year
            ),
            streak_groups AS (
                SELECT
                    owner,
                    season_year,
                    made_playoffs,
                    CASE
                        WHEN made_playoffs != LAG(made_playoffs, 1, -1) OVER (PARTITION BY owner ORDER BY season_year) THEN 1
                        ELSE 0
                    END AS new_streak
                FROM playoff_appearances
            ),
            streak_ids AS (
                SELECT
                    owner,
                    season_year,
                    made_playoffs,
                    SUM(new_streak) OVER (PARTITION BY owner ORDER BY season_year) AS streak_id
                FROM streak_groups
            ),
            drought_streaks AS (
                SELECT
                    owner,
                    streak_id,
                    COUNT(*) AS streak_length
                FROM streak_ids
                WHERE made_playoffs = 0
                GROUP BY owner, streak_id
            )
            SELECT owner, streak_length
            FROM drought_streaks
            WHERE streak_length = (SELECT MAX(streak_length) FROM drought_streaks)
        """)
        rows = cursor.fetchall()
        if rows:
            holders = sorted(list(set(row["owner"] for row in rows)))
            records.append({
                "category": "Longest Playoff Drought",
                "value": f"{rows[0]['streak_length']} seasons",
                "holder": ", ".join(holders),
                "year": "All-Time"
            })
    
    return {"records": records}

@app.get("/api/head-to-head")
def get_head_to_head(manager1: str = Query(...), manager2: str = Query(...)):
    """Get head-to-head record between two managers"""
    with get_db() as conn:
        # Find all matchups between these two managers
        cursor = conn.execute("""
            SELECT 
                m.season_year, m.week, m.home_team, m.away_team, m.home_score, m.away_score,
                t1.owner as home_owner, t2.owner as away_owner
            FROM matchups m
            JOIN teams t1 ON m.home_team = t1.team_name AND m.season_year = t1.season_year
            JOIN teams t2 ON m.away_team = t2.team_name AND m.season_year = t2.season_year
            WHERE (t1.owner = ? AND t2.owner = ?) OR (t1.owner = ? AND t2.owner = ?)
            ORDER BY m.season_year DESC, m.week DESC
        """, (manager1, manager2, manager2, manager1))
        matchups = cursor.fetchall()
    
    manager1_wins = 0
    manager2_wins = 0
    games = []
    
    for m in matchups:
        home_owner = m["home_owner"]
        away_owner = m["away_owner"]
        home_score = m["home_score"]
        away_score = m["away_score"]
        
        if home_score > away_score:
            winner = home_owner
        else:
            winner = away_owner
            
        if winner == manager1:
            manager1_wins += 1
        else:
            manager2_wins += 1
            
        games.append({
            "year": m["season_year"],
            "week": m["week"],
            "home_team": m["home_team"],
            "away_team": m["away_team"],
            "home_score": home_score,
            "away_score": away_score,
            "winner": winner
        })
    
    return {
        "manager1": manager1,
        "manager2": manager2,
        "manager1_wins": manager1_wins,
        "manager2_wins": manager2_wins,
        "total_games": len(games),
        "games": games
    }

@app.get("/api/rivalries/{manager_name}")
def get_rivalries(manager_name: str):
    """Get head-to-head records against all opponents for a manager.

    Includes regular-season games (bracket_type NULL/'') plus championship
    bracket playoff games only. Consolation / Winner's Consolation / Toilet
    Bowl games are excluded so rivalry records reflect meaningful matchups.
    """
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT
                m.season_year, m.home_team, m.away_team, m.home_score, m.away_score,
                t1.owner as home_owner, t2.owner as away_owner
            FROM matchups m
            JOIN teams t1 ON m.home_team = t1.team_name AND m.season_year = t1.season_year
            JOIN teams t2 ON m.away_team = t2.team_name AND m.season_year = t2.season_year
            WHERE (t1.owner = ? OR t2.owner = ?)
              AND (m.bracket_type IS NULL OR m.bracket_type = '' OR m.bracket_type = 'Championship')
        """, (manager_name, manager_name))
        matchups = cursor.fetchall()
    
    # Calculate record against each opponent
    opponents = {}
    for m in matchups:
        home_owner = m["home_owner"]
        away_owner = m["away_owner"]
        home_score = m["home_score"]
        away_score = m["away_score"]
        
        if home_owner == manager_name:
            opponent = away_owner
            won = home_score > away_score
        else:
            opponent = home_owner
            won = away_score > home_score
        
        if opponent not in opponents:
            opponents[opponent] = {"wins": 0, "losses": 0}
        
        if won:
            opponents[opponent]["wins"] += 1
        else:
            opponents[opponent]["losses"] += 1
    
    # Convert to list and sort by total games
    rivalries = []
    for opp, record in opponents.items():
        total = record["wins"] + record["losses"]
        rivalries.append({
            "opponent": opp,
            "wins": record["wins"],
            "losses": record["losses"],
            "total_games": total,
            "win_pct": round(record["wins"] / total * 100, 1) if total > 0 else 0
        })
    
    rivalries.sort(key=lambda x: x["total_games"], reverse=True)
    
    return {"manager": manager_name, "rivalries": rivalries}


@app.get("/api/rivalries/{manager_name}/{opponent_name}/matchups")
def get_rivalry_matchups(manager_name: str, opponent_name: str):
    """All head-to-head matchups between two managers.

    Returns every game they played regardless of bracket type, with labels so
    the UI can tag each game as Regular Season / Championship / Consolation /
    Winner's Consolation / Toilet Bowl. Ordered newest first.
    """
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT
                m.season_year, m.week, m.bracket_type, m.round,
                m.home_team, m.away_team, m.home_score, m.away_score,
                t1.owner AS home_owner, t2.owner AS away_owner
            FROM matchups m
            JOIN teams t1 ON m.home_team = t1.team_name AND m.season_year = t1.season_year
            JOIN teams t2 ON m.away_team = t2.team_name AND m.season_year = t2.season_year
            WHERE ((t1.owner = ? AND t2.owner = ?) OR (t1.owner = ? AND t2.owner = ?))
            ORDER BY m.season_year DESC, m.week DESC
        """, (manager_name, opponent_name, opponent_name, manager_name))
        rows = cursor.fetchall()

    matchups = []
    for r in rows:
        home_is_manager = r["home_owner"] == manager_name
        manager_score = r["home_score"] if home_is_manager else r["away_score"]
        opponent_score = r["away_score"] if home_is_manager else r["home_score"]
        manager_team = r["home_team"] if home_is_manager else r["away_team"]
        opponent_team = r["away_team"] if home_is_manager else r["home_team"]

        if manager_score is None or opponent_score is None:
            result = "N/A"
        elif manager_score > opponent_score:
            result = "W"
        elif manager_score < opponent_score:
            result = "L"
        else:
            result = "T"

        bracket = r["bracket_type"] or ""
        if not bracket:
            game_type = "Regular Season"
        else:
            game_type = bracket  # Championship / Consolation / Winner's Consolation / Toilet Bowl

        matchups.append({
            "season_year": r["season_year"],
            "week": r["week"],
            "bracket_type": bracket or None,
            "round": r["round"],
            "game_type": game_type,
            "manager_team": manager_team,
            "opponent_team": opponent_team,
            "manager_score": manager_score,
            "opponent_score": opponent_score,
            "result": result,
        })

    return {
        "manager": manager_name,
        "opponent": opponent_name,
        "matchups": matchups,
    }


@app.get("/api/weekly-results/{manager_name}")
def get_weekly_results(manager_name: str):
    """Get weekly win/loss results for a manager across all seasons"""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT 
                m.season_year, m.week, m.home_team, m.away_team, 
                m.home_score, m.away_score,
                t1.owner as home_owner, t2.owner as away_owner
            FROM matchups m
            JOIN teams t1 ON m.home_team = t1.team_name AND m.season_year = t1.season_year
            JOIN teams t2 ON m.away_team = t2.team_name AND m.season_year = t2.season_year
            WHERE t1.owner = ? OR t2.owner = ?
            ORDER BY m.season_year DESC, m.week ASC
        """, (manager_name, manager_name))
        matchups = cursor.fetchall()
    
    results = []
    for m in matchups:
        home_owner = m["home_owner"]
        away_owner = m["away_owner"]
        home_score = m["home_score"]
        away_score = m["away_score"]
        
        if home_owner == manager_name:
            won = home_score > away_score
            score = home_score
            opponent_score = away_score
        else:
            won = away_score > home_score
            score = away_score
            opponent_score = home_score
        
        results.append({
            "season_year": m["season_year"],
            "week": m["week"],
            "result": "W" if won else "L",
            "score": score,
            "opponent_score": opponent_score
        })
    
    return {"manager": manager_name, "weekly_results": results}

@app.get("/api/luck")
def get_luck_rankings():
    """Get luck factor for all managers (expected wins vs actual wins)"""
    with get_db() as conn:
        # Get all matchups with owner info
        cursor = conn.execute("""
            SELECT 
                m.season_year, m.week, m.home_score, m.away_score,
                t1.owner as home_owner, t2.owner as away_owner
            FROM matchups m
            JOIN teams t1 ON m.home_team = t1.team_name AND m.season_year = t1.season_year
            JOIN teams t2 ON m.away_team = t2.team_name AND m.season_year = t2.season_year
        """)
        matchups = cursor.fetchall()
        
        # Get all scores for each week to calculate expected wins
        cursor2 = conn.execute("""
            SELECT 
                m.season_year, m.week, m.home_score as score, t.owner
            FROM matchups m
            JOIN teams t ON m.home_team = t.team_name AND m.season_year = t.season_year
            UNION ALL
            SELECT 
                m.season_year, m.week, m.away_score, t.owner
            FROM matchups m
            JOIN teams t ON m.away_team = t.team_name AND m.season_year = t.season_year
        """)
        all_scores = cursor2.fetchall()
    
    # Group scores by week
    weekly_scores = {}
    for s in all_scores:
        key = (s["season_year"], s["week"])
        if key not in weekly_scores:
            weekly_scores[key] = []
        weekly_scores[key].append({"owner": s["owner"], "score": s["score"]})
    
    # Calculate expected wins (how many teams each team would beat that week)
    expected_wins = {}
    actual_wins = {}
    
    for (year, week), scores in weekly_scores.items():
        scores_sorted = sorted(scores, key=lambda x: x["score"], reverse=True)
        n = len(scores_sorted)
        for i, s in enumerate(scores_sorted):
            owner = s["owner"]
            if owner not in expected_wins:
                expected_wins[owner] = 0
                actual_wins[owner] = 0
            # Expected win = (n_teams_beaten) / (n_teams - 1)
            teams_beaten = n - i - 1
            expected_wins[owner] += teams_beaten / (n - 1) if n > 1 else 0
    
    # Count actual wins
    for m in matchups:
        home_owner = m["home_owner"]
        away_owner = m["away_owner"]
        if m["home_score"] > m["away_score"]:
            if home_owner in actual_wins:
                actual_wins[home_owner] += 1
        else:
            if away_owner in actual_wins:
                actual_wins[away_owner] += 1
    
    # Calculate luck factor
    luck_rankings = []
    for owner in expected_wins:
        exp = expected_wins[owner]
        act = actual_wins.get(owner, 0)
        luck = act - exp
        luck_rankings.append({
            "owner": owner,
            "actual_wins": act,
            "expected_wins": round(exp, 1),
            "luck": round(luck, 1)
        })
    
    luck_rankings.sort(key=lambda x: x["luck"], reverse=True)
    
    return {"luck_rankings": luck_rankings}

@app.get("/api/weekly-scores")
def get_weekly_scores(year: int = Query(...), manager: Optional[str] = Query(None)):
    """Get weekly scores for a season, optionally filtered by manager"""
    with get_db() as conn:
        if manager:
            cursor = conn.execute("""
                SELECT m.week, m.home_score as score, m.home_team as team, t.owner
                FROM matchups m
                JOIN teams t ON m.home_team = t.team_name AND m.season_year = t.season_year
                WHERE m.season_year = ? AND t.owner = ?
                UNION ALL
                SELECT m.week, m.away_score, m.away_team, t.owner
                FROM matchups m
                JOIN teams t ON m.away_team = t.team_name AND m.season_year = t.season_year
                WHERE m.season_year = ? AND t.owner = ?
                ORDER BY week
            """, (year, manager, year, manager))
        else:
            cursor = conn.execute("""
                SELECT m.week, m.home_score as score, m.home_team as team, t.owner
                FROM matchups m
                JOIN teams t ON m.home_team = t.team_name AND m.season_year = t.season_year
                WHERE m.season_year = ?
                UNION ALL
                SELECT m.week, m.away_score, m.away_team, t.owner
                FROM matchups m
                JOIN teams t ON m.away_team = t.team_name AND m.season_year = t.season_year
                WHERE m.season_year = ?
                ORDER BY week, owner
            """, (year, year))
        scores = rows_to_dicts(cursor.fetchall())
    
    return {"year": year, "manager": manager, "scores": scores}

@app.get("/api/transactions")
def get_transactions(year: Optional[int] = Query(None), team: Optional[str] = Query(None)):
    """Get transactions, optionally filtered by year and/or team"""
    with get_db() as conn:
        if year and team:
            cursor = conn.execute("""
                SELECT * FROM transactions 
                WHERE season_year = ? AND team LIKE ?
                ORDER BY date DESC
            """, (year, f"%{team}%"))
        elif year:
            cursor = conn.execute("""
                SELECT * FROM transactions 
                WHERE season_year = ?
                ORDER BY date DESC
            """, (year,))
        elif team:
            cursor = conn.execute("""
                SELECT * FROM transactions 
                WHERE team LIKE ?
                ORDER BY date DESC
            """, (f"%{team}%",))
        else:
            cursor = conn.execute("""
                SELECT * FROM transactions 
                ORDER BY date DESC LIMIT 100
            """)
        transactions = rows_to_dicts(cursor.fetchall())
    
    return {"transactions": transactions}


@app.get("/api/matchup-roster")
def get_matchup_roster(
    year: int = Query(..., description="Season year"),
    week: int = Query(..., description="Week number"),
    team: str = Query(..., description="Team name")
):
    """Get roster for a specific team in a specific matchup"""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT player_name, position, nfl_team, points, projected, started
            FROM matchup_rosters
            WHERE season_year = ? AND week = ? AND team_name = ?
            ORDER BY started DESC, points DESC
        """, (year, week, team))
        
        players = rows_to_dicts(cursor.fetchall())
        
        # Separate starters and bench
        starters = [p for p in players if p.get('started')]
        bench = [p for p in players if not p.get('started')]
        
        return {
            "team": team,
            "year": year,
            "week": week,
            "starters": starters,
            "bench": bench,
            "total_points": sum(p.get('points', 0) or 0 for p in starters)
        }


@app.get("/api/player-stats/{player_name}")
def get_player_stats(player_name: str, year: Optional[int] = Query(None)):
    """Get stats for a specific player, including career and season breakdown"""
    with get_db() as conn:
        # Get season-by-season stats from player_stats table
        if year:
            cursor = conn.execute("""
                SELECT season_year, position, nfl_team, owned_by, total_points, average_points
                FROM player_stats
                WHERE player_name = ? AND season_year = ?
                ORDER BY season_year DESC
            """, (player_name, year))
        else:
            cursor = conn.execute("""
                SELECT season_year, position, nfl_team, owned_by, total_points, average_points
                FROM player_stats
                WHERE player_name = ?
                ORDER BY season_year DESC
            """, (player_name,))
        
        seasons = rows_to_dicts(cursor.fetchall())
        
        # Get detailed NFL stats from nfl_weekly_stats table
        # Use LIKE to handle name variations (e.g., "Deebo Samuel" vs "Deebo Samuel Sr.")
        cursor = conn.execute("""
            SELECT 
                season, week, opponent_team, position, headshot_url,
                completions, attempts, passing_yards, passing_tds, interceptions,
                carries, rushing_yards, rushing_tds,
                receptions, targets, receiving_yards, receiving_tds,
                fantasy_points, fantasy_points_ppr,
                fg_made, fg_att, pat_made, pat_att, fg_long,
                fg_made_0_19, fg_made_20_29, fg_made_30_39, fg_made_40_49, fg_made_50_59, fg_made_60_,
                fg_missed_0_19, fg_missed_20_29, fg_missed_30_39, fg_missed_40_49, fg_missed_50_59, fg_missed_60_
            FROM nfl_weekly_stats
            WHERE player_display_name = ? 
               OR player_name = ?
               OR player_display_name LIKE ? || ' Sr.%'
               OR player_display_name LIKE ? || ' Jr.%'
               OR player_display_name LIKE ? || ' II%'
               OR player_display_name LIKE ? || ' III%'
               OR player_display_name LIKE ? || ' IV%'
            ORDER BY season DESC, week ASC
        """, (player_name, player_name, player_name, player_name, player_name, player_name, player_name))
        nfl_weekly = rows_to_dicts(cursor.fetchall())
        
        # Get player info from first result
        headshot = nfl_weekly[0].get('headshot_url') if nfl_weekly else None
        position = nfl_weekly[0].get('position') if nfl_weekly else None
        
        # Group by season for season summaries
        season_stats = {}
        for week in nfl_weekly:
            s = week['season']
            if s not in season_stats:
                season_stats[s] = {
                    'season': s,
                    'games': 0,
                    'passing_yards': 0,
                    'passing_tds': 0,
                    'interceptions': 0,
                    'rushing_yards': 0,
                    'rushing_tds': 0,
                    'receptions': 0,
                    'receiving_yards': 0,
                    'receiving_tds': 0,
                    'fantasy_points_ppr': 0,
                    # Kicker stats
                    'fg_made': 0,
                    'fg_att': 0,
                    'pat_made': 0,
                    'pat_att': 0,
                    'fg_long': 0,
                    'weeks': []
                }
            stats = season_stats[s]
            stats['games'] += 1
            stats['passing_yards'] += week.get('passing_yards') or 0
            stats['passing_tds'] += week.get('passing_tds') or 0
            stats['interceptions'] += week.get('interceptions') or 0
            stats['rushing_yards'] += week.get('rushing_yards') or 0
            stats['rushing_tds'] += week.get('rushing_tds') or 0
            stats['receptions'] += week.get('receptions') or 0
            stats['receiving_yards'] += week.get('receiving_yards') or 0
            stats['receiving_tds'] += week.get('receiving_tds') or 0
            stats['fantasy_points_ppr'] += week.get('fantasy_points_ppr') or 0
            # Kicker accumulation
            stats['fg_made'] += week.get('fg_made') or 0
            stats['fg_att'] += week.get('fg_att') or 0
            stats['pat_made'] += week.get('pat_made') or 0
            stats['pat_att'] += week.get('pat_att') or 0
            stats['fg_long'] = max(stats['fg_long'], week.get('fg_long') or 0)
            stats['weeks'].append({
                'week': week['week'],
                'opponent': week.get('opponent_team'),
                'completions': week.get('completions'),
                'attempts': week.get('attempts'),
                'passing_yards': week.get('passing_yards'),
                'passing_tds': week.get('passing_tds'),
                'interceptions': week.get('interceptions'),
                'carries': week.get('carries'),
                'rushing_yards': week.get('rushing_yards'),
                'rushing_tds': week.get('rushing_tds'),
                'receptions': week.get('receptions'),
                'targets': week.get('targets'),
                'receiving_yards': week.get('receiving_yards'),
                'receiving_tds': week.get('receiving_tds'),
                'fantasy_points_ppr': round(week.get('fantasy_points_ppr') or 0, 1),
                # Kicker stats
                'fg_made': week.get('fg_made'),
                'fg_att': week.get('fg_att'),
                'pat_made': week.get('pat_made'),
                'pat_att': week.get('pat_att'),
                'fg_long': week.get('fg_long'),
                'fg_made_0_19': week.get('fg_made_0_19'),
                'fg_made_20_29': week.get('fg_made_20_29'),
                'fg_made_30_39': week.get('fg_made_30_39'),
                'fg_made_40_49': week.get('fg_made_40_49'),
                'fg_made_50_59': week.get('fg_made_50_59'),
                'fg_made_60_': week.get('fg_made_60_'),
                'fg_missed_0_19': week.get('fg_missed_0_19'),
                'fg_missed_20_29': week.get('fg_missed_20_29'),
                'fg_missed_30_39': week.get('fg_missed_30_39'),
                'fg_missed_40_49': week.get('fg_missed_40_49'),
                'fg_missed_50_59': week.get('fg_missed_50_59'),
                'fg_missed_60_': week.get('fg_missed_60_')
            })
        
        # Round season totals
        for s in season_stats.values():
            s['passing_yards'] = round(s['passing_yards'])
            s['rushing_yards'] = round(s['rushing_yards'])
            s['receiving_yards'] = round(s['receiving_yards'])
            s['fantasy_points_ppr'] = round(s['fantasy_points_ppr'], 1)
        
        # Calculate career totals
        career_points = sum(s['fantasy_points_ppr'] for s in season_stats.values())
        total_games = sum(s['games'] for s in season_stats.values())
        
        return {
            "player_name": player_name,
            "position": position,
            "headshot_url": headshot,
            "seasons": list(season_stats.values()),
            "career_points": round(career_points, 1),
            "career_avg": round(career_points / total_games, 1) if total_games else 0,
            "total_games": total_games,
            "seasons_played": len(season_stats)
        }


def calculate_kicker_fantasy_points(week: dict) -> float:
    """Calculate kicker fantasy points based on standard scoring"""
    points = 0.0
    # Field goals by distance
    points += (week.get('fg_made_0_19') or 0) * 3
    points += (week.get('fg_made_20_29') or 0) * 3
    points += (week.get('fg_made_30_39') or 0) * 3
    points += (week.get('fg_made_40_49') or 0) * 4
    points += (week.get('fg_made_50_59') or 0) * 5
    points += (week.get('fg_made_60_') or 0) * 5
    # Extra points
    points += (week.get('pat_made') or 0) * 1
    # Missed field goals penalty (optional, common in some leagues)
    # points -= (week.get('fg_missed') or 0) * 1
    return points


def calculate_dst_fantasy_points(week: dict) -> float:
    """Calculate D/ST fantasy points based on standard ESPN scoring"""
    points = 0.0
    # Sacks: 1 pt each
    points += (week.get('def_sacks') or 0) * 1
    # Interceptions: 2 pts each
    points += (week.get('def_interceptions') or 0) * 2
    # Fumble recoveries: 2 pts each
    points += (week.get('def_fumbles_recovered') or 0) * 2
    # Defensive TDs: 6 pts each
    points += (week.get('def_touchdowns') or 0) * 6
    # Special teams TDs: 6 pts each
    points += (week.get('special_teams_tds') or 0) * 6
    # Safeties: 2 pts each
    points += (week.get('def_safeties') or 0) * 2
    # Points allowed scoring
    pts_allowed = week.get('points_allowed') or 0
    if pts_allowed == 0:
        points += 10
    elif pts_allowed <= 6:
        points += 7
    elif pts_allowed <= 13:
        points += 4
    elif pts_allowed <= 17:
        points += 1
    elif pts_allowed <= 27:
        points += 0
    elif pts_allowed <= 34:
        points += -1
    elif pts_allowed <= 45:
        points += -3
    else:
        points += -5
    return points


# Team abbreviation to full name mapping for D/ST
TEAM_ABBR_TO_NAME = {
    'ARI': 'Arizona Cardinals', 'ATL': 'Atlanta Falcons', 'BAL': 'Baltimore Ravens',
    'BUF': 'Buffalo Bills', 'CAR': 'Carolina Panthers', 'CHI': 'Chicago Bears',
    'CIN': 'Cincinnati Bengals', 'CLE': 'Cleveland Browns', 'DAL': 'Dallas Cowboys',
    'DEN': 'Denver Broncos', 'DET': 'Detroit Lions', 'GB': 'Green Bay Packers',
    'HOU': 'Houston Texans', 'IND': 'Indianapolis Colts', 'JAX': 'Jacksonville Jaguars',
    'KC': 'Kansas City Chiefs', 'LAC': 'Los Angeles Chargers', 'LAR': 'Los Angeles Rams',
    'LV': 'Las Vegas Raiders', 'MIA': 'Miami Dolphins', 'MIN': 'Minnesota Vikings',
    'NE': 'New England Patriots', 'NO': 'New Orleans Saints', 'NYG': 'New York Giants',
    'NYJ': 'New York Jets', 'PHI': 'Philadelphia Eagles', 'PIT': 'Pittsburgh Steelers',
    'SF': 'San Francisco 49ers', 'SEA': 'Seattle Seahawks', 'TB': 'Tampa Bay Buccaneers',
    'TEN': 'Tennessee Titans', 'WAS': 'Washington Commanders'
}


def extract_team_code(player_name: str) -> Optional[str]:
    """Extract team code from D/ST player name (matches abbreviations, full names, or nicknames)"""
    name_upper = player_name.upper().strip()
    
    # Team nickname to abbreviation mapping
    TEAM_NICKNAMES = {
        'CARDINALS': 'ARI', 'FALCONS': 'ATL', 'RAVENS': 'BAL', 'BILLS': 'BUF',
        'PANTHERS': 'CAR', 'BEARS': 'CHI', 'BENGALS': 'CIN', 'BROWNS': 'CLE',
        'COWBOYS': 'DAL', 'BRONCOS': 'DEN', 'LIONS': 'DET', 'PACKERS': 'GB',
        'TEXANS': 'HOU', 'COLTS': 'IND', 'JAGUARS': 'JAX', 'CHIEFS': 'KC',
        'CHARGERS': 'LAC', 'RAMS': 'LAR', 'RAIDERS': 'LV', 'DOLPHINS': 'MIA',
        'VIKINGS': 'MIN', 'PATRIOTS': 'NE', 'SAINTS': 'NO', 'GIANTS': 'NYG',
        'JETS': 'NYJ', 'EAGLES': 'PHI', 'STEELERS': 'PIT', '49ERS': 'SF',
        'NINERS': 'SF', 'SEAHAWKS': 'SEA', 'BUCCANEERS': 'TB', 'BUCS': 'TB',
        'TITANS': 'TEN', 'COMMANDERS': 'WAS', 'WASHINGTON': 'WAS'
    }
    
    # Check nickname first (most common case for D/ST like "Eagles")
    for nickname, abbr in TEAM_NICKNAMES.items():
        if nickname in name_upper:
            return abbr
    
    # Direct abbreviation match
    for abbr in TEAM_ABBR_TO_NAME.keys():
        if abbr in name_upper:
            return abbr
    
    # Check full names
    for abbr, full_name in TEAM_ABBR_TO_NAME.items():
        if full_name.upper() in name_upper:
            return abbr
    
    return None


@app.get("/api/dst-stats/{team_identifier:path}")
def get_dst_stats(team_identifier: str, year: Optional[int] = Query(None)):
    """Get D/ST stats for a specific team"""
    team_code = extract_team_code(team_identifier)
    
    if not team_code:
        raise HTTPException(status_code=404, detail=f"Could not identify team from: {team_identifier}")
    
    with get_db() as conn:
        # Check if table exists
        cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='nfl_team_defense_stats'")
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="D/ST stats table not found in database")
        
        # Get weekly D/ST stats
        if year:
            cursor = conn.execute("""
                SELECT * FROM nfl_team_defense_stats
                WHERE team_abbr = ? AND season = ? AND season_type = 'REG'
                ORDER BY week
            """, (team_code, year))
        else:
            cursor = conn.execute("""
                SELECT * FROM nfl_team_defense_stats
                WHERE team_abbr = ? AND season_type = 'REG'
                ORDER BY season DESC, week
            """, (team_code,))
        
        weekly_stats = rows_to_dicts(cursor.fetchall())
        
        if not weekly_stats:
            raise HTTPException(status_code=404, detail=f"No stats found for {team_code} defense")
        
        # Group by season
        seasons_data = {}
        for stat in weekly_stats:
            season_year = stat['season']
            if season_year not in seasons_data:
                seasons_data[season_year] = {
                    'season': season_year,
                    'games': 0,
                    'def_sacks': 0,
                    'def_interceptions': 0,
                    'def_fumbles_recovered': 0,
                    'def_touchdowns': 0,
                    'special_teams_tds': 0,
                    'points_allowed': 0,
                    'fantasy_points_ppr': 0,
                    'weeks': []
                }
            s = seasons_data[season_year]
            s['games'] += 1
            s['def_sacks'] += stat.get('def_sacks') or 0
            s['def_interceptions'] += stat.get('def_interceptions') or 0
            s['def_fumbles_recovered'] += stat.get('def_fumbles_recovered') or 0
            s['def_touchdowns'] += stat.get('def_touchdowns') or 0
            s['special_teams_tds'] += stat.get('special_teams_tds') or 0
            s['points_allowed'] += stat.get('points_allowed') or 0
            # Calculate fantasy points for this week
            week_pts = calculate_dst_fantasy_points(stat)
            s['fantasy_points_ppr'] += week_pts
            s['weeks'].append({
                'week': stat['week'],
                'opponent': stat.get('opponent_team'),
                'def_sacks': stat.get('def_sacks') or 0,
                'def_interceptions': stat.get('def_interceptions') or 0,
                'def_fumbles_recovered': stat.get('def_fumbles_recovered') or 0,
                'def_touchdowns': stat.get('def_touchdowns') or 0,
                'special_teams_tds': stat.get('special_teams_tds') or 0,
                'points_allowed': stat.get('points_allowed') or 0,
                'fantasy_points_ppr': round(week_pts, 1)
            })
        
        # Round totals
        for s in seasons_data.values():
            s['fantasy_points_ppr'] = round(s['fantasy_points_ppr'], 1)
        
        career_points = sum(s['fantasy_points_ppr'] for s in seasons_data.values())
        total_games = sum(s['games'] for s in seasons_data.values())
        
        return {
            "player_name": f"{TEAM_ABBR_TO_NAME.get(team_code, team_code)} D/ST",
            "position": "D/ST",
            "headshot_url": None,
            "team": team_code,
            "seasons": list(seasons_data.values()),
            "career_points": round(career_points, 1),
            "career_avg": round(career_points / total_games, 1) if total_games else 0,
            "total_games": total_games,
            "seasons_played": len(seasons_data),
            "is_dst": True
        }

# ============================================
# Ask Madden - Gemini AI Integration
# ============================================

# Database schema for Gemini context. Keep this accurate to the actual SQLite
# schema in data/espn_fantasy.db - Gemini is only as good as what it sees.
DATABASE_SCHEMA = """
Database: SQLite. League: "The KMSFL" fantasy football league. Seasons: 2019-2025
(2025 is the most recent / current year).

=== TABLES ===

teams
  Final season-level standings for each team.
    season_year   INTEGER  -- 2019..2025
    team_name     TEXT     -- team nickname, can change year to year
    owner         TEXT     -- manager full name (see OWNERS below)
    rank          INTEGER  -- final regular-season + playoff rank (1 = champion)
    wins          INTEGER  -- regular-season wins
    losses        INTEGER  -- regular-season losses
    ties          INTEGER
    points_for    REAL     -- regular-season total points scored
    points_against REAL

matchups
  One row per weekly game (both regular season and playoffs).
    season_year   INTEGER
    week          INTEGER
    home_team     TEXT     -- joins to teams.team_name on same season_year
    away_team     TEXT
    home_score    REAL
    away_score    REAL
    bracket_type  TEXT     -- NULL or '' for regular season.
                           --   Postseason values:
                           --     'Championship'         = winner's bracket (real playoffs)
                           --     'Consolation'          = bottom-bracket losers
                           --     "Winner's Consolation" = teams that lost winner-bracket first round
                           --     'Toilet Bowl'          = last-place chase
    round         TEXT     -- e.g. 'Round 1', 'Round 2', 'Round 3',
                           --   'Championship', '3rd Place', '5th Place', etc.
    is_two_week_playoff BOOLEAN -- true for 2019 playoff format
  Important: 2019 playoff games are stored as TWO separate weekly rows per
  matchup. When counting "playoff games" treat each row as one game.

matchup_rosters
  Per-player contribution in a specific game.
    season_year, week, team_name, player_name, position, nfl_team,
    points REAL, projected REAL, started BOOLEAN (1 = starter, 0 = bench)

draft_picks
  Annual fantasy draft board.
    season_year, round INTEGER, pick INTEGER, overall_pick INTEGER,
    team TEXT, player_name TEXT, position TEXT, nfl_team TEXT

player_stats
  Season-aggregated fantasy points for each player.
    season_year, player_name, position, nfl_team, owned_by TEXT,
    total_points REAL, average_points REAL

nfl_weekly_stats
  Raw NFL weekly box-score data. Use only when asked about real NFL stats
  (passing yards, rushing TDs, etc.). Key columns:
    season INTEGER, week INTEGER, player_display_name TEXT, position TEXT,
    opponent_team TEXT, passing_yards, passing_tds, interceptions,
    rushing_yards, rushing_tds, receptions, targets, receiving_yards,
    receiving_tds, fantasy_points, fantasy_points_ppr,
    fg_made, fg_att, pat_made, pat_att.
  NOTE: season column is named 'season' here (not 'season_year').

=== OWNERS (use these exact strings) ===
Aditya Mishra, Atul Iyengar, George Gino, Jacob Gino, Kushagra Srivastava,
Mihir Kondapalli, Pranesh Velmurugan, Rohit Iyer, Saket Gaj, Sohan Shingade,
VED ANUMALA, Varun Datta, Vinay Subramanian.
When a user uses a nickname (e.g. "Kush", "Pranesh", "Sohan", "Atul") match it
to the corresponding full owner string via LIKE '%name%' or exact mapping.

=== PLAYOFF STRUCTURE ===
- 2019: 4-team playoff bracket
- 2020+: 6-team playoff bracket
- Championship count = count of rows where rank = 1
- Playoff appearances = rank <= 4 in 2019, rank <= 6 in 2020+
- "Playoff games" or "postseason" = matchups.bracket_type IS NOT NULL AND bracket_type != ''
- "Real playoff / winner's bracket games" = bracket_type = 'Championship'
- Championship (title) game only = bracket_type = 'Championship' AND round = 'Championship'

=== COMMON JOIN PATTERNS ===
- Matchups to owners:
    FROM matchups m
    JOIN teams t1 ON m.home_team = t1.team_name AND m.season_year = t1.season_year
    JOIN teams t2 ON m.away_team = t2.team_name AND m.season_year = t2.season_year
  then filter/group by t1.owner / t2.owner.

- Points a specific owner scored in a matchup:
    CASE WHEN t1.owner = <owner> THEN m.home_score ELSE m.away_score END

=== SQLITE DIALECT NOTES ===
- Use || for string concat (not +).
- Supports window functions (ROW_NUMBER(), RANK() OVER (...)).
- No TOP; use LIMIT n.
- Boolean comparison: 1/0 or true/false.
"""

FEW_SHOT_EXAMPLES = """
=== EXAMPLES ===

Q: Who has the most championships?
```sql
SELECT owner, COUNT(*) AS championships
FROM teams
WHERE rank = 1
GROUP BY owner
ORDER BY championships DESC;
```

Q: Average points per game in regular season by owner
```sql
SELECT t1.owner,
       ROUND(AVG(CASE WHEN t1.owner = t1.owner THEN
           CASE WHEN m.home_team = t1.team_name THEN m.home_score ELSE m.away_score END
       END), 2) AS avg_ppg,
       COUNT(*) AS games
FROM matchups m
JOIN teams t1 ON (m.home_team = t1.team_name OR m.away_team = t1.team_name)
             AND m.season_year = t1.season_year
WHERE (m.bracket_type IS NULL OR m.bracket_type = '')
GROUP BY t1.owner
ORDER BY avg_ppg DESC;
```

Q: Head-to-head record between Kush and Atul
```sql
SELECT
  SUM(CASE
        WHEN (t1.owner = 'Kushagra Srivastava' AND m.home_score > m.away_score)
          OR (t2.owner = 'Kushagra Srivastava' AND m.away_score > m.home_score)
        THEN 1 ELSE 0 END) AS kush_wins,
  SUM(CASE
        WHEN (t1.owner = 'Atul Iyengar' AND m.home_score > m.away_score)
          OR (t2.owner = 'Atul Iyengar' AND m.away_score > m.home_score)
        THEN 1 ELSE 0 END) AS atul_wins,
  COUNT(*) AS total_games
FROM matchups m
JOIN teams t1 ON m.home_team = t1.team_name AND m.season_year = t1.season_year
JOIN teams t2 ON m.away_team = t2.team_name AND m.season_year = t2.season_year
WHERE (t1.owner IN ('Kushagra Srivastava','Atul Iyengar')
       AND t2.owner IN ('Kushagra Srivastava','Atul Iyengar'))
  AND (m.bracket_type IS NULL OR m.bracket_type = '' OR m.bracket_type = 'Championship');
```

Q: Highest-scoring single game ever
```sql
SELECT season_year, week, home_team, home_score, away_team, away_score,
       MAX(home_score, away_score) AS top_score
FROM matchups
ORDER BY top_score DESC
LIMIT 10;
```

Q: First-round draft pick history for Varun
```sql
SELECT d.season_year, d.overall_pick, d.player_name, d.position, d.nfl_team
FROM draft_picks d
JOIN teams t ON d.team = t.team_name AND d.season_year = t.season_year
WHERE t.owner = 'Varun Datta' AND d.round = 1
ORDER BY d.season_year DESC;
```

Q: Who has scored the most fantasy points for any KMSFL team in a season?
```sql
SELECT season_year, player_name, position, owned_by, total_points
FROM player_stats
ORDER BY total_points DESC
LIMIT 20;
```
"""

class StudioRequest(BaseModel):
    query: str

class StudioResponse(BaseModel):
    answer: str
    data: Optional[List[dict]] = None
    query_type: Optional[str] = None  # 'leaderboard', 'comparison', 'stat', etc.
    sql_query: Optional[str] = None  # For debugging


def get_gemini_client():
    """Initialize and return the Gemini client"""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise HTTPException(status_code=500, detail="Gemini API key not configured")
    return genai.Client(api_key=api_key)


def validate_sql(sql: str) -> bool:
    """Validate that the SQL is safe (SELECT / WITH only, no dangerous ops)."""
    sql_upper = sql.upper().strip()

    # Allow SELECT or CTE (WITH ... SELECT)
    if not (sql_upper.startswith("SELECT") or sql_upper.startswith("WITH")):
        return False

    # Block dangerous keywords using word boundaries.
    dangerous_keywords = [
        "INSERT", "UPDATE", "DELETE", "DROP", "CREATE", "ALTER",
        "TRUNCATE", "ATTACH", "DETACH", "REPLACE", "PRAGMA", "VACUUM",
    ]
    for keyword in dangerous_keywords:
        pattern = r"\b" + keyword + r"\b"
        if re.search(pattern, sql_upper):
            return False

    return True


def extract_sql_from_response(response_text: str) -> Optional[str]:
    """Extract SQL query from Gemini's response"""
    # Try to find SQL in code blocks
    sql_match = re.search(r'```sql\s*\n(.+?)\n```', response_text, re.DOTALL | re.IGNORECASE)
    if sql_match:
        return sql_match.group(1).strip().rstrip(";").strip()

    # Try plain code blocks
    code_match = re.search(r'```\s*\n(.+?)\n```', response_text, re.DOTALL)
    if code_match:
        return code_match.group(1).strip().rstrip(";").strip()

    # Look for SELECT or WITH statement directly
    select_match = re.search(r'\b((?:WITH|SELECT)\b.+?)(?:;|$)', response_text, re.DOTALL | re.IGNORECASE)
    if select_match:
        return select_match.group(1).strip().rstrip(";").strip()

    return None


def ensure_row_limit(sql: str, default_limit: int = 200) -> str:
    """Append LIMIT if the top-level query doesn't have one to prevent huge dumps."""
    if re.search(r"\blimit\b\s+\d+", sql, re.IGNORECASE):
        return sql
    return f"{sql.rstrip().rstrip(';')} LIMIT {default_limit}"


@app.post("/api/studio/generate", response_model=StudioResponse)
def generate_tidbit(request: StudioRequest):
    """Generate insights using Gemini AI - Ask Madden feature.

    Declared as a plain ``def`` (not ``async def``) on purpose: the Gemini
    SDK call is synchronous and takes 5-15s. If this handler were
    ``async def``, that blocking call would freeze the asyncio event loop
    and stall every other ``async def`` endpoint on the same instance.
    FastAPI routes sync handlers to its threadpool so the event loop stays
    free for other requests while Gemini is thinking.
    """

    if not request.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")

    try:
        client = get_gemini_client()

        # SQL generation prompt -- role, schema, rules, examples, then question.
        sql_prompt = f"""You are "Ask Madden", the in-house data analyst for The
KMSFL fantasy football league. You translate a manager's question into a
single safe SQLite query against the schema below, then (separately) narrate
the result in a John-Madden-style voice.

{DATABASE_SCHEMA}

{FEW_SHOT_EXAMPLES}

=== RULES ===
1. Output exactly one SQL query wrapped in a ```sql ... ``` fenced block.
   After the fence you may add at most one short sentence explaining the query
   in plain English. No other prose before or after.
2. SELECT (or WITH ... SELECT) only. No INSERT / UPDATE / DELETE / DDL /
   PRAGMA / ATTACH. No semicolons inside the query.
3. Always qualify columns with the correct table alias when joining.
4. Always include LIMIT <= 200 unless the question truly wants all rows.
5. When counting or averaging points for a specific owner, ALWAYS use the
   CASE expression pattern shown in the examples. Never assume an owner is
   always the home team.
6. Unless the user specifically asks for playoffs / postseason:
     - Treat "games", "points per game", "record", "wins", "losses", and
       "head-to-head" as REGULAR SEASON + CHAMPIONSHIP bracket only
       (filter: m.bracket_type IS NULL OR m.bracket_type = '' OR
        m.bracket_type = 'Championship').
     - Consolation and Toilet Bowl games should be excluded from these.
7. For "best season" / "worst season" questions, prefer points_for, record,
   and final rank from the teams table.
8. If the user uses a nickname (Kush, Atul, Pranesh, Ved, etc.), resolve to
   the closest full owner string in OWNERS. If unsure between two, prefer the
   common shortening (Kush -> Kushagra Srivastava, Ved -> VED ANUMALA).
9. Round floats to 2 decimals in SELECTs using ROUND(x, 2) when helpful.
10. If the question cannot be answered from this schema, respond with a
    single plain sentence (NO ```sql block) saying what's missing.

User Question: {request.query}
"""

        # --- Call Gemini for SQL ---
        try:
            response = client.models.generate_content(
                model="gemini-3-flash-preview",
                contents=sql_prompt,
            )
        except Exception as api_err:
            return StudioResponse(
                answer=(
                    "I couldn't reach the Gemini API to generate a query. "
                    f"Details: {api_err}"
                ),
                data=None,
                query_type="error",
            )
        response_text = (response.text or "").strip()

        # Extract SQL from response
        sql_query = extract_sql_from_response(response_text)

        if not sql_query:
            # Gemini intentionally gave a prose answer.
            return StudioResponse(
                answer=response_text
                or "I wasn't able to generate a query for that question. Try rephrasing it.",
                data=None,
                query_type="text_only",
            )

        # Validate + sanitize SQL
        if not validate_sql(sql_query):
            return StudioResponse(
                answer=(
                    "I generated a query but it was blocked for safety "
                    "reasons. Please try rephrasing your question."
                ),
                data=None,
                query_type="error",
                sql_query=sql_query,
            )

        sql_query = ensure_row_limit(sql_query)

        # --- Execute the SQL ---
        try:
            with get_db() as conn:
                cursor = conn.execute(sql_query)
                column_names = [d[0] for d in cursor.description] if cursor.description else []
                rows = cursor.fetchall()
                data = rows_to_dicts(rows)
        except sqlite3.Error as e:
            # Retry once: ask Gemini to fix the query given the error.
            repair_prompt = f"""The previous SQL query produced an error.
Schema and rules are unchanged.

Previous query:
```sql
{sql_query}
```

SQLite error: {e}

User Question: {request.query}

Return a corrected SQL query only, in a ```sql ... ``` fenced block.
"""
            try:
                repair = client.models.generate_content(
                    model="gemini-3-flash-preview",
                    contents=f"{DATABASE_SCHEMA}\n\n{repair_prompt}",
                )
                fixed_sql = extract_sql_from_response(repair.text or "")
                if fixed_sql and validate_sql(fixed_sql):
                    fixed_sql = ensure_row_limit(fixed_sql)
                    with get_db() as conn:
                        cursor = conn.execute(fixed_sql)
                        column_names = (
                            [d[0] for d in cursor.description] if cursor.description else []
                        )
                        rows = cursor.fetchall()
                        data = rows_to_dicts(rows)
                    sql_query = fixed_sql
                else:
                    raise e
            except Exception:
                return StudioResponse(
                    answer=(
                        "I tried to answer your question but the generated "
                        f"query hit a database error: {e}. Try rephrasing "
                        "or being more specific (e.g. which season, which owner)."
                    ),
                    data=None,
                    query_type="error",
                    sql_query=sql_query,
                )

        # Classify the query shape so the frontend can pick a table layout.
        query_type = "leaderboard"
        if data and "season_year" in data[0]:
            query_type = "seasonal_breakdown"
        if not data:
            query_type = "empty"

        # --- Narrative summary ---
        if not data:
            answer = (
                "Nothing came back for that one, coach. The query ran clean, "
                "it just didn't find any matching rows. Try loosening the "
                "filter or checking the season/owner names."
            )
        else:
            # Pass up to 30 rows; truncate long strings so we don't blow the context.
            preview_rows = data[:30]
            summary_prompt = f"""You are John Madden calling a fantasy football
broadcast for The KMSFL league. A manager asked a question and the database
returned the result below.

User question: {request.query}

Columns: {column_names}
Total rows returned: {len(data)} (showing up to first 30)
Rows (JSON):
{preview_rows}

Write a 2-4 sentence answer in Madden's voice:
- Lead with the direct answer (names, numbers, seasons).
- Call out 1-2 specific stats or comparisons from the data.
- Be punchy, opinionated, fun. No emojis. No bullet points.
- If the data is a leaderboard, name the top 1-2 and optionally the bottom.
- Don't just restate the question. Don't apologize. Don't mention SQL.
"""
            try:
                summary_response = client.models.generate_content(
                    model="gemini-3-flash-preview",
                    contents=summary_prompt,
                )
                answer = (summary_response.text or "").strip()
            except Exception:
                # If the summary call fails, still return the data.
                answer = (
                    f"Pulled {len(data)} row(s) for you. The summary model "
                    "hiccupped, but the numbers are in the table below."
                )

        return StudioResponse(
            answer=answer,
            data=data,
            query_type=query_type,
            sql_query=sql_query,
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate response: {e}")


# Run with: uvicorn main:app --reload --port 8000
# Cloud Run injects PORT; locally it defaults to 8000.
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))

