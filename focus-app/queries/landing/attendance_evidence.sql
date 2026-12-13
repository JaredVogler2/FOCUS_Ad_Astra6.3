SELECT s.[SourceEventKey] AS [SOURCE_EVENT_KEY],
       s.[PersonKey] AS [PERSON_KEY],
       s.[ShiftDate] AS [SHIFT_DATE],
       s.[ShiftNumber] AS [SHIFT_NUMBER],
       s.[Present] AS [PRESENT],
       s.[Reason] AS [REASON],
       s.[RecordedAtUtc] AS [RECORDED_AT_UTC],
       s.[ObservedAtUtc] AS [OBSERVED_AT_UTC],
       s.[EvidenceRef] AS [EVIDENCE_REF]
FROM [focus_stage].[AttendanceEvidence] AS s
WHERE s.[ObservedAtUtc] <= @CutoffUtc
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceEventKey])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PersonKey])),
         s.[ShiftDate],
         s.[ShiftNumber],
         s.[Present],
         CASE WHEN s.[Reason] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Reason])),
         s.[RecordedAtUtc],
         s.[ObservedAtUtc],
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef]));
