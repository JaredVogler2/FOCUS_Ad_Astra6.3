SELECT s.[PersonKey] AS [PERSON_KEY],
       s.[Team] AS [TEAM],
       s.[Role] AS [ROLE],
       s.[Site] AS [SITE],
       s.[ShiftNumber] AS [SHIFT_NUMBER],
       s.[EffectiveFromDate] AS [EFFECTIVE_FROM],
       s.[EffectiveToDate] AS [EFFECTIVE_TO],
       s.[Basis] AS [BASIS],
       s.[EvidenceRef] AS [EVIDENCE_REF]
FROM [focus_stage].[ShiftRoster] AS s
JOIN [focus_stage].[ProducerReceipt] AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]
    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PersonKey])),
         s.[ShiftNumber],
         s.[EffectiveFromDate],
         CASE WHEN s.[Team] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Team])),
         CASE WHEN s.[Role] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Role])),
         CASE WHEN s.[Site] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Site])),
         CASE WHEN s.[EffectiveToDate] IS NULL THEN 0 ELSE 1 END,
         s.[EffectiveToDate],
         CASE WHEN s.[Basis] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Basis])),
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef]));
