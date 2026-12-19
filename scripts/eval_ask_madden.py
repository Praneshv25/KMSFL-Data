#!/usr/bin/env python3
"""Score an Ask Madden model on real league questions.

Sends each question below through the same prompt, SQL validation and views
the backend uses, runs the generated SQL, and checks that the known-correct
answer shows up in the result. Also reports how long the model took, which is
what decides whether it fits the Cloud Run free tier.

Usage (from the repo root):

    # against a local llama-server / Ollama
    LLM_BASE_URL=http://localhost:8080 python scripts/eval_ask_madden.py

    # against the deployed ff-llm service
    LLM_BASE_URL="$(gcloud run services describe ff-llm --region us-central1 \
        --format='value(status.url)')" \
    LLM_API_KEY="$(gcloud auth print-identity-token)" \
    python scripts/eval_ask_madden.py

Needs the backend's Python dependencies (pip install -r backend/requirements.txt).
"""

import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import main as backend  # noqa: E402

# (question, reference SQL whose first row holds the right answer,
#  columns of that row which must appear in the model's result)
CASES = [
    ("Who has the most championships?",
     "SELECT owner, SUM(champion) c FROM owner_seasons GROUP BY owner ORDER BY c DESC LIMIT 1",
     ["owner", "c"]),
    ("Who has the most all-time wins?",
     "SELECT owner, SUM(result='W') w FROM owner_games WHERE game_type != 'consolation' "
     "GROUP BY owner ORDER BY w DESC LIMIT 1",
     ["owner", "w"]),
    ("Who won the league in 2022?",
     "SELECT owner FROM owner_seasons WHERE season_year = 2022 AND champion = 1",
     ["owner"]),
    ("What is the head to head record between Pranesh and Varun?",
     "SELECT SUM(result='W') w, SUM(result='L') l FROM owner_games "
     "WHERE owner='Pranesh Velmurugan' AND opponent='Varun Datta' AND game_type != 'consolation'",
     ["w", "l"]),
    ("What's the highest single-week score ever and who had it?",
     "SELECT owner, points_for FROM owner_games ORDER BY points_for DESC LIMIT 1",
     ["owner", "points_for"]),
    ("Who has the best playoff record?",
     "SELECT owner, SUM(result='W') w FROM owner_games WHERE game_type='playoff' "
     "GROUP BY owner ORDER BY w DESC LIMIT 1",
     ["owner", "w"]),
    ("How many times has Kush made the playoffs?",
     "SELECT SUM(made_playoffs) n FROM owner_seasons WHERE owner='Kushagra Srivastava'",
     ["n"]),
    ("Who scored the most points in the 2024 regular season?",
     "SELECT owner, ROUND(points_for, 2) pf FROM owner_seasons WHERE season_year=2024 "
     "ORDER BY points_for DESC LIMIT 1",
     ["owner"]),
    ("Who has the most regular season losses all time?",
     "SELECT owner, SUM(losses) l FROM owner_seasons GROUP BY owner ORDER BY l DESC LIMIT 1",
     ["owner", "l"]),
    ("What was the biggest blowout in league history?",
     "SELECT owner, ROUND(points_for - points_against, 2) margin FROM owner_games "
     "WHERE game_type != 'consolation' ORDER BY margin DESC LIMIT 1",
     ["owner", "margin"]),
    ("Who did Atul draft in the first round each year?",
     "SELECT player_name FROM draft_board WHERE owner='Atul Iyengar' AND round=1 "
     "ORDER BY season_year DESC LIMIT 1",
     ["player_name"]),
    ("Which player has the highest single game score for a starter?",
     "SELECT player_name, points FROM roster_points WHERE started=1 ORDER BY points DESC LIMIT 1",
     ["player_name", "points"]),
    ("Who has the worst average points per game across all seasons?",
     "SELECT owner FROM owner_games WHERE game_type != 'consolation' "
     "GROUP BY owner ORDER BY AVG(points_for) ASC LIMIT 1",
     ["owner"]),
    ("What is Vinay's record against Aditya in the playoffs?",
     "SELECT SUM(result='W') w, SUM(result='L') l FROM owner_games "
     "WHERE owner='Vinay Subramanian' AND opponent='Aditya Mishra' AND game_type='playoff'",
     ["w", "l"]),
    ("Who lost the championship game in 2023?",
     "SELECT owner FROM owner_games WHERE season_year=2023 AND game_type='playoff' "
     "AND playoff_round='Championship' AND result='L'",
     ["owner"]),
    ("Which NFL quarterback threw the most touchdowns in a single game in 2023?",
     "SELECT player_display_name, passing_tds FROM nfl_weekly_stats WHERE season=2023 "
     "ORDER BY passing_tds DESC LIMIT 1",
     ["player_display_name", "passing_tds"]),
]


def _norm(value):
    """Comparable form of a cell: numbers rounded, None as 0, text lowercased."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return round(float(value), 1)
    return str(value).strip().lower()


def contains_answer(data, expected_values):
    """True if every expected value appears somewhere in the top rows."""
    seen = {_norm(v) for row in data[:3] for v in row.values()}
    return all(_norm(v) in seen for v in expected_values)


def main():
    print(f"Model endpoint: {backend.LLM_BASE_URL}\n")
    passed = 0
    seconds = []
    for question, reference_sql, columns in CASES:
        _, reference = backend.run_ask_madden_sql(reference_sql)
        expected = [reference[0][c] for c in columns]

        started = time.monotonic()
        deadline = started + backend.ASK_DEADLINE_SECONDS
        sql, verdict = None, "FAIL"
        try:
            reply = backend.llm_chat(
                [{"role": "system", "content": backend.SQL_SYSTEM_PROMPT},
                 {"role": "user", "content": question}],
                temperature=0, max_tokens=400, deadline=deadline, slot=backend.SQL_SLOT,
            )
            sql = backend.extract_sql_from_response(reply)
            if not sql:
                verdict = f"FAIL (no SQL: {reply[:80]!r})"
            elif not backend.validate_sql(sql):
                verdict = "FAIL (blocked by validate_sql)"
            else:
                _, data = backend.run_ask_madden_sql(backend.ensure_row_limit(sql))
                if contains_answer(data, expected):
                    verdict = "PASS"
                else:
                    verdict = f"FAIL (expected {expected}, top row {data[0] if data else None})"
        except sqlite3.Error as e:
            verdict = f"FAIL (SQL error: {e})"
        except backend.LLMUnavailable as e:
            verdict = f"FAIL (model unavailable: {e})"
        elapsed = time.monotonic() - started
        seconds.append(elapsed)
        passed += verdict == "PASS"

        print(f"[{verdict}] {elapsed:5.1f}s  {question}")
        if verdict != "PASS" and sql:
            print("    " + sql.replace("\n", "\n    "))

    print(f"\n{passed}/{len(CASES)} correct")
    print(f"SQL step: first question {seconds[0]:.1f}s (includes any cold start), "
          f"then {sum(seconds[1:]) / len(seconds[1:]):.1f}s on average")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
