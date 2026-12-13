-- 03_commitments_outbox_test.sql — delivery hysteresis persistence (A49/A50 in-DB parts) and outbox append-only rules.
-- requires: 01_source_runs_test.sql 02_publication_test.sql
-- (uses the accepted plan PLN-111…)
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @scope nvarchar(128) = N'SITE=DEMO;PROGRAM=787', @pln varchar(80) = 'PLN-' + REPLICATE('1', 64);
DECLARE @r bit, @msg nvarchar(4000);
DECLARE @evt varbinary(max) = CAST('{"line":1301,"kind":"COMMITMENT_ESTABLISHED"}' AS varbinary(max));
DECLARE @b64 varchar(max) = CAST(N'' AS xml).value('xs:base64Binary(sql:variable("@evt"))', 'varchar(max)');
DECLARE @events nvarchar(max) = CONCAT(N'[{"EventId":"EVT-', REPLICATE('1', 64), N'","DedupeKey":"commitment:1301:', @pln,
                                       N':established","EventType":"COMMITMENT_ESTABLISHED","ContentSha":"', focus.ufn_Sha256Hex(@evt),
                                       N'","PayloadB64":"', @b64, N'"}]');

EXEC focus.usp_RecordDeliveryObservation @scope, 1301, @pln, 0, 'ESTABLISHED', '2026-10-30', 0, NULL, NULL,
     '2026-10-30', '2026-10-30', NULL, 0, 0x7B7D, 0x7B7D, @events, '2026-10-26T09:51:00', @r OUTPUT;
IF @r <> 0 THROW 59201, 'TEST FAILED: first observation reported as replay', 1;
EXEC focus.usp_RecordDeliveryObservation @scope, 1301, @pln, 0, 'ESTABLISHED', '2026-10-30', 0, NULL, NULL,
     '2026-10-30', '2026-10-30', NULL, 0, 0x7B7D, 0x7B7D, @events, '2026-10-26T09:51:00', @r OUTPUT;
IF @r <> 1 THROW 59202, 'TEST FAILED: replay of the same accepted plan must be a no-op', 1;
IF (SELECT COUNT(*) FROM focus.Event WHERE ScopeKey = @scope AND EventType = 'COMMITMENT_ESTABLISHED') <> 1
    THROW 59203, 'TEST FAILED: replay duplicated the change event', 1;
IF (SELECT focus.ufn_Sha256Hex(Payload) FROM focus.Event WHERE EventId = 'EVT-' + REPLICATE('1', 64)) <> focus.ufn_Sha256Hex(@evt)
    THROW 59204, 'TEST FAILED: event payload bytes changed in transit', 1;
PRINT 'PASS delivery observation is atomic and replay-safe';

BEGIN TRY
    EXEC focus.usp_RecordDeliveryReceipt @scope, @pln, 2, 'abababababababababababababababababababababababababababababababab', 0x7B7D, '2026-10-26T09:52:00';
    THROW 59205, 'TEST FAILED: receipt accepted with a wrong aircraft count', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51405 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51405, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59206, @msg, 1; END;
END CATCH;
EXEC focus.usp_RecordDeliveryReceipt @scope, @pln, 1, 'abababababababababababababababababababababababababababababababab', 0x7B7D, '2026-10-26T09:52:00';
PRINT 'PASS delivery receipt requires every observation';
BEGIN TRY
    EXEC focus.usp_RecordDeliveryObservation @scope, 1302, @pln, 0, 'ESTABLISHED', '2026-10-30', 0, NULL, NULL,
         '2026-10-30', '2026-10-30', NULL, 0, 0x7B7D, 0x7B7D, '[]', '2026-10-26T09:52:01', @r OUTPUT;
    THROW 59213, 'TEST FAILED: observations appended after sealing', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51406 THROW;
END CATCH;
PRINT 'PASS sealed delivery receipt rejects a late aircraft';

-- outbox: delivered may be set once; nothing else changes; no deletes outside retention
INSERT focus.Outbox (ScopeKey, DedupeKey, Topic, ContentSha, Payload) VALUES (@scope, 'test:outbox:1', 'plan.accepted', REPLICATE('1', 64), 0x7B7D);
DECLARE @id bigint = SCOPE_IDENTITY();
UPDATE focus.Outbox SET DeliveredAtUtc = '2026-10-26T09:53:00', DeliveredBy = 'dispatcher-1' WHERE OutboxId = @id;
BEGIN TRY
    UPDATE focus.Outbox SET DeliveredAtUtc = '2026-10-26T09:54:00', DeliveredBy = 'dispatcher-2' WHERE OutboxId = @id;
    THROW 59207, 'TEST FAILED: delivered was set twice', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51010 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51010, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59208, @msg, 1; END;
END CATCH;
BEGIN TRY
    UPDATE focus.Outbox SET Topic = 'tampered' WHERE OutboxId = @id;
    THROW 59209, 'TEST FAILED: outbox topic changed', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51010 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51010, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59210, @msg, 1; END;
END CATCH;
BEGIN TRY
    DELETE focus.Outbox WHERE OutboxId = @id;
    THROW 59211, 'TEST FAILED: outbox row deleted outside retention', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51010 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51010, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59212, @msg, 1; END;
END CATCH;
PRINT 'PASS outbox is append-only; delivery marked once';
