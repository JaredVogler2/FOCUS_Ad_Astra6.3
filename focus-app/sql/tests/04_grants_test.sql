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
-- A signer must reconcile its own partially written projection on restart.
EXECUTE AS USER = 't_signer';
SELECT TOP (0) PlanId FROM focus.PlanAssignment;
SELECT TOP (0) PlanId FROM focus.PlanCrewMember;
SELECT TOP (0) PlanId FROM focus.PlanDuty;
SELECT TOP (0) PlanId FROM focus.PlanJobDisposition;
SELECT TOP (0) PlanId FROM focus.PlanAircraftOutcome;
SELECT TOP (0) PlanId FROM focus.CommitmentResult;
SELECT TOP (0) PlanId FROM focus.PlanProjectionManifest;
REVERT;
PRINT 'PASS stager and signer are separated and signer can reconcile projection rows';

-- SM-01: validate the exact accepted incumbent under the stager identity.
EXECUTE AS USER = 't_stager';
SELECT TOP (0) ScopeKey, Purpose, PlanId, HeadVersion, Signature, PayloadGzip FROM focus.vIncumbentAtHead;
BEGIN TRY
    SELECT @n = COUNT(PlanId) FROM focus.PlanHead;
    REVERT; THROW 59329, 'TEST FAILED: stager selected PlanHead directly', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_stager' REVERT;
    IF ERROR_NUMBER() <> 229 THROW;
END CATCH;
EXECUTE AS USER = 't_stager';
BEGIN TRY
    SELECT @n = COUNT(PlanId) FROM focus.PublishedPlan;
    REVERT; THROW 59330, 'TEST FAILED: stager selected PublishedPlan directly', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_stager' REVERT;
    IF ERROR_NUMBER() <> 229 THROW;
END CATCH;
EXECUTE AS USER = 't_reader';
BEGIN TRY
    SELECT @n = COUNT(PlanId) FROM focus.vIncumbentAtHead;
    REVERT; THROW 59331, 'TEST FAILED: web reader selected the incumbent payload view', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_reader' REVERT;
    IF ERROR_NUMBER() <> 229 THROW;
END CATCH;
PRINT 'PASS stager reads the signed incumbent through the view only, web reader denied';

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

-- positive and negative EXECUTE checks for every role (a silently dropped grant must fail here)
IF USER_ID(N't_evaluator') IS NULL CREATE USER t_evaluator WITHOUT LOGIN;
IF USER_ID(N't_pipeline') IS NULL CREATE USER t_pipeline WITHOUT LOGIN;
IF USER_ID(N't_source') IS NULL CREATE USER t_source WITHOUT LOGIN;
IF USER_ID(N't_retention') IS NULL CREATE USER t_retention WITHOUT LOGIN;
IF USER_ID(N't_gridiron') IS NULL CREATE USER t_gridiron WITHOUT LOGIN;
ALTER ROLE focus_evaluator ADD MEMBER t_evaluator;
ALTER ROLE focus_pipeline_worker ADD MEMBER t_pipeline;
ALTER ROLE focus_source_worker ADD MEMBER t_source;
ALTER ROLE focus_retention ADD MEMBER t_retention;
ALTER ROLE focus_gridiron_worker ADD MEMBER t_gridiron;

-- P16-09: admission freezes the incumbent reference without access to signed bytes.
EXECUTE AS USER = 't_source';
SELECT TOP (0) ScopeKey, Purpose, PlanId FROM focus.PlanHead;
IF ISNULL(HAS_PERMS_BY_NAME(N'focus.PlanHead', 'OBJECT', 'SELECT', N'Version', 'COLUMN'), 1) <> 0
   OR ISNULL(HAS_PERMS_BY_NAME(N'focus.PlanHead', 'OBJECT', 'SELECT', N'AcceptedAtUtc', 'COLUMN'), 1) <> 0
   OR ISNULL(HAS_PERMS_BY_NAME(N'focus.PlanHead', 'OBJECT', 'SELECT', N'UpdatedAtUtc', 'COLUMN'), 1) <> 0
