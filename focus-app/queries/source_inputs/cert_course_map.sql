SELECT s.[CRITICAL_PROCESS_NAME] AS [CRITICAL_PROCESS_NAME],
       s.[CERT_CODE] AS [CERT_CODE],
       s.[CERT_TYPE] AS [CERT_TYPE],
       s.[BAC_SPEC] AS [BAC_SPEC],
       s.[BAC_VERB] AS [BAC_VERB],
       s.[SNAPSHOT_TS] AS [SNAPSHOT_TS]
FROM [WEB_APP].[NEO_CERT_COURSE_MAP] AS s
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CRITICAL_PROCESS_NAME])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CERT_CODE])),
         CASE WHEN s.[CERT_TYPE] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CERT_TYPE])),
         CASE WHEN s.[BAC_SPEC] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[BAC_SPEC])),
         CASE WHEN s.[BAC_VERB] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[BAC_VERB])),
         CASE WHEN s.[SNAPSHOT_TS] IS NULL THEN 0 ELSE 1 END,
         s.[SNAPSHOT_TS];
