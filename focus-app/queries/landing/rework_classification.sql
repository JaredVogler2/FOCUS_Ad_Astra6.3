SELECT s.[LineNumber] AS [LINE_NUMBER],
       s.[ChildSoi] AS [CHILD_SOI],
       s.[ReworkClass] AS [REWORK_CLASS],
       s.[RootSoi] AS [ROOT_SOI],
       s.[DefectOriginTeam] AS [DEFECT_ORIGIN_TEAM],
       s.[EvidenceRef] AS [EVIDENCE_REF]
FROM [focus_stage].[ReworkClassification] AS s
JOIN [focus_stage].[ProducerReceipt] AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]
    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])
ORDER BY s.[LineNumber],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[ChildSoi])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[ReworkClass])),
         CASE WHEN s.[RootSoi] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[RootSoi])),
         CASE WHEN s.[DefectOriginTeam] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[DefectOriginTeam])),
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef]));