BEGIN
    REVERT; THROW 59332, 'TEST FAILED: source can read head data beyond the plan reference', 1;
END;
BEGIN TRY
    SELECT @n = COUNT(PlanId) FROM focus.vIncumbentAtHead;
    REVERT; THROW 59333, 'TEST FAILED: source selected the incumbent payload view', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_source' REVERT;
    IF ERROR_NUMBER() <> 229 THROW;
END CATCH;
EXECUTE AS USER = 't_source';
BEGIN TRY
    SELECT @n = COUNT(PlanId) FROM focus.PublishedPlan;
    REVERT; THROW 59334, 'TEST FAILED: source selected PublishedPlan directly', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_source' REVERT;
    IF ERROR_NUMBER() <> 229 THROW;
END CATCH;
PRINT 'PASS source worker reads only the accepted plan reference';

DECLARE @checks TABLE (Seq int IDENTITY, UserName sysname, ObjectName nvarchar(256), Expected bit);
INSERT @checks (UserName, ObjectName, Expected) VALUES
 (N't_evaluator', N'focus.usp_AppendEvaluation', 1), (N't_evaluator', N'focus.usp_UpsertTeamShiftPerformance', 1),
 (N't_evaluator', N'focus.usp_AppendEvents', 1), (N't_evaluator', N'focus.usp_RecordClaim', 1),
 (N't_evaluator', N'focus.usp_RecordExcusalDecision', 1), (N't_evaluator', N'focus.usp_RecordObservationRun', 1),
 (N't_evaluator', N'focus.usp_RecordAmendment', 1), (N't_evaluator', N'focus.usp_AcceptPlan', 0),
 (N't_pipeline', N'focus.usp_RecordValidation', 1), (N't_pipeline', N'focus.usp_InsertScenarioSnapshot', 1),
 (N't_pipeline', N'focus.usp_StagePlan', 0), (N't_pipeline', N'focus.usp_AcceptPlan', 0),
 (N't_stager', N'focus.usp_StagePlan', 1), (N't_stager', N'focus.usp_ReadPlanStage', 1), (N't_stager', N'focus.usp_RecordValidation', 1),
 (N't_stager', N'focus.usp_FinalizePlanAcceptance', 0),
 (N't_signer', N'focus.usp_AcceptPlan', 1), (N't_signer', N'focus.usp_FinalizePlanAcceptance', 1),
 (N't_signer', N'focus.usp_RecordDeliveryObservation', 1), (N't_signer', N'focus.usp_RecordDeliveryReceipt', 1),
 (N't_signer', N'focus.usp_StagePlan', 0), (N't_signer', N'focus.usp_ReadPlanStage', 0),
 (N't_source', N'focus.usp_BeginSourceRun', 1), (N't_source', N'focus.usp_CompleteSourceRun', 1),
 (N't_source', N'focus.usp_PromoteSourceHead', 1), (N't_source', N'focus.usp_AcceptPlan', 0),
 (N't_retention', N'focus.usp_PurgeEvaluationEvidence', 1), (N't_retention', N'focus.usp_PurgePlanReadModel', 1),
 (N't_retention', N'focus.usp_AcceptPlan', 0),
 (N't_gridiron', N'focus.usp_AppendEvaluation', 0),
 (N't_reader', N'focus.usp_AcceptPlan', 0), (N't_command', N'focus.usp_StagePlan', 0);
DECLARE @seq int = 1, @max int = (SELECT MAX(Seq) FROM @checks), @u sysname, @o nvarchar(256), @exp bit, @has int;
WHILE @seq <= @max
BEGIN
    SELECT @u = UserName, @o = ObjectName, @exp = Expected FROM @checks WHERE Seq = @seq;
    IF OBJECT_ID(@o) IS NULL BEGIN SET @msg = CONCAT('TEST FAILED: procedure missing: ', @o); THROW 59315, @msg, 1; END;
    EXECUTE AS USER = @u;
    SET @has = HAS_PERMS_BY_NAME(@o, 'OBJECT', 'EXECUTE');
    REVERT;
    IF ISNULL(@has, 0) <> @exp
    BEGIN
        SET @msg = CONCAT('TEST FAILED: ', @u, ' EXECUTE ', @o, ' expected ', @exp, ' got ', ISNULL(@has, 0));
        THROW 59316, @msg, 1;
    END;
    SET @seq += 1;
