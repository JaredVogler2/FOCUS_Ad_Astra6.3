WITH Visible AS (
    SELECT s.[PersonKey], s.[ProductionDay], s.[ShiftNumber], s.[Kind], s.[StartLocal], s.[EndLocal], s.[ObservedAtUtc], s.[EvidenceRef], s.[ExceptionKey], s.[SourceRevision], s.[LocalTimeZone], s.[IsVoided],
           ROW_NUMBER() OVER (PARTITION BY CONVERT(varbinary(max),s.[ExceptionKey])
               ORDER BY TRY_CONVERT(bigint,s.[SourceRevision]) DESC,
                        s.[SourceRevision] COLLATE Latin1_General_BIN2 DESC) AS rn
    FROM [focus_stage].[AvailabilityException] AS s
    WHERE s.[ObservedAtUtc] <= @CutoffUtc
)
SELECT s.[PersonKey] AS [PERSON_KEY],
       s.[ProductionDay] AS [PRODUCTION_DAY],
       s.[ShiftNumber] AS [SHIFT_NUMBER],
       s.[Kind] AS [KIND],
       s.[StartLocal] AS [START_LOCAL],
       s.[EndLocal] AS [END_LOCAL],
       s.[ObservedAtUtc] AS [OBSERVED_AT_UTC],
       s.[EvidenceRef] AS [EVIDENCE_REF],
       s.[ExceptionKey] AS [EXCEPTION_KEY],
       s.[SourceRevision] AS [SOURCE_REVISION],
       s.[LocalTimeZone] AS [LOCAL_TIME_ZONE],
       s.[IsVoided] AS [IS_VOIDED]
FROM Visible AS s
WHERE s.rn = 1
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[ExceptionKey])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PersonKey])),
         s.[ProductionDay],
         s.[ShiftNumber],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Kind])),
         CASE WHEN s.[StartLocal] IS NULL THEN 0 ELSE 1 END,
         s.[StartLocal],
         CASE WHEN s.[EndLocal] IS NULL THEN 0 ELSE 1 END,
         s.[EndLocal],
         s.[ObservedAtUtc],
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceRevision])),
         CASE WHEN s.[LocalTimeZone] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[LocalTimeZone])),
         s.[IsVoided];
