SELECT s.[LineNumber] AS [LINE_NUMBER],
       s.[Soi] AS [SOI],
       s.[HoldSequence] AS [SEQUENCE],
       s.[AfterWorkMinutes] AS [AFTER_WORK_MINUTES],
       s.[InspectorMinutes] AS [INSPECTOR_MINUTES],
       s.[EvidenceRef] AS [EVIDENCE_REF]
FROM [focus_stage].[InspectionHold] AS s
JOIN [focus_stage].[ProducerReceipt] AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]
    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])
ORDER BY s.[LineNumber],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Soi])),
         s.[HoldSequence],
         s.[AfterWorkMinutes],
         s.[InspectorMinutes],
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef]));
