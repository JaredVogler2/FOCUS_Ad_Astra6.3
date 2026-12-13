SELECT s.[SoiId] AS [SOI_ID],
       s.[LineNumber] AS [LINE_NUMBER],
       s.[Status] AS [STATUS],
       s.[Applicability] AS [APPLICABILITY],
       s.[EvidenceRef] AS [EVIDENCE_REF]
FROM [focus_stage].[RequirementCensus] AS s
JOIN [focus_stage].[ProducerReceipt] AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]
    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])
ORDER BY s.[LineNumber],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SoiId])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Status])),
         CASE WHEN s.[Applicability] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Applicability])),
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef]));
