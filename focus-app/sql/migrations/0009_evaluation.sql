-- Y12-01. A published plan may contain no units for a team.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
ALTER TABLE [focus].[TeamShiftPerformance] DROP CONSTRAINT [CK_TeamShiftPerformance_Plan];
GO
ALTER TABLE [focus].[TeamShiftPerformance] WITH CHECK ADD CONSTRAINT [CK_TeamShiftPerformance_Plan] CHECK ((PlanOfRecordId IS NULL AND PlanFinalizedAfterShiftStart IS NULL AND GoalId IS NULL) OR (PlanOfRecordId IS NOT NULL AND PlanFinalizedAfterShiftStart IS NOT NULL));
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- Append one evaluation revision (GOAL or AGGREGATE) when its inputs changed; identical inputs are a no-op.
--   * sp_getapplock per series + expected head version (HEAD_MOVED on a race: re-read and retry);
--   * Revision must be current + 1 and Supersedes must name the current head (or NULL for revision 1);
--   * evidence is stored once by content hash (gzip of canonical bytes; re-hashed after DECOMPRESS);
--   * for GOAL evaluations, @TeamShiftRowJson / @JobOutcomesJson are written in the same transaction.
-- Returns one row: Appended, EvaluationId (the current revision), HeadVersion, RowOutcome, JobRowsInserted.
CREATE OR ALTER PROCEDURE focus.usp_AppendEvaluation
    @ScopeKey nvarchar(128), @SeriesKey varchar(160), @ExpectedVersion bigint,
    @EvaluationId varchar(80), @Kind varchar(16), @Revision int, @SupersedesEvaluationId varchar(80) = NULL,
    @GoalId varchar(80) = NULL, @Team nvarchar(80) = NULL, @ShiftId varchar(48) = NULL,
    @CutoffUtc datetime2(6), @KnowledgeTimeUtc datetime2(6), @PolicyId varchar(80), @PolicySha char(64),
    @PolicyStatus varchar(16), @GoalSetSha char(64), @EvidenceSha char(64), @EvidencePayloadGzip varbinary(max),
    @EvidenceRetentionDays int, @Status varchar(16), @Score decimal(4,1) = NULL, @Grade char(1) = NULL,
    @B0Display decimal(19,6) = NULL, @BDisplay decimal(19,6) = NULL, @EDisplay decimal(19,6) = NULL,
    @DDisplay decimal(19,6) = NULL, @CpDisplay decimal(19,6) = NULL, @UDisplay decimal(19,6) = NULL,
    @UcDisplay decimal(19,6) = NULL, @ODisplay decimal(19,6) = NULL, @StatusReasons nvarchar(400) = NULL,
    @Label nvarchar(256) = NULL, @ContentSha char(64), @Payload varbinary(max), @NowUtc datetime2(6),
    @TeamShiftRowJson nvarchar(max) = NULL, @JobOutcomesJson nvarchar(max) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @Payload), 2)) <> LOWER(@ContentSha)
        THROW 51803, 'PAYLOAD_SHA_MISMATCH: the evaluation payload does not hash to its declared content sha', 1;
    IF LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', DECOMPRESS(@EvidencePayloadGzip)), 2)) <> LOWER(@EvidenceSha)
        THROW 51804, 'EVIDENCE_SHA_MISMATCH: the decompressed evidence does not hash to EvidenceSha', 1;
    IF @EvidenceRetentionDays IS NULL OR @EvidenceRetentionDays < 7
        THROW 51807, 'KEEP_DAYS_TOO_SHORT: evidence retention is at least 7 days (policy performance.evidence_retention_days, 90)', 1;
    IF (@TeamShiftRowJson IS NOT NULL OR @JobOutcomesJson IS NOT NULL) AND @Kind <> 'GOAL'
        THROW 51808, 'ROW_FOR_AGGREGATE: team-shift rows and job records belong to GOAL evaluations only', 1;

    BEGIN TRANSACTION;
    DECLARE @lock int, @resource nvarchar(255) = LEFT(N'focus.Evaluation:' + @ScopeKey + N':' + @SeriesKey, 255);
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 10000;
    IF @lock < 0 THROW 51800, 'EVALUATION_SERIES_LOCK_UNAVAILABLE', 1;

    DECLARE @current bigint, @currentEval varchar(80), @currentRevision int, @curEvidence char(64), @curPolicy char(64), @curGoalSet char(64);
    SELECT @current = h.Version, @currentEval = h.EvaluationId, @currentRevision = e.Revision,
           @curEvidence = e.EvidenceSha, @curPolicy = e.PolicySha, @curGoalSet = e.GoalSetSha
    FROM focus.EvaluationHead h WITH (UPDLOCK, HOLDLOCK)
    JOIN focus.Evaluation e ON e.EvaluationId = h.EvaluationId
    WHERE h.ScopeKey = @ScopeKey AND h.SeriesKey = @SeriesKey;
    IF @ExpectedVersion IS NULL OR ISNULL(@current, 0) <> @ExpectedVersion
        THROW 51801, 'HEAD_MOVED: re-read the current revision and retry', 1;

    -- Unchanged evidence, goal set and policy: the current revision stands (no duplicate revision, no row rewrite).
    IF @currentEval IS NOT NULL AND @curEvidence = LOWER(@EvidenceSha) AND @curPolicy = LOWER(@PolicySha) AND @curGoalSet = LOWER(@GoalSetSha)
    BEGIN
        COMMIT TRANSACTION;
        SELECT CAST(0 AS bit) AS Appended, @currentEval AS EvaluationId, @current AS HeadVersion,
               CAST('UNCHANGED' AS varchar(16)) AS RowOutcome, 0 AS JobRowsInserted;
        RETURN;
    END;
    IF @Revision <> ISNULL(@currentRevision, 0) + 1 OR ISNULL(@SupersedesEvaluationId, '') <> ISNULL(@currentEval, '')
        THROW 51802, 'REVISION_SEQUENCE: a new revision is current + 1 and supersedes the current head', 1;
    IF EXISTS (SELECT 1 FROM focus.Evaluation WHERE EvaluationId = @EvaluationId)
        THROW 51805, 'EVALUATION_ID_CONFLICT: the evaluation id already exists with other content', 1;
    IF @Kind = 'GOAL' AND (@TeamShiftRowJson IS NULL OR @JobOutcomesJson IS NULL)
        THROW 51809, 'ROW_REQUIRED: a new GOAL revision carries its team-shift row and job record in the same unit of work', 1;

    IF NOT EXISTS (SELECT 1 FROM focus.EvaluationEvidence WHERE EvidenceSha = LOWER(@EvidenceSha))
        INSERT INTO focus.EvaluationEvidence (EvidenceSha, PayloadGzip, CreatedAtUtc, PurgeEligibleAtUtc)
        VALUES (LOWER(@EvidenceSha), @EvidencePayloadGzip, @NowUtc, DATEADD(day, @EvidenceRetentionDays, @NowUtc));

    INSERT INTO focus.Evaluation (EvaluationId, ScopeKey, SeriesKey, Kind, Revision, GoalId, Team, ShiftId,
        SupersedesEvaluationId, CutoffUtc, KnowledgeTimeUtc, PolicyId, PolicySha, PolicyStatus, GoalSetSha, EvidenceSha,
        Status, Score, Grade, B0Display, BDisplay, EDisplay, DDisplay, CpDisplay, UDisplay, UcDisplay, ODisplay,
        StatusReasons, Label, ContentSha, Payload, CreatedAtUtc)
    VALUES (@EvaluationId, @ScopeKey, @SeriesKey, @Kind, @Revision, @GoalId, @Team, @ShiftId, @SupersedesEvaluationId,
        @CutoffUtc, @KnowledgeTimeUtc, @PolicyId, LOWER(@PolicySha), @PolicyStatus, LOWER(@GoalSetSha), LOWER(@EvidenceSha),
        @Status, @Score, @Grade, @B0Display, @BDisplay, @EDisplay, @DDisplay, @CpDisplay, @UDisplay, @UcDisplay, @ODisplay,
        @StatusReasons, @Label, LOWER(@ContentSha), @Payload, @NowUtc);

    IF @current IS NULL
        INSERT INTO focus.EvaluationHead (ScopeKey, SeriesKey, EvaluationId, Version, UpdatedAtUtc)
        VALUES (@ScopeKey, @SeriesKey, @EvaluationId, 1, @NowUtc);
    ELSE
        UPDATE focus.EvaluationHead SET EvaluationId = @EvaluationId, Version = Version + 1, UpdatedAtUtc = @NowUtc
        WHERE ScopeKey = @ScopeKey AND SeriesKey = @SeriesKey AND Version = @ExpectedVersion;

    DECLARE @rowOutcome varchar(16) = NULL, @jobRows int = 0;
    IF @TeamShiftRowJson IS NOT NULL
        EXEC focus.usp_UpsertTeamShiftPerformance @RowJson = @TeamShiftRowJson, @JobOutcomesJson = @JobOutcomesJson,
             @Outcome = @rowOutcome OUTPUT, @JobRowsInserted = @jobRows OUTPUT;
    COMMIT TRANSACTION;
    SELECT CAST(1 AS bit) AS Appended, @EvaluationId AS EvaluationId, ISNULL(@current, 0) + 1 AS HeadVersion,
           @rowOutcome AS RowOutcome, @jobRows AS JobRowsInserted;
