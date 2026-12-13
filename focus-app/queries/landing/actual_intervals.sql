WITH Visible AS (
    SELECT s.[SourceEventKey], s.[SourceRevision], s.[LineNumber], s.[Soi], s.[PhaseKind], s.[PhaseOrdinal], s.[PersonKey], s.[StartUtc], s.[EndUtc], s.[IsVoided], s.[ObservedAtUtc], s.[EvidenceRef],
           ROW_NUMBER() OVER (PARTITION BY CONVERT(varbinary(max),s.[SourceEventKey])
               ORDER BY TRY_CONVERT(bigint,s.[SourceRevision]) DESC,
                        s.[SourceRevision] COLLATE Latin1_General_BIN2 DESC) AS rn
    FROM [focus_stage].[ActualInterval] AS s
    WHERE s.[ObservedAtUtc] <= @CutoffUtc
)
SELECT s.[SourceEventKey] AS [SOURCE_EVENT_KEY],
       s.[SourceRevision] AS [SOURCE_REVISION],
       s.[LineNumber] AS [LINE_NUMBER],
       s.[Soi] AS [SOI],
       s.[PhaseKind] AS [PHASE_KIND],
       s.[PhaseOrdinal] AS [PHASE_ORDINAL],
       s.[PersonKey] AS [PERSON_KEY],
       s.[StartUtc] AS [START_UTC],
       s.[EndUtc] AS [END_UTC],
       s.[IsVoided] AS [IS_VOIDED],
       s.[ObservedAtUtc] AS [OBSERVED_AT_UTC],
       s.[EvidenceRef] AS [EVIDENCE_REF]
FROM Visible AS s
WHERE s.rn = 1
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceEventKey])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceRevision])),
         s.[LineNumber],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Soi])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PhaseKind])),
         s.[PhaseOrdinal],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PersonKey])),
         s.[StartUtc],
         s.[EndUtc],
         s.[IsVoided],
         s.[ObservedAtUtc],
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef]));
