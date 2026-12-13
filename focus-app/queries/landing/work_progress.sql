SELECT s.[LineNumber] AS [LINE_NUMBER],
       s.[Soi] AS [SOI],
       s.[PerformedElapsedMinutes] AS [PERFORMED_ELAPSED_MINUTES],
       s.[RemainingElapsedMinutes] AS [REMAINING_ELAPSED_MINUTES],
       s.[AsOfUtc] AS [AS_OF_UTC],
       s.[EvidenceRef] AS [EVIDENCE_REF]
FROM [focus_stage].[WorkProgress] AS s
JOIN [focus_stage].[ProducerReceipt] AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]
    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])
WHERE s.[AsOfUtc] <= @CutoffUtc
ORDER BY s.[LineNumber],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Soi])),
         s.[PerformedElapsedMinutes],
         s.[RemainingElapsedMinutes],
         s.[AsOfUtc],
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef]));
