-- R12b-02. SQL Server requires the literal hyphen first in the negated class for GWK- ids.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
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
    @DomainEventsJson nvarchar(max) = N'[]',
    @Action varchar(16) = 'COMPLETE', @ClientScope nvarchar(128) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @role varchar(16), @scope nvarchar(128), @status varchar(16), @original char(64), @receipt varbinary(max);
    SELECT @scope = ScopeKey FROM focus.PipelineRun WITH (UPDLOCK,HOLDLOCK) WHERE PipelineId = @PipelineId;
    IF @Action IN ('STATUS','RECONCILE','OUTBOX')
    BEGIN
        IF @scope IS NULL OR @ClientScope IS NULL
           OR CONVERT(varbinary(256),@scope)<>CONVERT(varbinary(256),@ClientScope)
        BEGIN
            IF @Action <> 'OUTBOX' THROW 51002, 'CONTENDED', 1;
            SELECT TOP (0) DedupeKey,Topic,Payload,ContentSha,DeliveredAtUtc,DeliveredBy FROM focus.Outbox;
            COMMIT TRANSACTION;
            RETURN;
        END;
        -- The pipeline roles can inspect this run's event IDs and hashes.
        -- No grant to read or acknowledge other outbox traffic is required.
        IF @Action = 'OUTBOX'
        BEGIN
            SELECT DedupeKey,Topic,Payload,ContentSha,DeliveredAtUtc,DeliveredBy FROM focus.Outbox
              WHERE ScopeKey=@scope AND DedupeKey LIKE CONCAT('pipeline:',@PipelineId,':%')
                AND Topic IN ('step.completed','plan.accepted','pipeline.late_risk')
              ORDER BY OutboxId;
        END
        ELSE IF @Action = 'STATUS'
        BEGIN
            IF @ExpectedVersion IS NULL OR @ExpectedVersion <>
                (SELECT SUM(Version) FROM focus.PipelineStep WHERE PipelineId=@PipelineId)
                THROW 51002, 'CONTENDED', 1;
            IF @StatusReport IS NULL OR @StatusReportSha IS NULL
                OR @StatusReportSha<>focus.ufn_Sha256Hex(@StatusReport)
                THROW 51005, 'PAYLOAD_SHA_MISMATCH', 1;
            -- Only reporting fields are writable. Leases, run state and the
            -- source/plan references come exclusively from step transactions.
            UPDATE focus.PipelineRun SET WindowMinutesUsed=@WindowMinutesUsed,
                WithinBudget=@WithinBudget, AcceptedAfterShiftStart=@AcceptedAfterShiftStart,
                CostSteeringExecutable=@CostSteeringExecutable,CostSteeringForecast=@CostSteeringForecast,
                StatusReportSha=@StatusReportSha, StatusReport=@StatusReport
                WHERE PipelineId=@PipelineId;
        END
        ELSE
        BEGIN
            -- Replay only events derived from durable completed steps.
            DECLARE @missing TABLE (EventKey varchar(256) PRIMARY KEY, Topic varchar(64), Body varbinary(max));
            INSERT @missing
            SELECT CONCAT('pipeline:',@PipelineId,':',Step),'step.completed',
                   CONVERT(varbinary(max),CONCAT('{"output_sha":"',OutputSha,
                          '","pipeline_id":"',@PipelineId,'","step":"',Step,'"}'))
              FROM focus.PipelineStep WHERE PipelineId=@PipelineId AND Status='completed';
            INSERT @missing
            SELECT CONCAT('pipeline:',@PipelineId,':plan:',x.Purpose),'plan.accepted',
                   CONVERT(varbinary(max),CONCAT('{"pipeline_id":"',@PipelineId,
                          '","plan_id":"',x.PlanId,'","purpose":"',x.Purpose,'"}'))
              FROM focus.PipelineRun p CROSS APPLY (VALUES ('EXECUTABLE',p.ExecutablePlanId),
                  ('FORECAST',p.ForecastPlanId)) x(Purpose,PlanId)
              WHERE p.PipelineId=@PipelineId AND x.PlanId IS NOT NULL;
            IF EXISTS (SELECT 1 FROM @missing m INNER JOIN focus.Outbox o WITH(UPDLOCK,HOLDLOCK)
                      ON o.ScopeKey=@scope AND o.DedupeKey=m.EventKey
                      WHERE o.Topic<>m.Topic OR o.ContentSha<>focus.ufn_Sha256Hex(m.Body)
                       OR o.Payload<>m.Body OR DATALENGTH(o.Payload)<>DATALENGTH(m.Body))
                THROW 51006, 'IDEMPOTENCY_CONFLICT', 1;
            INSERT focus.Outbox (ScopeKey,DedupeKey,Topic,ContentSha,Payload)
            SELECT @scope,m.EventKey,m.Topic,focus.ufn_Sha256Hex(m.Body),m.Body FROM @missing m
             WHERE NOT EXISTS (SELECT 1 FROM focus.Outbox o WITH (UPDLOCK,HOLDLOCK)
                              WHERE o.ScopeKey=@scope AND o.DedupeKey=m.EventKey);
            SELECT @@ROWCOUNT;
        END;
        COMMIT TRANSACTION;
        RETURN;
    END;
    IF @Action IS NULL OR @Action <> 'COMPLETE' OR @RunStatus IS NOT NULL OR @CompletedAtUtc IS NOT NULL
       OR @WindowMinutesUsed IS NOT NULL OR @StatusReport IS NOT NULL OR @StatusReportSha IS NOT NULL
       OR @WithinBudget IS NOT NULL OR @AcceptedAfterShiftStart IS NOT NULL
       OR @CostSteeringExecutable IS NOT NULL OR @CostSteeringForecast IS NOT NULL
        THROW 51004, 'INVALID_PIPELINE_INPUT', 1;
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
    DECLARE @plan varchar(80)=COALESCE(@ExecutablePlanId,@ForecastPlanId);
    DECLARE @purpose varchar(16)=CASE WHEN @ExecutablePlanId IS NOT NULL THEN 'EXECUTABLE' ELSE 'FORECAST' END;
    IF @SourceRunId IS NOT NULL AND (@Step<>'acquire_admit' OR @role<>'source' OR NOT EXISTS
          (SELECT 1 FROM focus.SourceRun WHERE ScopeKey=@scope AND SourceRunId=@SourceRunId))
        THROW 51004, 'INVALID_PIPELINE_INPUT', 1;
    IF @plan IS NOT NULL AND (@role<>'signer'
        OR (@ExecutablePlanId IS NOT NULL AND @Step<>'sign_accept_executable')
        OR (@ForecastPlanId IS NOT NULL AND @Step<>'sign_accept_forecast')
        OR NOT EXISTS (SELECT 1 FROM focus.PlanHeadHistory h JOIN focus.PublishedPlan p ON p.PlanId=h.PlanId
                       JOIN focus.PipelineRun r ON r.SourceRunId=p.SourceRunId
                       WHERE r.PipelineId=@PipelineId AND h.Purpose=@purpose AND h.ScopeKey=@scope AND h.PlanId=@plan))
        THROW 51004, 'INVALID_PIPELINE_INPUT', 1;

    IF ISNULL(ISJSON(@DomainEventsJson,ARRAY),0) <> 1 THROW 51030, 'DOMAIN_EVENT_NOT_ALLOWED', 1;
    DECLARE @events TABLE (Topic nvarchar(4000), DedupeKey nvarchar(4000), PayloadB64 varchar(max));
    INSERT @events SELECT Topic, DedupeKey, PayloadB64 FROM OPENJSON(@DomainEventsJson)
      WITH (Topic nvarchar(4000) '$.topic', DedupeKey nvarchar(4000) '$.dedupe_key', PayloadB64 varchar(max) '$.payload_b64');
    IF EXISTS (SELECT 1 FROM @events WHERE @role <> 'gridiron' OR Topic IS NULL
               OR Topic COLLATE Latin1_General_100_BIN2 <> N'gridiron.week.closed' OR DedupeKey IS NULL
               OR DATALENGTH(DedupeKey) > 512 OR DedupeKey COLLATE Latin1_General_100_BIN2 NOT LIKE N'gridiron.week.closed:_%:_%'
               OR DedupeKey COLLATE Latin1_General_100_BIN2 LIKE N'%[^-a-zA-Z0-9._:]%' OR NULLIF(PayloadB64,'') IS NULL)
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
    UPDATE focus.PipelineRun SET SourceRunId = ISNULL(@SourceRunId,SourceRunId),
           ExecutablePlanId = ISNULL(@ExecutablePlanId,ExecutablePlanId),
           ForecastPlanId = ISNULL(@ForecastPlanId,ForecastPlanId)
     WHERE PipelineId = @PipelineId;
    IF NOT EXISTS (SELECT 1 FROM focus.PipelineStep WHERE PipelineId=@PipelineId AND Status IN ('pending','running'))
        -- P20 section 4. Optional errors remain visible on their steps.
        UPDATE focus.PipelineRun SET CompletedAtUtc=@now,Status=CASE
          WHEN EXISTS(SELECT 1 FROM focus.PipelineStep WHERE PipelineId=@PipelineId
              AND Step NOT IN ('gridiron_week','retention') AND Status='failed') THEN 'failed'
          WHEN EXISTS(SELECT 1 FROM focus.PipelineStep WHERE PipelineId=@PipelineId
              AND Step NOT IN ('gridiron_week','retention') AND Status='blocked') THEN 'blocked'
          ELSE 'completed' END WHERE PipelineId=@PipelineId;
    DECLARE @event varbinary(max) = CONVERT(varbinary(max),CONCAT('{"output_sha":"',@OutputSha,
                            '","pipeline_id":"',@PipelineId,'","step":"',@Step,'"}'));
    INSERT focus.Outbox (ScopeKey,DedupeKey,Topic,ContentSha,Payload)
    VALUES (@scope,CONCAT('pipeline:',@PipelineId,':',@Step),'step.completed',focus.ufn_Sha256Hex(@event),@event);
    IF @plan IS NOT NULL
    BEGIN
        SET @event=CONVERT(varbinary(max),CONCAT('{"pipeline_id":"',@PipelineId,
               '","plan_id":"',@plan,'","purpose":"',@purpose,'"}'));
        INSERT focus.Outbox (ScopeKey,DedupeKey,Topic,ContentSha,Payload)
        VALUES (@scope,CONCAT('pipeline:',@PipelineId,':plan:',@purpose),'plan.accepted',focus.ufn_Sha256Hex(@event),@event);
    END;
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
