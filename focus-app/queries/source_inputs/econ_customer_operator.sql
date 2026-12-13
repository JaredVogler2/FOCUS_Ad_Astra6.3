SELECT s.[ScopeKey] AS [ScopeKey],
       s.[RateTableId] AS [RateTableId],
       s.[CustomerCode] AS [CustomerCode],
       s.[OperatorName] AS [OperatorName],
       s.[SourceRowOrdinal] AS [SourceRowOrdinal]
FROM [focus].[vActiveCustomerOperator] AS s
WHERE s.[ScopeKey] = @ScopeKey AND CONVERT(varbinary(max),s.[ScopeKey]) = CONVERT(varbinary(max),CONVERT(nvarchar(max),@ScopeKey))
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CustomerCode])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[ScopeKey])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[RateTableId])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[OperatorName])),
         s.[SourceRowOrdinal];
