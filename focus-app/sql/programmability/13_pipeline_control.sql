-- Pipeline and command ownership (P20-02). Callers use their own database user.
-- Mutations take a lock on the run first, so a claim cannot race a failure
-- cascade or observe only part of a receipt plus its outbox events.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- StepsJson is an ordered registry projection: [{step,ordinal,role,needs}].
-- Only hard dependencies are persisted. The worker checks StepSpec.after.
CREATE OR ALTER PROCEDURE focus.usp_EnsurePipelineRun
    @PipelineId varchar(80), @ScopeKey nvarchar(128), @IdempotencyKey varchar(128),
    @TargetShiftDate date, @TargetShiftNumber tinyint, @TargetShiftStartUtc datetime2(6),
    @CutoffUtc datetime2(6), @Mode varchar(16), @BudgetMinutes int,
    @RequestPayload varbinary(max), @CodeRef varchar(80), @StepsJson nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @existing varchar(80), @original varbinary(max);
    SELECT @existing = PipelineId, @original = RequestPayload
      FROM focus.PipelineRun WITH (UPDLOCK,HOLDLOCK)
     WHERE ScopeKey = @ScopeKey AND IdempotencyKey = @IdempotencyKey;
    IF @existing IS NOT NULL
    BEGIN
        IF @existing <> @PipelineId OR @RequestPayload IS NULL OR @original <> @RequestPayload
            OR DATALENGTH(@original) <> DATALENGTH(@RequestPayload)
            THROW 51020, 'IDEMPOTENCY_CONFLICT', 1;
        COMMIT TRANSACTION;
        SELECT CAST(1 AS bit) AS Replayed;
        RETURN;
    END;
    IF EXISTS (SELECT 1 FROM focus.PipelineRun WHERE PipelineId = @PipelineId)
        THROW 51020, 'IDEMPOTENCY_CONFLICT', 1;
    IF ISNULL(ISJSON(@StepsJson, ARRAY),0) <> 1 OR @RequestPayload IS NULL
       OR DATALENGTH(@PipelineId) <> 68 OR LEFT(@PipelineId,4) COLLATE Latin1_General_100_BIN2 <> 'PIP-'
       OR SUBSTRING(@PipelineId,5,64) COLLATE Latin1_General_100_BIN2 LIKE '%[^a-f0-9]%'
        THROW 51001, 'INVALID_PIPELINE_INPUT', 1;

    DECLARE @steps TABLE (Step nvarchar(4000), Ordinal int, Role nvarchar(4000), NeedsJson nvarchar(max));
    INSERT @steps SELECT Step, Ordinal, Role, NeedsJson
      FROM OPENJSON(@StepsJson)
      WITH (Step nvarchar(4000) '$.step', Ordinal int '$.ordinal', Role nvarchar(4000) '$.role',
            NeedsJson nvarchar(max) '$.needs' AS JSON);
    IF NOT EXISTS (SELECT 1 FROM @steps)
       OR EXISTS (SELECT 1 FROM @steps WHERE Step IS NULL OR DATALENGTH(Step) NOT BETWEEN 2 AND 64
            OR Step COLLATE Latin1_General_100_BIN2 NOT LIKE '[a-z]%'
            OR Step COLLATE Latin1_General_100_BIN2 LIKE '%[^a-z0-9_]%'
            OR Ordinal IS NULL OR Ordinal < 0 OR Role IS NULL
            OR Role COLLATE Latin1_General_100_BIN2 NOT IN ('app','source','signer','stager','evaluator','retention','gridiron')
            OR ISNULL(ISJSON(NeedsJson, ARRAY),0) <> 1 OR DATALENGTH(NeedsJson) > 800)
       OR EXISTS (SELECT Step FROM @steps GROUP BY Step HAVING COUNT(*) > 1)
       OR EXISTS (SELECT Ordinal FROM @steps GROUP BY Ordinal HAVING COUNT(*) > 1)
        THROW 51001, 'INVALID_PIPELINE_INPUT', 1;
    IF EXISTS (SELECT 1 FROM @steps s CROSS APPLY OPENJSON(s.NeedsJson) n
               LEFT JOIN @steps d ON d.Step = n.value AND d.Ordinal < s.Ordinal
               WHERE d.Step IS NULL OR n.type <> 1)
        THROW 51001, 'INVALID_PIPELINE_INPUT', 1;
    INSERT focus.PipelineRun
        (PipelineId, ScopeKey, IdempotencyKey, TargetShiftDate, TargetShiftNumber, TargetShiftStartUtc,
         CutoffUtc, Mode, Status, BudgetMinutes, RequestPayload, CodeRef)
    VALUES (@PipelineId, @ScopeKey, @IdempotencyKey, @TargetShiftDate, @TargetShiftNumber,
            @TargetShiftStartUtc, @CutoffUtc, @Mode, 'pending', @BudgetMinutes, @RequestPayload, @CodeRef);
    INSERT focus.PipelineStep (PipelineId, Step, Ordinal, Role, NeedsJson, Status, Attempts, Version, UpdatedAtUtc)
    SELECT @PipelineId, Step, Ordinal, Role, NeedsJson, 'pending', 0, 1, SYSUTCDATETIME() FROM @steps;
    COMMIT TRANSACTION;
    SELECT CAST(0 AS bit) AS Replayed;
