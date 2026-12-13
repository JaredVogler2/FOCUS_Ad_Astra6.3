SELECT s.[SourceEventKey] AS [SOURCE_EVENT_KEY],
       s.[LineNumber] AS [LINE_NUMBER],
       s.[Soi] AS [SOI],
       s.[RootSoi] AS [ROOT_SOI],
       s.[ReworkClass] AS [REWORK_CLASS],
       s.[DefectOriginTeam] AS [DEFECT_ORIGIN_TEAM],
       s.[EvidenceRef] AS [EVIDENCE_REF],
       s.[ObservedAtUtc] AS [OBSERVED_AT_UTC]
FROM [focus_stage].[DefectEvidence] AS s
WHERE s.[ObservedAtUtc] <= @CutoffUtc
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceEventKey])),
         s.[LineNumber],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Soi])),
         CASE WHEN s.[RootSoi] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[RootSoi])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[ReworkClass])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[DefectOriginTeam])),
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef])),
         s.[ObservedAtUtc];
