SELECT s.[Team] AS [TEAM],
       s.[ShiftNumber] AS [SHIFT_NUMBER],
       s.[FromDate] AS [DATE_FROM],
       s.[ToDate] AS [DATE_TO],
       s.[Minutes] AS [MINUTES],
       s.[Authority] AS [AUTHORITY],
       s.[EvidenceRef] AS [EVIDENCE_REF]
FROM [focus_stage].[OvertimeAuthorization] AS s
JOIN [focus_stage].[ProducerReceipt] AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]
    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Team])),
         s.[ShiftNumber],
         s.[FromDate],
         s.[ToDate],
         s.[Minutes],
         CASE WHEN s.[Authority] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Authority])),
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef]));