END;
GO

CREATE OR ALTER PROCEDURE focus.usp_ClaimPipelineStep
    @PipelineId varchar(80), @Step varchar(32), @ExpectedVersion bigint, @LeaseOwner varchar(128),
    @LeaseSeconds int, @InputSha char(64), @MaxAttempts int
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @role varchar(16), @status varchar(16), @version bigint, @attempts int,
            @until datetime2(6), @needs nvarchar(400), @error varchar(64), @run varchar(80);
    SELECT @run = PipelineId FROM focus.PipelineRun WITH (UPDLOCK,HOLDLOCK) WHERE PipelineId = @PipelineId;
    SELECT @role = Role, @status = Status, @version = Version, @until = LeaseUntilUtc,
           @attempts = Attempts, @needs = NeedsJson, @error = ErrorCode
      FROM focus.PipelineStep WITH (UPDLOCK,HOLDLOCK) WHERE PipelineId = @PipelineId AND Step = @Step;
    IF @role IS NULL THROW 51023, 'CONTENDED', 1;
    DECLARE @required sysname = CASE @role
        WHEN 'source' THEN 'focus_source_worker' WHEN 'app' THEN 'focus_pipeline_worker'
        WHEN 'stager' THEN 'focus_stager' WHEN 'signer' THEN 'focus_signer'
        WHEN 'evaluator' THEN 'focus_evaluator' WHEN 'retention' THEN 'focus_retention'
        WHEN 'gridiron' THEN 'focus_gridiron_worker' END;
    IF ISNULL(IS_ROLEMEMBER(@required),0) <> 1 AND ISNULL(IS_MEMBER('db_owner'),0) <> 1
        THROW 51021, 'ROLE_MISMATCH', 1;
    DECLARE @now datetime2(6) = SYSUTCDATETIME();
    IF @status = 'completed' THROW 51027, 'ALREADY_COMPLETED', 1;
    IF @status = 'failed' AND @error = 'EXHAUSTED' THROW 51026, 'EXHAUSTED', 1;
    IF @status IN ('blocked','failed') THROW 51025, 'BLOCKED', 1;
    IF @status = 'running' AND @until >= @now THROW 51024, 'LEASED', 1;
    IF @version <> @ExpectedVersion OR @ExpectedVersion IS NULL THROW 51023, 'CONTENDED', 1;
    IF ISNULL(@LeaseSeconds,0) <= 0 OR NULLIF(@LeaseOwner,'') IS NULL OR ISNULL(@MaxAttempts,0) NOT BETWEEN 1 AND 10
        THROW 51028, 'INVALID_PIPELINE_INPUT', 1;
    IF @attempts >= @MaxAttempts THROW 51026, 'EXHAUSTED', 1;

    -- P20-06: concatenation of lowercase ASCII digests in needs order, including SHA256('') at roots.
    DECLARE @outputs varchar(max), @missing int;
    SELECT @missing = COUNT(*) - COUNT(s.OutputSha),
           @outputs = STRING_AGG(CONVERT(varchar(max),s.OutputSha),'') WITHIN GROUP (ORDER BY CONVERT(int,n.[key]))
      FROM OPENJSON(@needs) n LEFT JOIN focus.PipelineStep s
        ON s.PipelineId = @PipelineId AND s.Step = n.value AND s.Status = 'completed';
    IF @missing <> 0 THROW 51025, 'BLOCKED', 1;
    IF @InputSha IS NULL OR @InputSha COLLATE Latin1_General_100_BIN2 <> focus.ufn_Sha256Hex(CONVERT(varbinary(max),ISNULL(@outputs,'')))
        THROW 51029, 'PAYLOAD_SHA_MISMATCH', 1;

    UPDATE focus.PipelineStep SET Status = 'running', LeaseOwner = @LeaseOwner, LeaseUntilUtc = DATEADD(second,@LeaseSeconds,@now),
           Attempts = Attempts+1, Version = Version+1, StartedAtUtc = ISNULL(StartedAtUtc,@now),
           UpdatedAtUtc = @now, InputSha = @InputSha, ErrorCode = NULL
     WHERE PipelineId = @PipelineId AND Step = @Step AND Version = @ExpectedVersion
       AND (Status = 'pending' OR (Status = 'running' AND LeaseUntilUtc < @now));
    IF @@ROWCOUNT <> 1 THROW 51023, 'CONTENDED', 1;
    UPDATE focus.PipelineRun SET Status = 'running' WHERE PipelineId = @PipelineId AND Status = 'pending';
    COMMIT TRANSACTION;
