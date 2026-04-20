"""
Repair draft_picks rows for ESPN seasons where the Gemini vision scraper
dropped rows by pulling the complete draft directly from the ESPN private API
(mDraftDetail + mTeam + players_wl).

Usage:
    python3 scripts/repair_draft_picks.py                # repair 2022, 2023, 2024
    python3 scripts/repair_draft_picks.py 2021 2022      # repair specific years

Requires a valid espn_cookies.json at the repo root (SWID + espn_s2).
"""

import json
import os
import sqlite3
import sys
import time
import urllib.request
import urllib.error
from typing import Dict, List, Optional

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COOKIES_FILE = os.path.join(REPO_ROOT, "espn_cookies.json")
DB_FILE = os.path.join(REPO_ROOT, "data", "espn_fantasy.db")
DATA_DIR = os.path.join(REPO_ROOT, "data")
LEAGUE_ID = 31288798
DEFAULT_YEARS = [2022, 2023, 2024]

# ESPN position IDs -> short labels
POSITION_MAP = {
    1: "QB",
    2: "RB",
    3: "WR",
    4: "TE",
    5: "K",
    16: "D/ST",
    # Rare / IDP slots keep a sensible fallback
    9: "DT",
    10: "DE",
    11: "LB",
    12: "CB",
    13: "S",
    14: "HC",
}

# ESPN proTeamId -> NFL abbreviation (matches what the UI currently shows)
PRO_TEAM_MAP = {
    0: "FA",
    1: "Atl",
    2: "Buf",
    3: "Chi",
    4: "Cin",
    5: "Cle",
    6: "Dal",
    7: "Den",
    8: "Det",
    9: "GB",
    10: "Ten",
    11: "Ind",
    12: "KC",
    13: "LV",
    14: "LAR",
    15: "Mia",
    16: "Min",
    17: "NE",
    18: "NO",
    19: "NYG",
    20: "NYJ",
    21: "Phi",
    22: "Ari",
    23: "Pit",
    24: "LAC",
    25: "SF",
    26: "Sea",
    27: "TB",
    28: "Wsh",
    29: "Car",
    30: "Jax",
    33: "Bal",
    34: "Hou",
}


def load_cookie_header() -> str:
    if not os.path.exists(COOKIES_FILE):
        raise FileNotFoundError(
            f"Missing {COOKIES_FILE}. Run the ESPN scraper once to save cookies."
        )
    with open(COOKIES_FILE, "r") as f:
        data = json.load(f)
    cookies = {c["name"]: c["value"] for c in data.get("cookies", [])}
    swid = cookies.get("SWID")
    s2 = cookies.get("espn_s2") or cookies.get("ESPN_S2")
    if not swid or not s2:
        raise RuntimeError("SWID or espn_s2 cookie missing from espn_cookies.json")
    return f"SWID={swid}; espn_s2={s2}"


