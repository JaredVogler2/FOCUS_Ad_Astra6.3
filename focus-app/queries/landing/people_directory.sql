SELECT s.[PersonKey] AS [PERSON_KEY],
       s.[DisplayName] AS [DISPLAY_NAME],
       s.[Origin] AS [ORIGIN]
FROM [focus_stage].[PeopleDirectory] AS s
JOIN [focus_stage].[ProducerReceipt] AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]
    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PersonKey])),
         CASE WHEN s.[DisplayName] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[DisplayName])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[Origin]));
