SELECT s.[SoiId] AS [SOI_ID],
       s.[LineNumber] AS [LINE_NUMBER],
       s.[GroupId] AS [GROUP_ID],
       s.[CertCode] AS [CERT_CODE],
       s.[ApprovalRef] AS [APPROVAL_REF]
FROM [focus_stage].[RequirementAlternative] AS s
JOIN [focus_stage].[ProducerReceipt] AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]
    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])
ORDER BY s.[LineNumber],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SoiId])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[GroupId])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CertCode])),
         CASE WHEN s.[ApprovalRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[ApprovalRef]));
