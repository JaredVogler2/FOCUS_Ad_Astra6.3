SELECT s.[MappingRevisionId] AS [MappingRevisionId],
       s.[SourceName] AS [SourceName],
       s.[SourcePredicate] AS [SourcePredicate],
       s.[QuerySha256] AS [QuerySha256],
       s.[ContentSha256] AS [ContentSha256],
       s.[RowCount] AS [RowCount],
       s.[ImportedAtUtc] AS [ImportedAtUtc],
       s.[CoverageJson] AS [CoverageJson],
       s.[IsCurrent] AS [IsCurrent]
FROM [WEB_APP].[FOCUS_SOL_TESTING2_MappingRevision] AS s
ORDER BY CONVERT(char(36),s.[MappingRevisionId]) COLLATE Latin1_General_BIN2,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceName])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourcePredicate])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[QuerySha256])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[ContentSha256])),
         s.[RowCount],
         s.[ImportedAtUtc],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CoverageJson])),
         s.[IsCurrent];