END;
-- the signer projects from the signed payload and cannot read snapshot payload bytes (A143)
EXECUTE AS USER = 't_signer';
BEGIN TRY
    SELECT @n = COUNT(*) FROM focus.Snapshot WHERE PayloadGzip IS NOT NULL;
    REVERT; THROW 59317, 'TEST FAILED: signer selected snapshot payload bytes', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() = 't_signer' REVERT;
    IF ERROR_NUMBER() <> 230 BEGIN SET @msg = CONCAT('TEST FAILED: expected 230, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59318, @msg, 1; END;
END CATCH;
PRINT 'PASS every role can execute exactly its procedures; the signer cannot read snapshot payload bytes';
GO

-- P20-02: the login can call control procedures but only act for the role on
-- the locked row. A failed hard need blocks dependents across role boundaries.
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @pid varchar(80) = 'PIP-' + REPLICATE('8',64), @zero char(64) = focus.ufn_Sha256Hex(0x),
        @out char(64) = focus.ufn_Sha256Hex(0x7B7D), @scope nvarchar(128) = N'SITE=DEMO;PROGRAM=CONTROL_TEST',
        @week nvarchar(max) = N'[{"topic":"gridiron.week.closed","dedupe_key":"gridiron.week.closed:GWK-1111111111111111111111111111111111111111111111111111111111111111:1","payload_b64":"e30="}]',
        @steps nvarchar(max) = N'[
          {"step":"sign_ok","ordinal":1,"role":"signer","needs":[]},
          {"step":"stage","ordinal":2,"role":"stager","needs":[]},
          {"step":"sign","ordinal":3,"role":"signer","needs":["stage"]},
          {"step":"project","ordinal":4,"role":"app","needs":["sign"]},
          {"step":"week","ordinal":5,"role":"gridiron","needs":[]}]';
EXECUTE AS USER = 't_signer';
EXEC focus.usp_EnsurePipelineRun @pid,@scope,'control','2026-10-26',1,'2026-10-26T10:00:00','2026-10-26T09:40:00','AUTO',20,0x7B7D,'test',@steps;
EXEC focus.usp_ClaimPipelineStep @pid,'sign_ok',1,'signer',300,@zero,3;
EXEC focus.usp_CompletePipelineStep @pid,'sign_ok',2,'signer',@out,0x7B7D,17;
REVERT;
IF NOT EXISTS (SELECT 1 FROM focus.PipelineStep WHERE PipelineId=@pid AND Step='sign_ok'
               AND Status='completed' AND OutputSha=@out AND ReceiptPayload=0x7B7D AND LeaseOwner IS NULL)
    THROW 59319, 'TEST FAILED: signer could not complete signer step', 1;
EXECUTE AS USER = 't_signer';
BEGIN TRY
    EXEC focus.usp_ClaimPipelineStep @pid,'stage',1,'signer',300,@zero,3;
    THROW 59320, 'TEST FAILED: signer claimed stager step', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    REVERT;
    IF ERROR_NUMBER() <> 51021 THROW;
END CATCH;
EXECUTE AS USER = 't_signer';
BEGIN TRY
    UPDATE focus.PipelineStep SET Status='failed' WHERE PipelineId=@pid AND Step='stage';
    THROW 59321, 'TEST FAILED: direct UPDATE on PipelineStep by signer', 1;
END TRY
BEGIN CATCH
    REVERT;
    IF ERROR_NUMBER() NOT IN (229,230) THROW;
END CATCH;
PRINT 'PASS signer completes its step, cannot claim another role or directly update pipeline steps';

