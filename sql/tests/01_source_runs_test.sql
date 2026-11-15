-- 01_source_runs_test.sql — proves the source-run protocol rules on the real engine (A05, A06-in-DB, A07).
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @scope nvarchar(128) = N'SITE=DEMO;PROGRAM=787', @pol varchar(80) = 'POL-' + REPLICATE('a', 64);
DECLARE @run1 varchar(80) = 'RUN-' + REPLICATE('1', 64), @run2 varchar(80) = 'RUN-' + REPLICATE('2', 64), @run3 varchar(80) = 'RUN-' + REPLICATE('3', 64);
DECLARE @r bit, @v bigint, @msg nvarchar(4000);

INSERT focus.Policy (PolicyId, PolicyKey, Revision, ScopeKey, Purpose, Status, EffectiveFromUtc, ContentSha, SemanticSha, Payload)
VALUES (@pol, 'rebuild-v1', 1, @scope, 'ALL', 'DEMONSTRATION', '2026-01-01', REPLICATE('a', 64), REPLICATE('b', 64), CAST('{}' AS varbinary(max)));

-- begin + replay + idempotency conflict
EXEC focus.usp_BeginSourceRun @run1, @scope, '2026-10-26:S1:1', 'FIXTURE', '2026-10-26T09:40:00', @pol, 'test-ref', N'test', @r OUTPUT;
IF @r <> 0 THROW 59001, 'TEST FAILED: first begin must not be a replay', 1;
EXEC focus.usp_BeginSourceRun @run1, @scope, '2026-10-26:S1:1', 'FIXTURE', '2026-10-26T09:40:00', @pol, 'test-ref', N'test', @r OUTPUT;
IF @r <> 1 THROW 59002, 'TEST FAILED: same key must replay', 1;
BEGIN TRY
    EXEC focus.usp_BeginSourceRun @run2, @scope, '2026-10-26:S1:1', 'FIXTURE', '2026-10-26T09:40:00', @pol, 'test-ref', N'test', @r OUTPUT;
    THROW 59003, 'TEST FAILED: idempotency conflict not detected', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51102 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51102, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59004, @msg, 1; END;
END CATCH;
PRINT 'PASS begin/replay/idempotency';

-- a run cannot complete without cs_windows captured in the same run
INSERT focus.SourceDataset (SourceDatasetId, SourceRunId, DatasetName, SourceObject, Mandatory, ReceiptStatus, RowsCaptured, QuerySha, SchemaSha,
                            ContentSha, CapturedAtUtc, CompleteReceipt, PayloadGzip)
VALUES ('DS-' + REPLICATE('1', 64), @run1, 'master_task_list', N'WEB_APP.FOCUS_MASTER_TASK_LIST', 1, 'ROWS', 1, REPLICATE('b', 64), REPLICATE('c', 64),
        REPLICATE('d', 64), '2026-10-26T09:41:00', CAST('{}' AS varbinary(max)), COMPRESS(CAST('{"row":1}' AS varbinary(max))));
BEGIN TRY
    EXEC focus.usp_CompleteSourceRun @run1, 'e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1', 0x7B7D, 1.5;
    THROW 59005, 'TEST FAILED: completed without cs_windows', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51107 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51107, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59006, @msg, 1; END;
END CATCH;

-- a failed mandatory dataset blocks completion; certified-empty cs_windows is acceptable
INSERT focus.SourceDataset (SourceDatasetId, SourceRunId, DatasetName, SourceObject, Mandatory, ReceiptStatus, RowsCaptured, QuerySha, SchemaSha,
                            ContentSha, CapturedAtUtc, CompleteReceipt, PayloadGzip)
VALUES ('DS-' + REPLICATE('2', 64), @run1, 'cs_windows', N'WEB_APP.FOCUS_CS_WINDOWS', 1, 'CERTIFIED_EMPTY', 0, REPLICATE('b', 64), REPLICATE('c', 64),
        REPLICATE('0', 64), '2026-10-26T09:41:00', CAST('{"certified":true}' AS varbinary(max)), NULL),
       ('DS-' + REPLICATE('3', 64), @run1, 'flow_budget', N'WEB_APP.FOCUS_FLOW_BUDGET', 1, 'FAILED', 0, REPLICATE('b', 64), REPLICATE('c', 64),
        REPLICATE('0', 64), '2026-10-26T09:41:00', CAST('{"error":"timeout"}' AS varbinary(max)), NULL);
