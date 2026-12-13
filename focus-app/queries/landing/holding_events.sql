WITH Visible AS (
    SELECT s.[BemsId], s.[CertCode], s.[EventKind], s.[EffectiveAtUtc], s.[ObservedAtUtc], s.[EvidenceRef], s.[HoldingEventKey], s.[SourceRevision], s.[IsVoided],
           ROW_NUMBER() OVER (PARTITION BY CONVERT(varbinary(max),s.[HoldingEventKey])
               ORDER BY TRY_CONVERT(bigint,s.[SourceRevision]) DESC,
                        s.[SourceRevision] COLLATE Latin1_General_BIN2 DESC) AS rn
    FROM [focus_stage].[HoldingEvent] AS s
    WHERE s.[ObservedAtUtc] <= @CutoffUtc
)
SELECT s.[BemsId] AS [BEMS_ID],
       s.[CertCode] AS [CERT_CODE],
       s.[EventKind] AS [EVENT],
       s.[EffectiveAtUtc] AS [EFFECTIVE_AT_UTC],
       s.[ObservedAtUtc] AS [OBSERVED_AT_UTC],
       s.[EvidenceRef] AS [EVIDENCE_REF],
       s.[HoldingEventKey] AS [HOLDING_EVENT_KEY],
       s.[SourceRevision] AS [SOURCE_REVISION],
       s.[IsVoided] AS [IS_VOIDED]
FROM Visible AS s
WHERE s.rn = 1
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[HoldingEventKey])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[BemsId])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CertCode])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EventKind])),
         s.[EffectiveAtUtc],
         s.[ObservedAtUtc],
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceRevision])),
         s.[IsVoided];
