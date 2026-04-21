

import sqlite3
import re
import sys

def remove_emojis_and_strip(text):
    """
    Removes emoji characters from a string, collapses internal whitespace,
    and strips leading/trailing whitespace.

    Covers the full Unicode emoji range (through Supplemental Symbols &
    Pictographs + Extended-A), variation selectors, and zero-width joiners
    so multi-codepoint emojis like 🤯 🤢 🤕 ⚙️ are fully removed.
    """
    if not text:
        return text

    emoji_pattern = re.compile(
        "["
        "\U0001F1E0-\U0001F1FF"  # flags (iOS)
        "\U0001F300-\U0001F5FF"  # misc symbols & pictographs
        "\U0001F600-\U0001F64F"  # emoticons
        "\U0001F680-\U0001F6FF"  # transport & map symbols
        "\U0001F700-\U0001F77F"  # alchemical symbols
        "\U0001F780-\U0001F7FF"  # geometric shapes extended
        "\U0001F800-\U0001F8FF"  # supplemental arrows-c
        "\U0001F900-\U0001F9FF"  # supplemental symbols & pictographs
        "\U0001FA00-\U0001FA6F"  # chess / symbols extended
        "\U0001FA70-\U0001FAFF"  # symbols & pictographs extended-a
        "\U00002600-\U000026FF"  # misc symbols (⚙ ☀ ♻ …)
        "\U00002700-\U000027BF"  # dingbats
        "\U0001F000-\U0001F02F"  # mahjong / playing cards
        "\U0001F0A0-\U0001F0FF"
        "\u200D"                  # zero-width joiner
        "\uFE0E\uFE0F"            # variation selectors
        "\u20E3"                  # combining enclosing keycap
        "]+",
        flags=re.UNICODE,
    )

    cleaned = emoji_pattern.sub("", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned

def clean_table_column(cursor, table_name, column_name):
    """
    Removes emojis and strips whitespace from a specific column in a table.
    """
    print(f"Cleaning {table_name}.{column_name}...")
    
    try:
        cursor.execute(f"SELECT id, {column_name} FROM {table_name}")
        rows = cursor.fetchall()
    except sqlite3.OperationalError as e:
        print(f"  Error reading from {table_name}.{column_name}: {e}")
        return 0

    updates_made = 0
    for row_id, text in rows:
        if text:
            cleaned_text = remove_emojis_and_strip(text)
            if cleaned_text != text:
                cursor.execute(f"UPDATE {table_name} SET {column_name} = ? WHERE id = ?", (cleaned_text, row_id))
                updates_made += 1
    
    print(f"  - Found and fixed {updates_made} entries.")
    return updates_made

def main():
    """
    Main function to connect to the DB and clean all relevant team name fields.
    """
    db_path = '/Users/PV/PycharmProjects/FF DATA/data/espn_fantasy.db'
    print(f"Connecting to database: {db_path}")

    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        print("\nStarting database cleaning process...")
        
        # Clean teams table
        clean_table_column(cursor, 'teams', 'team_name')
        
        # Clean matchups table
        clean_table_column(cursor, 'matchups', 'home_team')
        clean_table_column(cursor, 'matchups', 'away_team')

        # Clean matchup_rosters table
        clean_table_column(cursor, 'matchup_rosters', 'team_name')

        # Commit changes
        conn.commit()
        print("\nChanges committed to the database.")

    except sqlite3.Error as e:
        print(f"\nDatabase error: {e}")
        sys.exit(1)
    finally:
        if 'conn' in locals() and conn:
            conn.close()
            print("Database connection closed.")

    print("\nDatabase cleaning complete.")

if __name__ == "__main__":
    main()