BEGIN TRY
    EXEC focus.usp_CompleteSourceRun @run1, 'e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1', 0x7B7D, 1.5;
    THROW 59007, 'TEST FAILED: completed with a FAILED mandatory dataset', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51106 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51106, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59008, @msg, 1; END;
END CATCH;
DELETE focus.SourceDataset WHERE SourceDatasetId = 'DS-' + REPLICATE('3', 64);      -- allowed while CAPTURING
EXEC focus.usp_CompleteSourceRun @run1, 'e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1', 0x7B7D, 1.5;
EXEC focus.usp_CompleteSourceRun @run1, 'e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1', 0x7B7D, 1.5;   -- idempotent replay
PRINT 'PASS completion requires mandatory datasets and same-run cs_windows';

-- a COMPLETE run is sealed
BEGIN TRY
    INSERT focus.SourceDataset (SourceDatasetId, SourceRunId, DatasetName, SourceObject, Mandatory, ReceiptStatus, RowsCaptured, QuerySha, SchemaSha,
                                ContentSha, CapturedAtUtc, CompleteReceipt, PayloadGzip)
    VALUES ('DS-' + REPLICATE('4', 64), @run1, 'pnet_dag', N'WEB_APP.FOCUS_PNET_DAG', 0, 'CERTIFIED_EMPTY', 0, REPLICATE('b', 64), REPLICATE('c', 64),
            REPLICATE('0', 64), '2026-10-26T09:50:00', 0x7B7D, NULL);
    THROW 59009, 'TEST FAILED: inserted into a sealed run', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51110 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51110, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59010, @msg, 1; END;
END CATCH;
PRINT 'PASS sealed run rejects changes';

-- head: promote, replay, version conflict, forward-only, rejected never promotes
EXEC focus.usp_PromoteSourceHead @scope, @run1, 0, N'test', @v OUTPUT;
IF @v <> 1 THROW 59011, 'TEST FAILED: first promotion must give version 1', 1;
EXEC focus.usp_PromoteSourceHead @scope, @run1, 0, N'test', @v OUTPUT;
IF @v <> 1 THROW 59012, 'TEST FAILED: re-promoting the head is an idempotent replay', 1;

EXEC focus.usp_BeginSourceRun @run2, @scope, '2026-10-26:S1:early', 'FIXTURE', '2026-10-26T08:00:00', @pol, 'test-ref', N'test', @r OUTPUT;
INSERT focus.SourceDataset (SourceDatasetId, SourceRunId, DatasetName, SourceObject, Mandatory, ReceiptStatus, RowsCaptured, QuerySha, SchemaSha,
                            ContentSha, CapturedAtUtc, CompleteReceipt, PayloadGzip)
VALUES ('DS-' + REPLICATE('5', 64), @run2, 'cs_windows', N'WEB_APP.FOCUS_CS_WINDOWS', 1, 'CERTIFIED_EMPTY', 0, REPLICATE('b', 64), REPLICATE('c', 64),
        REPLICATE('0', 64), '2026-10-26T08:01:00', 0x7B7D, NULL);
EXEC focus.usp_CompleteSourceRun @run2, 'e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2', 0x7B7D, 0.5;
BEGIN TRY
    EXEC focus.usp_PromoteSourceHead @scope, @run2, 0, N'test', @v OUTPUT;
    THROW 59013, 'TEST FAILED: stale expected version accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51112 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51112, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59014, @msg, 1; END;
END CATCH;
BEGIN TRY
    EXEC focus.usp_PromoteSourceHead @scope, @run2, 1, N'test', @v OUTPUT;
    THROW 59015, 'TEST FAILED: head moved backwards in cutoff time', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51113 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51113, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59016, @msg, 1; END;
END CATCH;

EXEC focus.usp_BeginSourceRun @run3, @scope, '2026-10-26:S2:1', 'FIXTURE', '2026-10-26T18:10:00', @pol, 'test-ref', N'test', @r OUTPUT;
EXEC focus.usp_RejectSourceRun @run3, 'MANDATORY_DATASET_FAILED', 0x7B7D;
BEGIN TRY
    EXEC focus.usp_PromoteSourceHead @scope, @run3, 1, N'test', @v OUTPUT;
    THROW 59017, 'TEST FAILED: a rejected run became head', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51111 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51111, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59018, @msg, 1; END;
END CATCH;
IF (SELECT SourceRunId FROM focus.vSourceHead WHERE ScopeKey = @scope) <> @run1 THROW 59019, 'TEST FAILED: head changed after failures', 1;
PRINT 'PASS head promotion: replay, version conflict, forward-only, rejected never promotes';
