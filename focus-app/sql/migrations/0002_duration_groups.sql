-- 11_durations.sql — SQL Server parity for the duration statistics (prompt 09 §4.4, requirement C09, case A221).
--
-- The Python statistics in focus/data/durations.py are the authority. This view recomputes the descriptive statistics
-- from the admitted episodes of a snapshot with the same continuous percentile definition (PERCENTILE_CONT, linear
-- interpolation between order statistics), and usp_CheckDurationParity returns every stored statistic that disagrees.
-- The source worker runs the check after the projection write; any returned row is the step failure
-- DURATION_SQL_PARITY_DRIFT (no gap row, no head move). Error numbers 51300-51349 (durations range).
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

CREATE OR ALTER VIEW focus.vDurationStatisticSql AS
WITH Ep AS (
    SELECT SnapshotId, ReworkClass, Team, MinorModel, Crew, ActiveElapsedMinutesDisplay AS X
    FROM focus.SnapshotDurationEpisode
    WHERE Admitted = 1
), Grouped AS (
    SELECT SnapshotId, CAST('EXACT' AS varchar(16)) AS GroupLevel, ReworkClass, Team, MinorModel, Crew, X
    FROM Ep WHERE Team IS NOT NULL AND MinorModel IS NOT NULL AND Crew IS NOT NULL
    UNION ALL
    SELECT SnapshotId, 'CLASS_TEAM', ReworkClass, Team, NULL, NULL, X FROM Ep WHERE Team IS NOT NULL
    UNION ALL
    SELECT SnapshotId, 'CLASS', ReworkClass, NULL, NULL, NULL, X FROM Ep
), Stats AS (
-- Keep byte keys through DISTINCT: different teams and models can have identical aggregates.
SELECT DISTINCT SnapshotId, GroupLevel, ReworkClass, Team, MinorModel, Crew,
       CAST(Team AS varbinary(160)) AS TeamBytes, CAST(MinorModel AS varbinary(10)) AS ModelBytes,
       COUNT(*) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, CAST(Team AS varbinary(160)), CAST(MinorModel AS varbinary(10)), Crew) AS AdmittedCount,
       AVG(CONVERT(decimal(28,12), X)) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, CAST(Team AS varbinary(160)), CAST(MinorModel AS varbinary(10)), Crew) AS MeanMinutes,
       PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY X) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, CAST(Team AS varbinary(160)), CAST(MinorModel AS varbinary(10)), Crew) AS P50Minutes,
       PERCENTILE_CONT(0.55) WITHIN GROUP (ORDER BY X) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, CAST(Team AS varbinary(160)), CAST(MinorModel AS varbinary(10)), Crew) AS P55Minutes,
       PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY X) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, CAST(Team AS varbinary(160)), CAST(MinorModel AS varbinary(10)), Crew) AS P75Minutes,
       PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY X) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, CAST(Team AS varbinary(160)), CAST(MinorModel AS varbinary(10)), Crew) AS P90Minutes
FROM Grouped
)
SELECT SnapshotId, GroupLevel, ReworkClass, Team, MinorModel, Crew,
       AdmittedCount, MeanMinutes, P50Minutes, P55Minutes, P75Minutes, P90Minutes
FROM Stats;
GO

-- Returns one row per disagreement (no rows = parity). A stored group with admitted episodes must match the SQL group's
-- count and every statistic within 0.000001 minute (PERCENTILE_CONT returns float: compared after CONVERT to
-- decimal(19,6)); a SQL group with admitted episodes but no stored statistic is a drift too (R9.17 persists every group);
-- a stored group whose episodes were all excluded (AdmittedCount = 0) has no SQL row and is not a drift.
CREATE OR ALTER PROCEDURE focus.usp_CheckDurationParity
    @SnapshotId varchar(80)
