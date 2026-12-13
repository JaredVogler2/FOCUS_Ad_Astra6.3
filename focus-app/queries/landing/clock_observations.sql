WITH Visible AS (
    SELECT s.[SourceEventKey], s.[LineNumber], s.[NativeSoi], s.[PersonKey], s.[EpisodeKey], s.[Team], s.[ReworkClass], s.[StartUtc], s.[EndUtc], s.[SourceRevision], s.[IsVoided], s.[ObservedAtUtc],
           ROW_NUMBER() OVER (PARTITION BY CONVERT(varbinary(max),s.[SourceEventKey])
               ORDER BY TRY_CONVERT(bigint,s.[SourceRevision]) DESC,
                        s.[SourceRevision] COLLATE Latin1_General_BIN2 DESC) AS rn
    FROM [focus_stage].[ClockObservation] AS s
    WHERE s.[ObservedAtUtc] <= @CutoffUtc
)
SELECT s.[SourceEventKey] AS [SOURCE_EVENT_KEY],
       s.[LineNumber] AS [LINE_NUMBER],
       s.[NativeSoi] AS [NATIVE_SOI],
       s.[PersonKey] AS [PERSON_KEY],
       s.[EpisodeKey] AS [EPISODE_KEY],
       s.[Team] AS [TEAM],
       s.[ReworkClass] AS [REWORK_CLASS],
       s.[StartUtc] AS [START_UTC],
       s.[EndUtc] AS [END_UTC],
       s.[SourceRevision] AS [SOURCE_REVISION],
       s.[IsVoided] AS [IS_VOIDED],
       s.[ObservedAtUtc] AS [OBSERVED_AT_UTC]
FROM Visible AS s
WHERE s.rn = 1
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceEventKey])),
         s.[LineNumber],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[NativeSoi])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PersonKey])),
         CASE WHEN s.[EpisodeKey] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EpisodeKey])),
         CASE WHEN s.[Team] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Team])),
         CASE WHEN s.[ReworkClass] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[ReworkClass])),
         s.[StartUtc],
         s.[EndUtc],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceRevision])),
         s.[IsVoided],
         s.[ObservedAtUtc];