END;
GO

-- An output digest can refer to a large artifact. The outbox carries IDs and
-- this digest only. DomainEventsJson is [{topic,dedupe_key,payload_b64}].
CREATE OR ALTER PROCEDURE focus.usp_CompletePipelineStep
    @PipelineId varchar(80), @Step varchar(32), @ExpectedVersion bigint, @LeaseOwner varchar(128),
    @OutputSha char(64), @ReceiptPayload varbinary(max), @DurationMs int,
    @RunStatus varchar(16) = NULL, @SourceRunId varchar(80) = NULL, @ExecutablePlanId varchar(80) = NULL,
    @ForecastPlanId varchar(80) = NULL, @WindowMinutesUsed decimal(9,2) = NULL, @WithinBudget bit = NULL,
    @AcceptedAfterShiftStart bit = NULL, @CostSteeringExecutable varchar(8) = NULL, @CostSteeringForecast varchar(8) = NULL,
    @StatusReportSha char(64) = NULL, @StatusReport varbinary(max) = NULL, @CompletedAtUtc datetime2(6) = NULL,
    @DomainEventsJson nvarchar(max) = N'[]'
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @role varchar(16), @scope nvarchar(128), @status varchar(16), @original char(64), @receipt varbinary(max);
    SELECT @scope = ScopeKey FROM focus.PipelineRun WITH (UPDLOCK,HOLDLOCK) WHERE PipelineId = @PipelineId;
    SELECT @role = Role, @status = Status, @original = OutputSha, @receipt = ReceiptPayload
      FROM focus.PipelineStep WITH (UPDLOCK,HOLDLOCK) WHERE PipelineId = @PipelineId AND Step = @Step;
    IF @role IS NULL THROW 51002, 'CONTENDED', 1;
    DECLARE @required sysname = CASE @role
        WHEN 'source' THEN 'focus_source_worker' WHEN 'app' THEN 'focus_pipeline_worker'
        WHEN 'stager' THEN 'focus_stager' WHEN 'signer' THEN 'focus_signer'
        WHEN 'evaluator' THEN 'focus_evaluator' WHEN 'retention' THEN 'focus_retention'
        WHEN 'gridiron' THEN 'focus_gridiron_worker' END;
    IF ISNULL(IS_ROLEMEMBER(@required),0) <> 1 AND ISNULL(IS_MEMBER('db_owner'),0) <> 1
        THROW 51003, 'ROLE_MISMATCH', 1;
    IF @ReceiptPayload IS NULL OR @OutputSha IS NULL OR @OutputSha COLLATE Latin1_General_100_BIN2 LIKE '%[^a-f0-9]%'
       OR ISNULL(@DurationMs,-1) < 0 THROW 51004, 'INVALID_PIPELINE_INPUT', 1;
    IF (@StatusReport IS NULL AND @StatusReportSha IS NOT NULL)
       OR (@StatusReport IS NOT NULL AND (@StatusReportSha IS NULL OR @StatusReportSha <> focus.ufn_Sha256Hex(@StatusReport)))
        THROW 51005, 'PAYLOAD_SHA_MISMATCH', 1;

    IF ISNULL(ISJSON(@DomainEventsJson,ARRAY),0) <> 1 THROW 51030, 'DOMAIN_EVENT_NOT_ALLOWED', 1;
    DECLARE @events TABLE (Topic nvarchar(4000), DedupeKey nvarchar(4000), PayloadB64 varchar(max));
    INSERT @events SELECT Topic, DedupeKey, PayloadB64 FROM OPENJSON(@DomainEventsJson)
      WITH (Topic nvarchar(4000) '$.topic', DedupeKey nvarchar(4000) '$.dedupe_key', PayloadB64 varchar(max) '$.payload_b64');
    IF EXISTS (SELECT 1 FROM @events WHERE @role <> 'gridiron' OR Topic IS NULL
               OR Topic COLLATE Latin1_General_100_BIN2 <> N'gridiron.week.closed' OR DedupeKey IS NULL
               OR DATALENGTH(DedupeKey) > 512 OR DedupeKey COLLATE Latin1_General_100_BIN2 NOT LIKE N'gridiron.week.closed:_%:_%'
               OR DedupeKey COLLATE Latin1_General_100_BIN2 LIKE N'%[^a-zA-Z0-9._:-]%' OR NULLIF(PayloadB64,'') IS NULL)
        THROW 51030, 'DOMAIN_EVENT_NOT_ALLOWED', 1;
    IF @status = 'completed'
    BEGIN
        IF @original <> @OutputSha OR @receipt <> @ReceiptPayload OR DATALENGTH(@receipt) <> DATALENGTH(@ReceiptPayload)
            THROW 51006, 'IDEMPOTENCY_CONFLICT', 1;
        COMMIT TRANSACTION;
        RETURN;
    END;

    DECLARE @now datetime2(6) = SYSUTCDATETIME();
    UPDATE focus.PipelineStep
       SET Status = 'completed', OutputSha = @OutputSha, ReceiptPayload = @ReceiptPayload, FinishedAtUtc = @now,
           UpdatedAtUtc = @now, DurationMs = @DurationMs, LeaseOwner = NULL, LeaseUntilUtc = NULL, Version = Version+1
     WHERE PipelineId = @PipelineId AND Step = @Step AND Status = 'running' AND Version = @ExpectedVersion
       AND LeaseOwner COLLATE Latin1_General_100_BIN2 = @LeaseOwner
       AND DATALENGTH(LeaseOwner) = DATALENGTH(@LeaseOwner) AND LeaseUntilUtc >= @now;
    IF @@ROWCOUNT <> 1 THROW 51022, 'LEASE_LOST', 1;
    UPDATE focus.PipelineRun SET Status = ISNULL(@RunStatus,Status),
           SourceRunId = ISNULL(@SourceRunId,SourceRunId), ExecutablePlanId = ISNULL(@ExecutablePlanId,ExecutablePlanId),
           ForecastPlanId = ISNULL(@ForecastPlanId,ForecastPlanId), WindowMinutesUsed = ISNULL(@WindowMinutesUsed,WindowMinutesUsed),
           WithinBudget = ISNULL(@WithinBudget,WithinBudget), AcceptedAfterShiftStart = ISNULL(@AcceptedAfterShiftStart,AcceptedAfterShiftStart),
           CostSteeringExecutable = ISNULL(@CostSteeringExecutable,CostSteeringExecutable),
           CostSteeringForecast = ISNULL(@CostSteeringForecast,CostSteeringForecast),
           StatusReportSha = ISNULL(@StatusReportSha,StatusReportSha), StatusReport = ISNULL(@StatusReport,StatusReport),
           CompletedAtUtc = ISNULL(@CompletedAtUtc,CompletedAtUtc)
     WHERE PipelineId = @PipelineId;

    DECLARE @event varbinary(max) = CONVERT(varbinary(max),CONCAT('{"output_sha":"',@OutputSha,
                            '","pipeline_id":"',@PipelineId,'","step":"',@Step,'"}'));
    INSERT focus.Outbox (ScopeKey,DedupeKey,Topic,ContentSha,Payload)
    VALUES (@scope,CONCAT('pipeline:',@PipelineId,':',@Step),'step.completed',focus.ufn_Sha256Hex(@event),@event);
    ;WITH events AS (
        SELECT DedupeKey, PayloadB64, ROW_NUMBER() OVER (PARTITION BY DedupeKey ORDER BY PayloadB64) AS Seq
          FROM @events
    )
    INSERT focus.Outbox (ScopeKey,DedupeKey,Topic,ContentSha,Payload)
    SELECT @scope,e.DedupeKey,'gridiron.week.closed',focus.ufn_Sha256Hex(b.Payload),b.Payload
      FROM events e CROSS APPLY (SELECT focus.ufn_Base64ToBinary(e.PayloadB64) AS Payload) b
     WHERE e.Seq = 1 AND NOT EXISTS (SELECT 1 FROM focus.Outbox o WITH (UPDLOCK,HOLDLOCK)
                                    WHERE o.ScopeKey = @scope AND o.DedupeKey = CONVERT(varchar(256),e.DedupeKey));
    COMMIT TRANSACTION;
