-- Update owner for 2020
UPDATE teams
SET owner = 'Rohit & Ved'
WHERE season_year = 2020 AND team_name = 'The Bay Area Gods';

-- Delete duplicate co-owner team for 2020
DELETE FROM teams
WHERE season_year = 2020 AND team_name = 'The Bay Area Gods (Co-Owner)';

-- Update owner for 2021
UPDATE teams
SET owner = 'Rohit & Ved'
WHERE season_year = 2021 AND team_name = 'Iyerland And a Ved';

-- Delete duplicate co-owner team for 2021
DELETE FROM teams
WHERE season_year = 2021 AND team_name = 'Iyerland And a Ved (Co-Owner)';