def espn_get(url: str, cookie_header: str, extra_headers: Optional[Dict] = None) -> dict:
    headers = {
        "Cookie": cookie_header,
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def fetch_draft_and_teams(season: int, cookie_header: str) -> Dict:
    url = (
        f"https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/"
        f"{season}/segments/0/leagues/{LEAGUE_ID}?view=mDraftDetail&view=mTeam"
    )
    return espn_get(url, cookie_header)


def fetch_players(season: int, cookie_header: str) -> List[Dict]:
    """Fetch the season's player universe (id -> name/position/pro team)."""
    url = (
        f"https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/"
        f"{season}/players?view=players_wl"
    )
    # Empty filter returns all players for the season
    return espn_get(url, cookie_header, extra_headers={"x-fantasy-filter": "{}"})


def team_name_from(team: Dict) -> str:
    name = (team.get("name") or "").strip()
    if name:
        return name
    loc = (team.get("location") or "").strip()
    nick = (team.get("nickname") or "").strip()
    combined = f"{loc} {nick}".strip()
    return combined or f"Team {team.get('id')}"


def build_picks(raw: Dict, players_by_id: Dict[int, Dict]) -> List[Dict]:
    teams_by_id = {t["id"]: team_name_from(t) for t in raw.get("teams", [])}
    picks_out: List[Dict] = []
    for p in raw.get("draftDetail", {}).get("picks", []):
        player = players_by_id.get(p.get("playerId"))
        if player:
            player_name = player.get("fullName") or (
                f"{player.get('firstName','')} {player.get('lastName','')}".strip()
            )
            position = POSITION_MAP.get(player.get("defaultPositionId"), "")
            nfl_team = PRO_TEAM_MAP.get(player.get("proTeamId"), "")
        else:
            player_name = f"Player {p.get('playerId')}"
            position = ""
            nfl_team = ""
        picks_out.append(
            {
                "round": p.get("roundId"),
                "pick": p.get("roundPickNumber"),
                "overall_pick": p.get("overallPickNumber"),
                "team": teams_by_id.get(p.get("teamId"), f"Team {p.get('teamId')}"),
                "player_name": player_name,
                "position": position,
                "nfl_team": nfl_team,
            }
        )
    picks_out.sort(key=lambda x: x["overall_pick"] or 0)
    return picks_out


def update_json_file(season: int, picks: List[Dict]) -> Optional[str]:
    path = os.path.join(DATA_DIR, f"espn_league_{LEAGUE_ID}_{season}_historical.json")
    if not os.path.exists(path):
        return None
    with open(path, "r") as f:
        data = json.load(f)
    draft = data.get("draft") or {}
    draft["picks"] = picks
    data["draft"] = draft
    with open(path, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return path


def replace_db_picks(conn: sqlite3.Connection, season: int, picks: List[Dict]) -> int:
    cur = conn.cursor()
    cur.execute("DELETE FROM draft_picks WHERE season_year = ?", (season,))
    inserted = 0
    for p in picks:
        cur.execute(
            """
            INSERT INTO draft_picks
                (league_id, season_year, round, pick, overall_pick, team,
                 player_name, position, nfl_team, data_source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(LEAGUE_ID),
                season,
                p["round"],
                p["pick"],
                p["overall_pick"],
                p["team"],
                p["player_name"],
                p["position"],
                p["nfl_team"],
                "espn",
            ),
        )
        inserted += 1
    conn.commit()
    return inserted


def repair_year(season: int, cookie_header: str, conn: sqlite3.Connection) -> None:
    print(f"\n=== {season} ===")
    raw = fetch_draft_and_teams(season, cookie_header)
    draft = raw.get("draftDetail", {})
    raw_picks = draft.get("picks", [])
    print(f"  ESPN API returned {len(raw_picks)} picks (drafted={draft.get('drafted')})")
    if not raw_picks:
        print("  ! No picks returned; skipping.")
        return

    print("  Fetching player universe...")
    players = fetch_players(season, cookie_header)
    players_by_id = {p["id"]: p for p in players}
    print(f"    got {len(players_by_id)} players")

    picks = build_picks(raw, players_by_id)
    missing_names = sum(1 for p in picks if p["player_name"].startswith("Player "))
    if missing_names:
        print(f"  ! {missing_names} picks had unresolved player ids")

    json_path = update_json_file(season, picks)
    if json_path:
        print(f"  Updated JSON: {os.path.relpath(json_path, REPO_ROOT)}")

    inserted = replace_db_picks(conn, season, picks)
    print(f"  Replaced draft_picks rows in DB: {inserted} inserted")


def main() -> int:
    years = [int(a) for a in sys.argv[1:]] if len(sys.argv) > 1 else DEFAULT_YEARS
    cookie_header = load_cookie_header()

    conn = sqlite3.connect(DB_FILE)
    try:
        for i, season in enumerate(years):
            if i:
                time.sleep(0.5)  # be polite between season requests
            try:
                repair_year(season, cookie_header, conn)
            except urllib.error.HTTPError as e:
                print(f"  ! HTTP {e.code} for {season}: {e.reason}")
            except Exception as e:
                print(f"  ! Failed to repair {season}: {e}")
    finally:
        conn.close()

    print("\nDone. Quick verification:")
    with sqlite3.connect(DB_FILE) as c:
        for y in years:
            row = c.execute(
                "SELECT COUNT(*), MAX(overall_pick) FROM draft_picks WHERE season_year=?",
                (y,),
            ).fetchone()
            print(f"  {y}: {row[0]} picks (max overall = {row[1]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