END;
GO

CREATE OR ALTER PROCEDURE focus.usp_FailPipelineStep
    @PipelineId varchar(80), @Step varchar(32), @ExpectedVersion bigint, @LeaseOwner varchar(128),
    @ErrorCode varchar(64), @Retryable bit, @MaxAttempts int
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @role varchar(16), @attempts int, @run varchar(80);
    SELECT @run = PipelineId FROM focus.PipelineRun WITH (UPDLOCK,HOLDLOCK) WHERE PipelineId = @PipelineId;
    SELECT @role = Role, @attempts = Attempts FROM focus.PipelineStep WITH (UPDLOCK,HOLDLOCK)
     WHERE PipelineId = @PipelineId AND Step = @Step;
    IF @role IS NULL THROW 51007, 'CONTENDED', 1;
    DECLARE @required sysname = CASE @role
        WHEN 'source' THEN 'focus_source_worker' WHEN 'app' THEN 'focus_pipeline_worker'
        WHEN 'stager' THEN 'focus_stager' WHEN 'signer' THEN 'focus_signer'
        WHEN 'evaluator' THEN 'focus_evaluator' WHEN 'retention' THEN 'focus_retention'
        WHEN 'gridiron' THEN 'focus_gridiron_worker' END;
    IF ISNULL(IS_ROLEMEMBER(@required),0) <> 1 AND ISNULL(IS_MEMBER('db_owner'),0) <> 1
        THROW 51008, 'ROLE_MISMATCH', 1;
    IF ISNULL(@MaxAttempts,0) NOT BETWEEN 1 AND 10 OR NULLIF(@ErrorCode,'') IS NULL OR @Retryable IS NULL
        THROW 51009, 'INVALID_PIPELINE_INPUT', 1;
    DECLARE @now datetime2(6) = SYSUTCDATETIME(),
            @terminal bit = CASE WHEN @Retryable = 1 AND @attempts < @MaxAttempts THEN 0 ELSE 1 END;
    UPDATE focus.PipelineStep
       SET Status = CASE WHEN @terminal = 1 THEN 'failed' ELSE 'pending' END,
           ErrorCode = CASE WHEN @Retryable = 1 AND @terminal = 1 THEN 'EXHAUSTED' ELSE @ErrorCode END,
           FinishedAtUtc = CASE WHEN @terminal = 1 THEN @now END, UpdatedAtUtc = @now,
           LeaseOwner = NULL, LeaseUntilUtc = NULL, Version = Version+1
     WHERE PipelineId = @PipelineId AND Step = @Step AND Status = 'running' AND Version = @ExpectedVersion
       AND LeaseOwner COLLATE Latin1_General_100_BIN2 = @LeaseOwner
       AND DATALENGTH(LeaseOwner) = DATALENGTH(@LeaseOwner) AND LeaseUntilUtc >= @now;
    IF @@ROWCOUNT <> 1 THROW 51011, 'LEASE_LOST', 1;

    -- Only a terminal failure blocks hard dependents. Each pass can update
    -- a pending row once, including a row belonging to another worker role.
    IF @terminal = 1
    BEGIN
        DECLARE @blocked TABLE (Step varchar(32) PRIMARY KEY);
        INSERT @blocked VALUES (@Step);
        WHILE 1=1
        BEGIN
            UPDATE s SET Status = 'blocked', ErrorCode = @Step, UpdatedAtUtc = @now,
                         FinishedAtUtc = @now, Version = Version+1
             OUTPUT inserted.Step INTO @blocked
              FROM focus.PipelineStep s
             WHERE s.PipelineId = @PipelineId AND s.Status = 'pending'
               AND EXISTS (SELECT 1 FROM OPENJSON(s.NeedsJson) n JOIN @blocked b ON b.Step = n.value);
            IF @@ROWCOUNT = 0 BREAK;
        END;
    END;
    COMMIT TRANSACTION;
