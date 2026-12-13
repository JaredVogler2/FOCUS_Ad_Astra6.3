WITH Visible AS (
    SELECT s.[RecordId], s.[EventKind], s.[EffectiveAtUtc], s.[ObservedAtUtc], s.[EvidenceRef], s.[PartEventKey], s.[SourceRevision], s.[IsVoided],
           ROW_NUMBER() OVER (PARTITION BY CONVERT(varbinary(max),s.[PartEventKey])
               ORDER BY TRY_CONVERT(bigint,s.[SourceRevision]) DESC,
                        s.[SourceRevision] COLLATE Latin1_General_BIN2 DESC) AS rn
    FROM [focus_stage].[PartEvent] AS s
    WHERE s.[ObservedAtUtc] <= @CutoffUtc
)
SELECT s.[RecordId] AS [RECORD_ID],
       s.[EventKind] AS [EVENT],
       s.[EffectiveAtUtc] AS [EFFECTIVE_AT_UTC],
       s.[ObservedAtUtc] AS [OBSERVED_AT_UTC],
       s.[EvidenceRef] AS [EVIDENCE_REF],
       s.[PartEventKey] AS [PART_EVENT_KEY],
       s.[SourceRevision] AS [SOURCE_REVISION],
       s.[IsVoided] AS [IS_VOIDED]
FROM Visible AS s
WHERE s.rn = 1
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PartEventKey])),
         s.[RecordId],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EventKind])),
         s.[EffectiveAtUtc],
         s.[ObservedAtUtc],
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceRevision])),
         s.[IsVoided];