AS
BEGIN
    SET NOCOUNT ON;
    IF NOT EXISTS (SELECT 1 FROM focus.Snapshot WHERE SnapshotId = @SnapshotId)
        THROW 51301, 'DURATION_PARITY_UNKNOWN_SNAPSHOT', 1;

    WITH V AS (
        SELECT GroupLevel, ReworkClass, Team, MinorModel, Crew, AdmittedCount,
               CONVERT(decimal(19,6), MeanMinutes) AS MeanMinutes, CONVERT(decimal(19,6), P50Minutes) AS P50Minutes,
               CONVERT(decimal(19,6), P55Minutes) AS P55Minutes, CONVERT(decimal(19,6), P75Minutes) AS P75Minutes,
               CONVERT(decimal(19,6), P90Minutes) AS P90Minutes
        FROM focus.vDurationStatisticSql WHERE SnapshotId = @SnapshotId
    ), S AS (
        SELECT StatisticId, PolicyId, GroupLevel, ReworkClass, Team, MinorModel, Crew, AdmittedCount,
               MeanMinutes, P50Minutes, P55Minutes, P75Minutes, P90Minutes
        FROM focus.SnapshotDurationStatistic WHERE SnapshotId = @SnapshotId
    ), J AS (
        SELECT S.StatisticId, S.PolicyId,
               COALESCE(S.GroupLevel, V.GroupLevel) AS GroupLevel, COALESCE(S.ReworkClass, V.ReworkClass) AS ReworkClass,
               COALESCE(S.Team, V.Team) AS Team, COALESCE(S.MinorModel, V.MinorModel) AS MinorModel, COALESCE(S.Crew, V.Crew) AS Crew,
               S.AdmittedCount AS StoredCount, V.AdmittedCount AS SqlCount,
               S.MeanMinutes AS StoredMean, V.MeanMinutes AS SqlMean, S.P50Minutes AS StoredP50, V.P50Minutes AS SqlP50,
               S.P55Minutes AS StoredP55, V.P55Minutes AS SqlP55, S.P75Minutes AS StoredP75, V.P75Minutes AS SqlP75,
               S.P90Minutes AS StoredP90, V.P90Minutes AS SqlP90
        FROM S FULL OUTER JOIN V
          ON V.GroupLevel = S.GroupLevel AND V.ReworkClass = S.ReworkClass
         AND (CAST(V.Team AS varbinary(160)) = CAST(S.Team AS varbinary(160)) OR (V.Team IS NULL AND S.Team IS NULL))
         AND (CAST(V.MinorModel AS varbinary(10)) = CAST(S.MinorModel AS varbinary(10)) OR (V.MinorModel IS NULL AND S.MinorModel IS NULL))
         AND (V.Crew = S.Crew OR (V.Crew IS NULL AND S.Crew IS NULL))
    )
    SELECT CASE
             WHEN StatisticId IS NULL THEN 'STATISTIC_MISSING'
             WHEN SqlCount IS NULL AND StoredCount > 0 THEN 'SQL_GROUP_MISSING'
             WHEN SqlCount IS NOT NULL AND StoredCount <> SqlCount THEN 'COUNT_DIFFERS'
             ELSE 'STATISTIC_DIFFERS'
           END AS DriftKind,
           StatisticId, PolicyId, GroupLevel, ReworkClass, Team, MinorModel, Crew, StoredCount, SqlCount,
           StoredMean, SqlMean, StoredP50, SqlP50, StoredP55, SqlP55, StoredP75, SqlP75, StoredP90, SqlP90
    FROM J
    WHERE StatisticId IS NULL
       OR (SqlCount IS NULL AND StoredCount > 0)
       OR (SqlCount IS NOT NULL AND (
              StoredCount <> SqlCount
           OR StoredMean IS NULL OR ABS(StoredMean - SqlMean) > 0.000001
           OR StoredP50 IS NULL OR ABS(StoredP50 - SqlP50) > 0.000001
           OR StoredP55 IS NULL OR ABS(StoredP55 - SqlP55) > 0.000001
           OR StoredP75 IS NULL OR ABS(StoredP75 - SqlP75) > 0.000001
           OR StoredP90 IS NULL OR ABS(StoredP90 - SqlP90) > 0.000001))
    ORDER BY GroupLevel, ReworkClass, Team, MinorModel, Crew, PolicyId;
END;
GO
