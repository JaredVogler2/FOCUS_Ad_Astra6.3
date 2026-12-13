-- Count source rows separately from distinct dates. A repeated date never closes a hole.
WITH Normalized AS (
    SELECT c.[LINE_NUMBER], c.[LOAD_ID], c.[CALENDAR_DATE],
           CASE CONVERT(varbinary(30), c.[DAY_STATUS])
               WHEN CONVERT(varbinary(30), N'WORKING') THEN 1
               WHEN CONVERT(varbinary(30), N'NONWORKING') THEN 2
               WHEN CONVERT(varbinary(30), N'WEEKEND') THEN 3
               ELSE 0 END AS [DayCode]
    FROM [WEB_APP].[FOCUS_CDAY_OP_PLAN] AS c
    WHERE c.[IS_ACTIVE] = 1 AND c.[LINE_NUMBER] = @Line
), DayCounts AS (
    SELECT n.[LINE_NUMBER], n.[LOAD_ID], n.[CALENDAR_DATE],
           COUNT_BIG(CASE WHEN n.[DayCode] = 1 THEN 1 END) AS [Working],
           COUNT_BIG(CASE WHEN n.[DayCode] IN (2, 3) THEN 1 END) AS [Nonworking],
           COUNT_BIG(CASE WHEN n.[DayCode] = 0 THEN 1 END) AS [UnknownRows],
           CASE WHEN MIN(n.[DayCode]) <> MAX(n.[DayCode]) THEN 1 ELSE 0 END AS [HasConflict]
    FROM Normalized AS n
    GROUP BY n.[LINE_NUMBER], n.[LOAD_ID], n.[CALENDAR_DATE]
)
SELECT d.[LINE_NUMBER], d.[LOAD_ID], MIN(d.[CALENDAR_DATE]) AS [MIN_DATE],
       MAX(d.[CALENDAR_DATE]) AS [MAX_DATE], COUNT_BIG(1) AS [DISTINCT_DATES],
       DATEDIFF(day, MIN(d.[CALENDAR_DATE]), MAX(d.[CALENDAR_DATE])) + 1 - COUNT_BIG(1) AS [HOLES],
       SUM(d.[Working]) AS [WORKING_ROWS], SUM(d.[Nonworking]) AS [NONWORKING_ROWS],
       SUM(d.[UnknownRows]) AS [UNKNOWN_ROWS], SUM(d.[HasConflict]) AS [CONFLICT_DATES],
       COUNT_BIG(1) OVER (PARTITION BY d.[LINE_NUMBER]) AS [ACTIVE_GENERATIONS]
FROM DayCounts AS d
GROUP BY d.[LINE_NUMBER], d.[LOAD_ID]
ORDER BY d.[LOAD_ID]
OFFSET @Skip ROWS FETCH NEXT @Take ROWS ONLY;
