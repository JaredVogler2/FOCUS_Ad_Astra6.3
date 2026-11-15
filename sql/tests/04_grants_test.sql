-- 04_grants_test.sql — least privilege, proved by executing as a member of each role (A89, A98).
-- 229 = object permission denied; 230 = column permission denied.
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @msg nvarchar(4000), @n int;

IF USER_ID(N't_reader') IS NULL CREATE USER t_reader WITHOUT LOGIN;
IF USER_ID(N't_command') IS NULL CREATE USER t_command WITHOUT LOGIN;
IF USER_ID(N't_stager') IS NULL CREATE USER t_stager WITHOUT LOGIN;
IF USER_ID(N't_signer') IS NULL CREATE USER t_signer WITHOUT LOGIN;
IF USER_ID(N't_dispatcher') IS NULL CREATE USER t_dispatcher WITHOUT LOGIN;
ALTER ROLE focus_app_reader ADD MEMBER t_reader;
ALTER ROLE focus_app_command ADD MEMBER t_command;
ALTER ROLE focus_stager ADD MEMBER t_stager;
ALTER ROLE focus_signer ADD MEMBER t_signer;
ALTER ROLE focus_outbox_dispatcher ADD MEMBER t_dispatcher;

-- app reader: reads read models; cannot write, accept, or select payload bytes
EXECUTE AS USER = 't_reader';
SELECT @n = COUNT(*) FROM focus.vCurrentPlan;
SELECT @n = COUNT(*) FROM focus.PlanAssignment;
SELECT @n = COUNT(*) FROM focus.Snapshot WHERE CensusJobs >= 0;     -- non-payload columns are allowed
REVERT;
EXECUTE AS USER = 't_reader';
BEGIN TRY
    INSERT focus.WorkerRun (WorkerRunId, Kind, ScopeKey, IdempotencyKey, Role, Status, RequestedBy, RequestSha, RequestPayload, Version)
    VALUES ('WRK-' + REPLICATE('1', 64), 'schedule', N'x', 'k', 'app', 'queued', N'r', REPLICATE('1', 64), 0x7B7D, 1);
    REVERT; THROW 59301, 'TEST FAILED: app reader inserted a worker run', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_reader' REVERT;
    IF ERROR_NUMBER() <> 229 BEGIN SET @msg = CONCAT('TEST FAILED: expected 229, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59302, @msg, 1; END;
END CATCH;
EXECUTE AS USER = 't_reader';
BEGIN TRY
    SELECT @n = COUNT(*) FROM focus.Snapshot WHERE PayloadGzip IS NOT NULL;
    REVERT; THROW 59303, 'TEST FAILED: app reader selected snapshot payload bytes', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_reader' REVERT;
    IF ERROR_NUMBER() <> 230 BEGIN SET @msg = CONCAT('TEST FAILED: expected 230, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59304, @msg, 1; END;
END CATCH;
EXECUTE AS USER = 't_reader';
BEGIN TRY
    EXEC focus.usp_FinalizePlanAcceptance 'PLN-x', 0, '2026-10-26T00:00:00', @n OUTPUT;
    REVERT; THROW 59305, 'TEST FAILED: app reader executed an acceptance procedure', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_reader' REVERT;
    IF ERROR_NUMBER() <> 229 BEGIN SET @msg = CONCAT('TEST FAILED: expected 229, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59306, @msg, 1; END;
END CATCH;
PRINT 'PASS app reader: reads read models only; no writes, no payload bytes, no acceptance';

-- app command: enqueue and cancel only
EXECUTE AS USER = 't_command';
INSERT focus.WorkerRun (WorkerRunId, Kind, ScopeKey, IdempotencyKey, Role, Status, RequestedBy, RequestSha, RequestPayload, Version)
VALUES ('WRK-' + REPLICATE('2', 64), 'schedule', N'SITE=DEMO;PROGRAM=787', 'grant-test', 'app', 'queued', N'lead', REPLICATE('2', 64), 0x7B7D, 1);
UPDATE focus.WorkerRun SET CancelRequestedAtUtc = SYSUTCDATETIME() WHERE WorkerRunId = 'WRK-' + REPLICATE('2', 64);
REVERT;
EXECUTE AS USER = 't_command';
BEGIN TRY
    UPDATE focus.WorkerRun SET Status = 'completed', FinishedAtUtc = SYSUTCDATETIME() WHERE WorkerRunId = 'WRK-' + REPLICATE('2', 64);
    REVERT; THROW 59307, 'TEST FAILED: app command completed a worker run', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_command' REVERT;
    IF ERROR_NUMBER() <> 230 BEGIN SET @msg = CONCAT('TEST FAILED: expected 230, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59308, @msg, 1; END;
END CATCH;
PRINT 'PASS app command: enqueue and cancel only';

-- stager cannot accept; signer cannot stage (separation of duties)
EXECUTE AS USER = 't_stager';
BEGIN TRY
    EXEC focus.usp_AcceptPlan 'PLN-x', 'STG-x', 'VAL-x', N'x', 'EXECUTABLE', 'x', 'FOCUS_PLAN_V1', 'k', 0x01, 'x', N'x', 0x7B, NULL, NULL, N'[]', N'[]', '2026-10-26';
    REVERT; THROW 59309, 'TEST FAILED: stager executed acceptance', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_stager' REVERT;
    IF ERROR_NUMBER() <> 229 BEGIN SET @msg = CONCAT('TEST FAILED: expected 229, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59310, @msg, 1; END;
END CATCH;
DECLARE @r bit;
EXECUTE AS USER = 't_signer';
BEGIN TRY
    EXEC focus.usp_StagePlan 'STG-x', 'CND-x', N'x', 'EXECUTABLE', 'x', 'k', 'x', 0x00, '2026-10-26', @r OUTPUT;
    REVERT; THROW 59311, 'TEST FAILED: signer executed staging', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_signer' REVERT;
    IF ERROR_NUMBER() <> 229 BEGIN SET @msg = CONCAT('TEST FAILED: expected 229, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59312, @msg, 1; END;
END CATCH;
PRINT 'PASS stager and signer are separated';

-- outbox dispatcher: may mark delivered, nothing else
INSERT focus.Outbox (ScopeKey, DedupeKey, Topic, ContentSha, Payload) VALUES (N'SITE=DEMO;PROGRAM=787', 'test:outbox:grant', 'step.completed', REPLICATE('2', 64), 0x7B7D);
DECLARE @oid bigint = SCOPE_IDENTITY();
EXECUTE AS USER = 't_dispatcher';
UPDATE focus.Outbox SET DeliveredAtUtc = SYSUTCDATETIME(), DeliveredBy = 'dispatcher' WHERE OutboxId = @oid;
REVERT;
EXECUTE AS USER = 't_dispatcher';
BEGIN TRY
    UPDATE focus.Outbox SET Topic = 'x' WHERE OutboxId = @oid;
    REVERT; THROW 59313, 'TEST FAILED: dispatcher changed an event topic', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_dispatcher' REVERT;
    IF ERROR_NUMBER() <> 230 BEGIN SET @msg = CONCAT('TEST FAILED: expected 230, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59314, @msg, 1; END;
END CATCH;
PRINT 'PASS outbox dispatcher marks delivered only';
