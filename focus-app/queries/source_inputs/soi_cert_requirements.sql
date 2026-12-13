SELECT s.[SOI_ID] AS [SOI_ID],
       s.[LINE_NUMBER] AS [LINE_NUMBER],
       s.[CRITICAL_PROCESS_NAME] AS [CRITICAL_PROCESS_NAME],
       s.[CERT_CODE] AS [CERT_CODE],
       s.[CERT_TYPE] AS [CERT_TYPE],
       s.[REQ_CERT] AS [REQ_CERT],
       s.[SNAPSHOT_TS] AS [SNAPSHOT_TS]
FROM [WEB_APP].[NEO_SOI_CERT_REQUIREMENTS] AS s
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SOI_ID])),
         s.[LINE_NUMBER],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CERT_CODE])),
         CASE WHEN s.[CRITICAL_PROCESS_NAME] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CRITICAL_PROCESS_NAME])),
         CASE WHEN s.[CERT_TYPE] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CERT_TYPE])),
         CASE WHEN s.[REQ_CERT] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[REQ_CERT])),
         CASE WHEN s.[SNAPSHOT_TS] IS NULL THEN 0 ELSE 1 END,
         s.[SNAPSHOT_TS];
