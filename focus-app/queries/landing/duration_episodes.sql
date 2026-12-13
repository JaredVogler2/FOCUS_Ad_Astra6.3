WITH Visible AS (
    SELECT s.[EpisodeKey], s.[ReworkClass], s.[Team], s.[Model], s.[ElapsedMinutes], s.[PersonEffortMinutes], s.[CycleMinutes], s.[Status], s.[Crew], s.[CompletedAtUtc], s.[SourceLabel], s.[SourceRevision], s.[ObservedAtUtc],
           ROW_NUMBER() OVER (PARTITION BY CONVERT(varbinary(max),s.[EpisodeKey])
               ORDER BY TRY_CONVERT(bigint,s.[SourceRevision]) DESC,
                        s.[SourceRevision] COLLATE Latin1_General_BIN2 DESC) AS rn
    FROM [focus_stage].[DurationEpisode] AS s
    WHERE s.[ObservedAtUtc] <= @CutoffUtc
)
SELECT s.[EpisodeKey] AS [EPISODE_KEY],
       s.[ReworkClass] AS [REWORK_CLASS],
       s.[Team] AS [TEAM],
       s.[Model] AS [MODEL],
       s.[ElapsedMinutes] AS [ELAPSED_MINUTES],
       s.[PersonEffortMinutes] AS [PERSON_EFFORT_MINUTES],
       s.[CycleMinutes] AS [CYCLE_MINUTES],
       s.[Status] AS [STATUS],
       s.[Crew] AS [CREW],
       s.[CompletedAtUtc] AS [COMPLETED_AT_UTC],
       s.[SourceLabel] AS [SOURCE],
       s.[SourceRevision] AS [SOURCE_REVISION],
       s.[ObservedAtUtc] AS [OBSERVED_AT_UTC]
FROM Visible AS s
WHERE s.rn = 1
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EpisodeKey])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[ReworkClass])),
         CASE WHEN s.[Team] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Team])),
         CASE WHEN s.[Model] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Model])),
         s.[ElapsedMinutes],
         CASE WHEN s.[PersonEffortMinutes] IS NULL THEN 0 ELSE 1 END,
         s.[PersonEffortMinutes],
         CASE WHEN s.[CycleMinutes] IS NULL THEN 0 ELSE 1 END,
         s.[CycleMinutes],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Status])),
         CASE WHEN s.[Crew] IS NULL THEN 0 ELSE 1 END,
         s.[Crew],
         s.[CompletedAtUtc],
         CASE WHEN s.[SourceLabel] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceLabel])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceRevision])),
         s.[ObservedAtUtc];
