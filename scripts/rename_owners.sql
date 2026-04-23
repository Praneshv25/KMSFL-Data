-- Rename owners to their full names.
-- Run with: sqlite3 data/espn_fantasy.db < scripts/rename_owners.sql
--
-- Safe to re-run: the second execution is a no-op because the source names
-- are no longer present.

BEGIN TRANSACTION;

UPDATE teams
   SET owner = 'Kushagra Srivastava'
 WHERE owner = 'Kush Srivastava';

UPDATE teams
   SET owner = 'Sohan Shingade'
 WHERE owner = 'Sohan';

UPDATE team_ownership
   SET owner = 'Kushagra Srivastava'
 WHERE owner = 'Kush Srivastava';

UPDATE team_ownership
   SET owner = 'Sohan Shingade'
 WHERE owner = 'Sohan';

COMMIT;

-- Verification: these should return 0 after a successful run.
SELECT 'teams still has old names:' AS check_, COUNT(*) AS n
  FROM teams
 WHERE owner IN ('Kush Srivastava', 'Sohan');

SELECT 'team_ownership still has old names:' AS check_, COUNT(*) AS n
  FROM team_ownership
 WHERE owner IN ('Kush Srivastava', 'Sohan');
