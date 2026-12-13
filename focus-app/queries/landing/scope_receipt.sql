SELECT s.[Site] AS [SITE],
       s.[Program] AS [PROGRAM],
       s.[ScopeBasis] AS [SCOPE_BASIS],
       s.[LineNumber] AS [LINE_NUMBER],
       s.[Admission] AS [ADMISSION],
       s.[Reason] AS [REASON],
       s.[EvidenceRef] AS [EVIDENCE_REF]
FROM [focus_stage].[ScopeReceipt] AS s
JOIN [focus_stage].[ProducerReceipt] AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]
    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])
ORDER BY s.[RowOrdinal];