EXECUTE AS USER = 't_stager';
EXEC focus.usp_ClaimPipelineStep @pid,'stage',1,'stager',300,@zero,3;
BEGIN TRY
    EXEC focus.usp_CompletePipelineStep @pid,'stage',2,'stager',@out,0x7B7D,17,@DomainEventsJson=@week;
    THROW 59322, 'TEST FAILED: stager emitted Gridiron event', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    REVERT;
    IF ERROR_NUMBER() <> 51030 THROW;
END CATCH;
IF EXISTS (SELECT 1 FROM focus.Outbox WHERE ScopeKey=@scope AND (Topic='gridiron.week.closed' OR DedupeKey LIKE '%:stage'))
    THROW 59323, 'TEST FAILED: refused completion leaked an outbox event', 1;
EXECUTE AS USER = 't_stager';
EXEC focus.usp_FailPipelineStep @pid,'stage',2,'stager','STAGE_REJECTED',0,3;
REVERT;
IF (SELECT COUNT(*) FROM focus.PipelineStep WHERE PipelineId=@pid AND Step IN ('sign','project')
    AND Status='blocked' AND ErrorCode='stage') <> 2
    THROW 59324, 'TEST FAILED: terminal refusal did not block all hard dependents', 1;
PRINT 'PASS failed step blocks its direct and indirect hard dependents only';

EXECUTE AS USER = 't_gridiron';
EXEC focus.usp_ClaimPipelineStep @pid,'week',1,'weekly',300,@zero,3;
EXEC focus.usp_CompletePipelineStep @pid,'week',2,'weekly',@out,0x7B7D,22,@DomainEventsJson=@week;
EXEC focus.usp_CompletePipelineStep @pid,'week',2,'weekly',@out,0x7B7D,22,@DomainEventsJson=@week;
REVERT;
IF (SELECT COUNT(*) FROM focus.Outbox WHERE ScopeKey=@scope AND Topic='gridiron.week.closed'
    AND DedupeKey='gridiron.week.closed:GWK-1111111111111111111111111111111111111111111111111111111111111111:1' AND ContentSha=@out AND Payload=0x7B7D) <> 1
    OR (SELECT COUNT(*) FROM focus.Outbox WHERE ScopeKey=@scope AND Topic='step.completed') <> 2
    THROW 59325, 'TEST FAILED: incorrect number or bytes of step and week events', 1;
PRINT 'PASS registered Gridiron event and step receipt commit once, stager cannot emit a domain event';

-- The source account has no SELECT on WorkerRun. It can claim and finish
-- only its own command and receives only the lease facts in the claim result.
DECLARE @worker varchar(80)='WRK-' + REPLICATE('8',64);
INSERT focus.WorkerRun (WorkerRunId,Kind,ScopeKey,IdempotencyKey,Role,Status,RequestedBy,RequestSha,RequestPayload,Version)
VALUES (@worker,'acquire',@scope,'control-source','source','queued',N'operator',@out,0x7B7D,1);
EXECUTE AS USER = 't_signer';
BEGIN TRY
    EXEC focus.usp_ClaimWorkerRun @worker,1,'signer',300,@scope,'source';
    THROW 59326, 'TEST FAILED: signer claimed command of another role', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    REVERT;
    IF ERROR_NUMBER() <> 51013 THROW;
END CATCH;
EXECUTE AS USER = 't_source';
IF HAS_PERMS_BY_NAME(N'focus.WorkerRun','OBJECT','SELECT')=1
    THROW 59327, 'TEST FAILED: source has direct command queue access', 1;
EXEC focus.usp_ClaimWorkerRun @worker,1,'source',300,@scope,'source';
EXEC focus.usp_FinishWorkerRun @worker,2,'source','completed',@out,0x7B7D,NULL,@scope,'source';
REVERT;
IF NOT EXISTS (SELECT 1 FROM focus.WorkerRun WHERE WorkerRunId=@worker AND Status='completed'
               AND Version=3 AND ResultReceipt=0x7B7D AND Attempts=1 AND LeaseOwner IS NULL)
    THROW 59328, 'TEST FAILED: source did not claim and finish its own command', 1;
PRINT 'PASS source claims and finishes its own command with no direct queue access';
