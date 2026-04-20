-- Fix for incorrect bracket data for 2022 Week 16
UPDATE matchups
SET bracket_type = "Championship"
WHERE season_year = 2022
  AND week = 16
  AND ((home_team = 'Team Datta' AND away_team = 'Waddle House') OR (home_team = 'Waddle House' AND away_team = 'Team Datta'));

-- Fix for incorrect bracket data for 2023 Week 16
UPDATE matchups
SET bracket_type = "Championship"
WHERE season_year = 2023
  AND week = 16
  AND ((home_team = 'DAT Good Kush' AND away_team = 'Let Dak Cook') OR (home_team = 'Let Dak Cook' AND away_team = 'DAT Good Kush'));
