SELECT s.[PersonKey] AS [PERSON_KEY],
       s.[Kind] AS [KIND],
       s.[StartUtc] AS [START_UTC],
       s.[EndUtc] AS [END_UTC],
       s.[LineNumber] AS [LINE_NUMBER],
       s.[Soi] AS [SOI],
       s.[EvidenceRef] AS [EVIDENCE_REF],
       s.[CarryInKey] AS [CARRY_IN_KEY]
FROM [focus_stage].[CarryIn] AS s
JOIN [focus_stage].[ProducerReceipt] AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]
    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CarryInKey])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PersonKey])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Kind])),
         s.[StartUtc],
         s.[EndUtc],
         CASE WHEN s.[LineNumber] IS NULL THEN 0 ELSE 1 END,
         s.[LineNumber],
         CASE WHEN s.[Soi] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Soi])),
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef]));