END;
GO

CREATE OR ALTER PROCEDURE focus.usp_PurgeEvaluationEvidence
    @RetentionRunId varchar(80), @PolicyId varchar(80), @Apply bit,
    @Operator nvarchar(128), @Deleted bigint OUTPUT, @ScopeKey nvarchar(128)=NULL, @Mode varchar(8)='FIXTURE'
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @ScopeKey IS NULL SELECT @ScopeKey=ScopeKey FROM focus.Policy WHERE PolicyId=@PolicyId;
    IF NULLIF(@ScopeKey,N'') IS NULL OR @Mode<>'FIXTURE' OR @Mode IS NULL THROW 51908, 'RETENTION_SCOPE_REQUIRED', 1;
    DECLARE @started datetime2(6)=SYSUTCDATETIME(), @eligible bigint=0, @detail varchar(max);
    DECLARE @cutoff datetime2(6)=@started;
    DECLARE @request varchar(64)=CONVERT(varchar(64),HASHBYTES('SHA2_256',
        CONCAT(N'EvaluationEvidence|',@PolicyId,'|',@Mode,'|',@Apply,'|',90,'|',0,'|',@ScopeKey)),2);
    SET @Deleted=0;
    BEGIN TRANSACTION;
    DECLARE @lock int;
    EXEC @lock=sp_getapplock @Resource=N'FOCUS_RETENTION:EVALUATION_EVIDENCE', @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=30000;
    IF @lock<0 THROW 51905, 'RETENTION_LOCK_UNAVAILABLE', 1;
    IF EXISTS (SELECT 1 FROM focus.RetentionRun WITH (UPDLOCK,HOLDLOCK) WHERE RetentionRunId=@RetentionRunId)
    BEGIN
        SELECT @Deleted=RowsDeleted FROM focus.RetentionRun WHERE RetentionRunId=@RetentionRunId
            AND JSON_VALUE(CONVERT(varchar(max),ReceiptPayload),'$.request')=@request;
        IF @@ROWCOUNT=0 THROW 51909, 'RETENTION_ID_REUSED', 1;
    END
    ELSE
    BEGIN
        IF @Apply=1 EXEC sp_set_session_context @key=N'focus_retention', @value=1;

        -- P22-05 and Y12-07. Superseded revisions remain eligible once both
        -- their own and the current team-shift's permanent job records exist.
        CREATE TABLE #evidence (EvidenceSha char(64) PRIMARY KEY, KeepReason varchar(20) NULL);
        INSERT #evidence (EvidenceSha,KeepReason)
        SELECT ev.EvidenceSha,
               CASE WHEN ev.PurgeEligibleAtUtc > @started THEN 'RETENTION_WINDOW'
                    WHEN EXISTS (SELECT 1 FROM focus.Evaluation x WITH (HOLDLOCK)
                                 WHERE x.EvidenceSha=ev.EvidenceSha
                                   AND CONVERT(varbinary(256),x.ScopeKey)<>CONVERT(varbinary(256),@ScopeKey))
                    THEN 'SHARED_SCOPE'
                    WHEN EXISTS (SELECT 1 FROM focus.Evaluation e WITH (HOLDLOCK)
                                 WHERE e.EvidenceSha=ev.EvidenceSha AND e.Kind='GOAL'
                                   AND (NOT EXISTS (SELECT 1 FROM focus.JobOutcome original
                                                    WHERE original.ScopeKey=e.ScopeKey AND original.EvaluationId=e.EvaluationId)
                                     OR NOT EXISTS (
                                       SELECT 1 FROM focus.EvaluationHead h
                                       JOIN focus.TeamShiftPerformance s ON s.ScopeKey=h.ScopeKey AND s.EvaluationId=h.EvaluationId
                                       JOIN focus.JobOutcome j ON j.ScopeKey=s.ScopeKey AND j.EvaluationId=s.EvaluationId
                                       WHERE h.ScopeKey=e.ScopeKey AND h.SeriesKey=e.SeriesKey
                                         AND s.Team=e.Team AND s.ShiftId=e.ShiftId)))
                    THEN 'MISSING_JOB_RECORD' END
        FROM focus.EvaluationEvidence ev WITH (UPDLOCK,HOLDLOCK)
        WHERE EXISTS (SELECT 1 FROM focus.Evaluation e WHERE e.EvidenceSha=ev.EvidenceSha
                        AND e.ScopeKey=@ScopeKey AND CONVERT(varbinary(256),e.ScopeKey)=CONVERT(varbinary(256),@ScopeKey));
        SELECT @eligible=COUNT_BIG(*) FROM #evidence WHERE KeepReason IS NULL;
        IF @Apply=1 AND @eligible>0
        BEGIN
            DELETE ev FROM focus.EvaluationEvidence AS ev JOIN #evidence AS x ON x.EvidenceSha=ev.EvidenceSha
            WHERE x.KeepReason IS NULL;
            SET @Deleted=@@ROWCOUNT;
        END;
        SET @detail=(SELECT 'DETAILS_EXPIRED' AS surface,
            COUNT_BIG(CASE WHEN KeepReason='RETENTION_WINDOW' THEN 1 END) AS retention_window,
            COUNT_BIG(CASE WHEN KeepReason='SHARED_SCOPE' THEN 1 END) AS shared_scope,
            COUNT_BIG(CASE WHEN KeepReason='MISSING_JOB_RECORD' THEN 1 END) AS without_job_outcomes
            FROM #evidence FOR JSON PATH, WITHOUT_ARRAY_WRAPPER);
        IF @Apply=1 EXEC sp_set_session_context @key=N'focus_retention', @value=NULL;
        INSERT focus.RetentionRun (RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,Operator,StartedAtUtc,FinishedAtUtc,ReceiptPayload)
        VALUES (@RetentionRunId,'EVALUATION_EVIDENCE',@Apply,@PolicyId,@cutoff,@eligible,@Deleted,@Operator,@started,SYSUTCDATETIME(),
                CONVERT(varbinary(max),CONVERT(varchar(max),JSON_MODIFY(@detail,'$.request',@request))));
    END;
    COMMIT TRANSACTION;
    SELECT RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,StartedAtUtc,FinishedAtUtc,ReceiptPayload
    FROM focus.RetentionRun WHERE RetentionRunId=@RetentionRunId;
END;
GO
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'The goal of record of the team-shift (D-26). NULL for an aggregate, a team-shift without a plan, or a plan with no original units and no approved addition for the team.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'Evaluation', @level2type = N'COLUMN', @level2name = N'GoalId';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Goal of record. NULL without a plan (work listed as no_plan) or with a plan that froze no units and has no additions for the team (neutral NO_PLAN, unplanned work, PlanOfRecordId retained).', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'TeamShiftPerformance', @level2type = N'COLUMN', @level2name = N'GoalId';
GO