END;
GO

CREATE OR ALTER PROCEDURE focus.usp_ClaimWorkerRun
    @WorkerRunId varchar(80), @ExpectedVersion bigint, @LeaseOwner varchar(128), @LeaseSeconds int,
    @ScopeKey nvarchar(128) = NULL, @ExpectedRole varchar(16) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @role varchar(16), @status varchar(16), @version bigint, @attempts int, @max int, @until datetime2(6);
    DECLARE @requestSha char(64), @request varbinary(max);
    SELECT @role = Role, @status = Status, @version = Version, @until = LeaseUntilUtc,
           @attempts = Attempts, @max = MaxAttempts, @requestSha = RequestSha, @request = RequestPayload
      FROM focus.WorkerRun WITH (UPDLOCK,HOLDLOCK)
     WHERE WorkerRunId = @WorkerRunId AND CONVERT(varbinary(80),WorkerRunId) = CONVERT(varbinary(80),@WorkerRunId)
       AND (@ScopeKey IS NULL OR CONVERT(varbinary(256),ScopeKey) = CONVERT(varbinary(256),@ScopeKey));
    IF @role IS NULL THROW 51012, 'CONTENDED', 1;
    DECLARE @required sysname = CASE @role
        WHEN 'source' THEN 'focus_source_worker' WHEN 'app' THEN 'focus_pipeline_worker'
        WHEN 'stager' THEN 'focus_stager' WHEN 'signer' THEN 'focus_signer'
        WHEN 'evaluator' THEN 'focus_evaluator' WHEN 'retention' THEN 'focus_retention'
        WHEN 'gridiron' THEN 'focus_gridiron_worker' END;
    IF (@ExpectedRole IS NOT NULL AND CONVERT(varbinary(16),@ExpectedRole) <> CONVERT(varbinary(16),@role))
       OR (ISNULL(IS_ROLEMEMBER(@required),0) <> 1 AND ISNULL(IS_MEMBER('db_owner'),0) <> 1)
        THROW 51013, 'ROLE_MISMATCH', 1;
    -- The role can claim its command without a direct SELECT grant on the queue.
    IF @requestSha COLLATE Latin1_General_100_BIN2 <> focus.ufn_Sha256Hex(@request)
        THROW 51035, 'PAYLOAD_SHA_MISMATCH', 1;
    DECLARE @now datetime2(6) = SYSUTCDATETIME();
    IF @status IN ('completed','failed','cancelled') THROW 51014, 'ALREADY_COMPLETED', 1;
    IF @status = 'running' AND @until >= @now THROW 51015, 'LEASED', 1;
    IF @version <> @ExpectedVersion OR @ExpectedVersion IS NULL THROW 51012, 'CONTENDED', 1;
    IF ISNULL(@LeaseSeconds,0) <= 0 OR NULLIF(@LeaseOwner,'') IS NULL THROW 51016, 'INVALID_PIPELINE_INPUT', 1;
    IF @attempts >= @max THROW 51017, 'EXHAUSTED', 1;
    UPDATE focus.WorkerRun SET Status = 'running', LeaseOwner = @LeaseOwner, LeaseUntilUtc = DATEADD(second,@LeaseSeconds,@now),
           Attempts = Attempts+1, Version = Version+1, StartedAtUtc = ISNULL(StartedAtUtc,@now)
     WHERE WorkerRunId = @WorkerRunId AND Version = @ExpectedVersion
       AND (Status = 'queued' OR (Status = 'running' AND LeaseUntilUtc < @now));
    IF @@ROWCOUNT <> 1 THROW 51012, 'CONTENDED', 1;
    COMMIT TRANSACTION;
    SELECT @version + 1 AS Version, DATEADD(second,@LeaseSeconds,@now) AS LeaseUntilUtc,
           @attempts + 1 AS Attempts, @role AS Role;
END;
GO

CREATE OR ALTER PROCEDURE focus.usp_FinishWorkerRun
    @WorkerRunId varchar(80), @ExpectedVersion bigint, @LeaseOwner varchar(128), @Status varchar(16),
    @ResultSha char(64), @ResultReceipt varbinary(max), @ErrorCode varchar(64),
    @ScopeKey nvarchar(128) = NULL, @ExpectedRole varchar(16) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @role varchar(16), @previous varchar(16), @original char(64), @receipt varbinary(max), @error varchar(64);
    SELECT @role = Role, @previous = Status, @original = ResultSha, @receipt = ResultReceipt, @error = ErrorCode
      FROM focus.WorkerRun WITH (UPDLOCK,HOLDLOCK)
     WHERE WorkerRunId = @WorkerRunId AND CONVERT(varbinary(80),WorkerRunId) = CONVERT(varbinary(80),@WorkerRunId)
       AND (@ScopeKey IS NULL OR CONVERT(varbinary(256),ScopeKey) = CONVERT(varbinary(256),@ScopeKey));
    IF @role IS NULL THROW 51018, 'CONTENDED', 1;
    DECLARE @required sysname = CASE @role
        WHEN 'source' THEN 'focus_source_worker' WHEN 'app' THEN 'focus_pipeline_worker'
        WHEN 'stager' THEN 'focus_stager' WHEN 'signer' THEN 'focus_signer'
        WHEN 'evaluator' THEN 'focus_evaluator' WHEN 'retention' THEN 'focus_retention'
        WHEN 'gridiron' THEN 'focus_gridiron_worker' END;
    IF (@ExpectedRole IS NOT NULL AND CONVERT(varbinary(16),@ExpectedRole) <> CONVERT(varbinary(16),@role))
       OR (ISNULL(IS_ROLEMEMBER(@required),0) <> 1 AND ISNULL(IS_MEMBER('db_owner'),0) <> 1)
        THROW 51019, 'ROLE_MISMATCH', 1;
    IF @Status IS NULL OR @Status NOT IN ('completed','failed','cancelled')
       OR (@Status = 'failed' AND NULLIF(@ErrorCode,'') IS NULL)
       OR (@Status <> 'failed' AND @ErrorCode IS NOT NULL)
        THROW 51031, 'INVALID_PIPELINE_INPUT', 1;
    IF @ResultReceipt IS NULL OR @ResultSha IS NULL OR @ResultSha COLLATE Latin1_General_100_BIN2 <> focus.ufn_Sha256Hex(@ResultReceipt)
        THROW 51032, 'PAYLOAD_SHA_MISMATCH', 1;
    IF @previous IN ('completed','failed','cancelled')
    BEGIN
        IF @original IS NULL OR @original <> @ResultSha OR @receipt <> @ResultReceipt OR @previous <> @Status
           OR @error IS DISTINCT FROM @ErrorCode THROW 51033, 'IDEMPOTENCY_CONFLICT', 1;
        COMMIT TRANSACTION;
        RETURN;
    END;
    DECLARE @now datetime2(6) = SYSUTCDATETIME();
    UPDATE focus.WorkerRun SET Status = @Status, ResultSha = @ResultSha, ResultReceipt = @ResultReceipt,
           ErrorCode = @ErrorCode, FinishedAtUtc = @now, LeaseOwner = NULL, LeaseUntilUtc = NULL, Version = Version+1
     WHERE WorkerRunId = @WorkerRunId AND Status = 'running' AND Version = @ExpectedVersion
       AND LeaseOwner COLLATE Latin1_General_100_BIN2 = @LeaseOwner
       AND DATALENGTH(LeaseOwner) = DATALENGTH(@LeaseOwner) AND LeaseUntilUtc >= @now;
    IF @@ROWCOUNT <> 1 THROW 51034, 'LEASE_LOST', 1;
    COMMIT TRANSACTION;
END;
GO
