-- 09_retention.sql — retention purges (hand-written). Executed only by focus_retention.
-- Retention NEVER deletes accepted plans, frozen goals, events, claims, decisions, evaluations, policies, source-run
-- receipts or audit rows. It deletes only:
--   * rebuildable projections (plan read models, snapshot projections, twin cells) — each verified rebuildable from an
--     immutable payload that is kept; and
--   * per-unit evaluation evidence after the owner's 90 days (D-25), and only when every GOAL evaluation that uses it
--     has its compact job record (focus.JobOutcome).
-- Every execution writes one focus.RetentionRun row (plan or apply) with counts. Purges set
-- SESSION_CONTEXT('focus_retention') = 1, which the generated lifecycle triggers honor for retention_delete tables only.
-- Error numbers 51901–51949.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

CREATE OR ALTER PROCEDURE focus.usp_PurgePlanReadModel
    @RetentionRunId varchar(80), @PolicyId varchar(80), @KeepDays int, @GraceMinutes int, @Apply bit,
    @Operator nvarchar(128), @Deleted bigint OUTPUT, @ScopeKey nvarchar(128)=NULL, @Mode varchar(8)='FIXTURE'
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @KeepDays IS NULL OR @KeepDays<7 THROW 51901, 'READ_MODEL_RETENTION_TOO_SHORT: keep at least 7 days', 1;
    IF @GraceMinutes IS NULL OR @GraceMinutes<0 THROW 51907, 'READ_MODEL_GRACE_INVALID', 1;
    IF @ScopeKey IS NULL SELECT @ScopeKey=ScopeKey FROM focus.Policy WHERE PolicyId=@PolicyId;
    IF NULLIF(@ScopeKey,N'') IS NULL OR @Mode<>'FIXTURE' OR @Mode IS NULL THROW 51908, 'RETENTION_SCOPE_REQUIRED', 1;
    DECLARE @started datetime2(6)=SYSUTCDATETIME(), @eligible bigint=0, @detail varchar(max);
    DECLARE @cutoff datetime2(6)=DATEADD(day,-@KeepDays,@started);
    DECLARE @request varchar(64)=CONVERT(varchar(64),HASHBYTES('SHA2_256',
        CONCAT(N'PlanReadModel|',@PolicyId,'|',@Mode,'|',@Apply,'|',@KeepDays,'|',@GraceMinutes,'|',@ScopeKey)),2);
    SET @Deleted=0;
    BEGIN TRANSACTION;
    DECLARE @lock int;
    EXEC @lock=sp_getapplock @Resource=N'FOCUS_RETENTION:PLAN_READ_MODEL', @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=30000;
    IF @lock<0 THROW 51902, 'RETENTION_LOCK_UNAVAILABLE', 1;
    IF EXISTS (SELECT 1 FROM focus.RetentionRun WITH (UPDLOCK,HOLDLOCK) WHERE RetentionRunId=@RetentionRunId)
    BEGIN
        SELECT @Deleted=RowsDeleted FROM focus.RetentionRun WHERE RetentionRunId=@RetentionRunId
            AND JSON_VALUE(CONVERT(varchar(max),ReceiptPayload),'$.request')=@request;
        IF @@ROWCOUNT=0 THROW 51909, 'RETENTION_ID_REUSED', 1;
    END
    ELSE
    BEGIN
        IF @Apply=1 EXEC sp_set_session_context @key=N'focus_retention', @value=1;

        -- D-24. Protect the current heads and the superseded heads still in use
        -- by a reader of the old projection when the new plan became current.
        DECLARE @plans TABLE (PlanId varchar(80) PRIMARY KEY);
        INSERT @plans (PlanId)
        SELECT p.PlanId FROM focus.PublishedPlan AS p
        JOIN focus.SourceRun r ON r.SourceRunId=p.SourceRunId
        JOIN focus.PlanProjectionManifest AS m WITH (UPDLOCK,HOLDLOCK) ON m.PlanId=p.PlanId AND m.PurgedAtUtc IS NULL
        WHERE r.Mode=@Mode AND CONVERT(varbinary(256),p.ScopeKey)=CONVERT(varbinary(256),@ScopeKey)
          AND p.AcceptedAtUtc < @cutoff
          AND NOT EXISTS (SELECT 1 FROM focus.PlanHead AS h WITH (HOLDLOCK) WHERE h.PlanId=p.PlanId)
          AND NOT EXISTS (SELECT 1 FROM focus.PlanHeadHistory AS hh WITH (HOLDLOCK)
                          WHERE hh.PreviousPlanId=p.PlanId AND hh.FinalizedAtUtc > DATEADD(minute,-@GraceMinutes,@started));
        SET @eligible =
            (SELECT COUNT_BIG(*) FROM focus.PlanCrewMember AS x JOIN @plans AS p ON p.PlanId=x.PlanId)
          + (SELECT COUNT_BIG(*) FROM focus.PlanAssignment AS x JOIN @plans AS p ON p.PlanId=x.PlanId)
          + (SELECT COUNT_BIG(*) FROM focus.PlanDuty AS x JOIN @plans AS p ON p.PlanId=x.PlanId)
          + (SELECT COUNT_BIG(*) FROM focus.PlanJobDisposition AS x JOIN @plans AS p ON p.PlanId=x.PlanId);
        IF @Apply=1 AND EXISTS (SELECT 1 FROM @plans)
        BEGIN
            DELETE x FROM focus.PlanCrewMember AS x JOIN @plans AS p ON p.PlanId=x.PlanId;     SET @Deleted+=@@ROWCOUNT;
            DELETE x FROM focus.PlanAssignment AS x JOIN @plans AS p ON p.PlanId=x.PlanId;     SET @Deleted+=@@ROWCOUNT;
            DELETE x FROM focus.PlanDuty AS x JOIN @plans AS p ON p.PlanId=x.PlanId;           SET @Deleted+=@@ROWCOUNT;
            DELETE x FROM focus.PlanJobDisposition AS x JOIN @plans AS p ON p.PlanId=x.PlanId; SET @Deleted+=@@ROWCOUNT;
            UPDATE m SET PurgedAtUtc=@started FROM focus.PlanProjectionManifest AS m JOIN @plans AS p ON p.PlanId=m.PlanId;
        END;
        SET @detail=CONCAT('{"plans":',(SELECT COUNT(*) FROM @plans),',"rebuild_from":"focus.PlanStage.PayloadGzip"}');
        IF @Apply=1 EXEC sp_set_session_context @key=N'focus_retention', @value=NULL;
        INSERT focus.RetentionRun (RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,Operator,StartedAtUtc,FinishedAtUtc,ReceiptPayload)
        VALUES (@RetentionRunId,'PLAN_READ_MODEL',@Apply,@PolicyId,@cutoff,@eligible,@Deleted,@Operator,@started,SYSUTCDATETIME(),
                CONVERT(varbinary(max),CONVERT(varchar(max),JSON_MODIFY(@detail,'$.request',@request))));
    END;
    COMMIT TRANSACTION;
    SELECT RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,StartedAtUtc,FinishedAtUtc,ReceiptPayload
    FROM focus.RetentionRun WHERE RetentionRunId=@RetentionRunId;
END;
GO

CREATE OR ALTER PROCEDURE focus.usp_PurgeSnapshotProjections
    @RetentionRunId varchar(80), @PolicyId varchar(80), @KeepDays int, @Apply bit,
    @Operator nvarchar(128), @Deleted bigint OUTPUT, @ScopeKey nvarchar(128)=NULL, @Mode varchar(8)='FIXTURE'
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @KeepDays IS NULL OR @KeepDays<7 THROW 51903, 'SNAPSHOT_PROJECTION_RETENTION_TOO_SHORT: keep at least 7 days', 1;
    IF @ScopeKey IS NULL SELECT @ScopeKey=ScopeKey FROM focus.Policy WHERE PolicyId=@PolicyId;
    IF NULLIF(@ScopeKey,N'') IS NULL OR @Mode<>'FIXTURE' OR @Mode IS NULL THROW 51908, 'RETENTION_SCOPE_REQUIRED', 1;
    DECLARE @started datetime2(6)=SYSUTCDATETIME(), @eligible bigint=0, @detail varchar(max);
    DECLARE @cutoff datetime2(6)=DATEADD(day,-@KeepDays,@started);
    DECLARE @request varchar(64)=CONVERT(varchar(64),HASHBYTES('SHA2_256',
        CONCAT(N'SnapshotProjections|',@PolicyId,'|',@Mode,'|',@Apply,'|',@KeepDays,'|',0,'|',@ScopeKey)),2);
    SET @Deleted=0;
    BEGIN TRANSACTION;
    DECLARE @lock int;
    EXEC @lock=sp_getapplock @Resource=N'FOCUS_RETENTION:SNAPSHOT_PROJECTION', @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=30000;
    IF @lock<0 THROW 51904, 'RETENTION_LOCK_UNAVAILABLE', 1;
    IF EXISTS (SELECT 1 FROM focus.RetentionRun WITH (UPDLOCK,HOLDLOCK) WHERE RetentionRunId=@RetentionRunId)
    BEGIN
        SELECT @Deleted=RowsDeleted FROM focus.RetentionRun WHERE RetentionRunId=@RetentionRunId
            AND JSON_VALUE(CONVERT(varchar(max),ReceiptPayload),'$.request')=@request;
        IF @@ROWCOUNT=0 THROW 51909, 'RETENTION_ID_REUSED', 1;
    END
    ELSE
    BEGIN
        IF @Apply=1 EXEC sp_set_session_context @key=N'focus_retention', @value=1;

        -- An aging snapshot is still protected by any current source or plan head,
        -- or a plan accepted within the last 30 days (Q02-V01 and Q02-10).
        CREATE TABLE #snapshots (SnapshotId varchar(80) PRIMARY KEY);
        INSERT #snapshots (SnapshotId)
        SELECT s.SnapshotId FROM focus.Snapshot AS s JOIN focus.SourceRun AS r ON r.SourceRunId=s.SourceRunId
        WHERE r.Mode=@Mode AND CONVERT(varbinary(256),r.ScopeKey)=CONVERT(varbinary(256),@ScopeKey)
          AND s.CreatedAtUtc < @cutoff
          AND NOT EXISTS (SELECT 1 FROM focus.SourceHead AS sh WITH (HOLDLOCK) WHERE sh.SourceRunId=s.SourceRunId)
          AND NOT EXISTS (SELECT 1 FROM focus.PlanHead AS h WITH (HOLDLOCK)
                          JOIN focus.PublishedPlan AS p ON p.PlanId=h.PlanId WHERE p.SnapshotId=s.SnapshotId)
          AND NOT EXISTS (SELECT 1 FROM focus.PublishedPlan AS p WITH (HOLDLOCK)
                          WHERE p.SnapshotId=s.SnapshotId AND p.AcceptedAtUtc>=DATEADD(day,-30,@started));

        -- Reverse the verified projection insertion order. Static references preserve
        -- the ownership chain for focus_retention, which has neither table DML nor
        -- catalog access. The relation set and order are checked by test_pipeline_retention.
        IF EXISTS (SELECT 1 FROM #snapshots)
        BEGIN
            IF @Apply=1
            BEGIN
                DELETE x FROM focus.SnapshotEconomicsSummary x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotAircraftEconomics x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotWorkforceNote x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotQualificationReason x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotQualification x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotHoldingRevocation x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotPersonHolding x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotRoleDemand x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotRequirementOption x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotRequirementGroup x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotJobRequirement x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotRequirementBundle x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotCertification x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotPoolExclusion x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotPoolMember x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotPool x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotOrgChartEntry x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotWorkforceConflict x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotAttendanceMark x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotRosterSpan x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotPersonAssignment x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotTeamAuthority x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotPerson x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotControlStationFact x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotShift x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotCalendarDay x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotDurationEpisode x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotPartShortage x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotReleaseMilestone x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotReworkLink x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotEdge x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotPhase x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotJob x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotDurationStatistic x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;
                DELETE x FROM focus.SnapshotAircraft x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId; SET @Deleted+=@@ROWCOUNT;

                SET @eligible=@Deleted;
            END
            ELSE
            BEGIN
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotEconomicsSummary x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotAircraftEconomics x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotWorkforceNote x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotQualificationReason x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotQualification x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotHoldingRevocation x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotPersonHolding x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotRoleDemand x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotRequirementOption x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotRequirementGroup x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotJobRequirement x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotRequirementBundle x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotCertification x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotPoolExclusion x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotPoolMember x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotPool x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotOrgChartEntry x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotWorkforceConflict x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotAttendanceMark x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotRosterSpan x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotPersonAssignment x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotTeamAuthority x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotPerson x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotControlStationFact x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotShift x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotCalendarDay x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotDurationEpisode x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotPartShortage x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotReleaseMilestone x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotReworkLink x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotEdge x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotPhase x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotJob x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotDurationStatistic x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;
                SELECT @eligible+=COUNT_BIG(*) FROM focus.SnapshotAircraft x JOIN #snapshots s ON s.SnapshotId=x.SnapshotId;

            END;
        END;
        SET @detail=CONCAT('{"snapshots":',(SELECT COUNT(*) FROM #snapshots),',"tables":35,"rebuild_from":"focus.Snapshot.PayloadGzip"}');
        IF @Apply=1 EXEC sp_set_session_context @key=N'focus_retention', @value=NULL;
        INSERT focus.RetentionRun (RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,Operator,StartedAtUtc,FinishedAtUtc,ReceiptPayload)
        VALUES (@RetentionRunId,'SNAPSHOT_PROJECTION',@Apply,@PolicyId,@cutoff,@eligible,@Deleted,@Operator,@started,SYSUTCDATETIME(),
                CONVERT(varbinary(max),CONVERT(varchar(max),JSON_MODIFY(@detail,'$.request',@request))));
    END;
    COMMIT TRANSACTION;
    SELECT RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,StartedAtUtc,FinishedAtUtc,ReceiptPayload
    FROM focus.RetentionRun WHERE RetentionRunId=@RetentionRunId;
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

        -- D-25. Evidence is content-addressed. A shared digest remains protected
        -- if another scope uses it or any GOAL record lacks permanent job outcomes.
        CREATE TABLE #evidence (EvidenceSha char(64) PRIMARY KEY);
        INSERT #evidence (EvidenceSha)
        SELECT ev.EvidenceSha FROM focus.EvaluationEvidence AS ev WITH (UPDLOCK,HOLDLOCK)
        WHERE ev.PurgeEligibleAtUtc < @started AND ev.CreatedAtUtc < DATEADD(day,-90,@started)
          AND EXISTS (SELECT 1 FROM focus.Evaluation AS e WHERE e.EvidenceSha=ev.EvidenceSha)
          AND NOT EXISTS (SELECT 1 FROM focus.Evaluation AS e WITH (HOLDLOCK)
                          WHERE e.EvidenceSha=ev.EvidenceSha AND
                            (CONVERT(varbinary(256),e.ScopeKey)<>CONVERT(varbinary(256),@ScopeKey)
                             OR (e.Kind='GOAL' AND NOT EXISTS (SELECT 1 FROM focus.JobOutcome AS j WHERE j.EvaluationId=e.EvaluationId))));
        SELECT @eligible=COUNT_BIG(*) FROM #evidence;
        IF @Apply=1 AND @eligible>0
        BEGIN
            DELETE ev FROM focus.EvaluationEvidence AS ev JOIN #evidence AS x ON x.EvidenceSha=ev.EvidenceSha;
            SET @Deleted=@@ROWCOUNT;
        END;
        SET @detail='{"rule":"older than 90 days and every GOAL evaluation has focus.JobOutcome rows","surface":"DETAILS_EXPIRED"}';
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

CREATE OR ALTER PROCEDURE focus.usp_PurgeTwinCells
    @RetentionRunId varchar(80), @PolicyId varchar(80), @KeepDays int, @Apply bit,
    @Operator nvarchar(128), @Deleted bigint OUTPUT, @ScopeKey nvarchar(128)=NULL, @Mode varchar(8)='FIXTURE'
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @KeepDays IS NULL OR @KeepDays<7 THROW 51906, 'TWIN_RETENTION_TOO_SHORT: keep at least 7 days', 1;
    IF @ScopeKey IS NULL SELECT @ScopeKey=ScopeKey FROM focus.Policy WHERE PolicyId=@PolicyId;
    IF NULLIF(@ScopeKey,N'') IS NULL OR @Mode<>'FIXTURE' OR @Mode IS NULL THROW 51908, 'RETENTION_SCOPE_REQUIRED', 1;
    DECLARE @started datetime2(6)=SYSUTCDATETIME(), @eligible bigint=0, @detail varchar(max);
    DECLARE @cutoff datetime2(6)=DATEADD(day,-@KeepDays,@started);
    DECLARE @request varchar(64)=CONVERT(varchar(64),HASHBYTES('SHA2_256',
        CONCAT(N'TwinCells|',@PolicyId,'|',@Mode,'|',@Apply,'|',@KeepDays,'|',0,'|',@ScopeKey)),2);
    SET @Deleted=0;
    BEGIN TRANSACTION;
    IF EXISTS (SELECT 1 FROM focus.RetentionRun WITH (UPDLOCK,HOLDLOCK) WHERE RetentionRunId=@RetentionRunId)
    BEGIN
        SELECT @Deleted=RowsDeleted FROM focus.RetentionRun WHERE RetentionRunId=@RetentionRunId
            AND JSON_VALUE(CONVERT(varchar(max),ReceiptPayload),'$.request')=@request;
        IF @@ROWCOUNT=0 THROW 51909, 'RETENTION_ID_REUSED', 1;
    END
    ELSE
    BEGIN

        -- Count old cells AND builds without any retained cell. Keep the two
        -- deletes and the receipt atomic even when the caller does not open a transaction.
        DECLARE @builds TABLE (TwinKey char(64) PRIMARY KEY, RemoveBuild bit NOT NULL);
        INSERT @builds (TwinKey,RemoveBuild)
        SELECT b.TwinKey, CASE WHEN b.BuiltAtUtc < @cutoff AND NOT EXISTS
            (SELECT 1 FROM focus.TwinCell c WITH (HOLDLOCK) WHERE c.TwinKey=b.TwinKey AND c.BuiltAtUtc>=@cutoff)
            THEN 1 ELSE 0 END
        FROM focus.TwinBuild b WITH (UPDLOCK,HOLDLOCK) JOIN focus.SourceRun r ON r.SourceRunId=b.SourceRunId
        WHERE r.Mode=@Mode AND CONVERT(varbinary(256),r.ScopeKey)=CONVERT(varbinary(256),@ScopeKey);
        SET @eligible=(SELECT COUNT_BIG(*) FROM focus.TwinCell c WITH (HOLDLOCK)
                       JOIN @builds b ON b.TwinKey=c.TwinKey WHERE c.BuiltAtUtc<@cutoff)
                    + (SELECT COUNT_BIG(*) FROM @builds WHERE RemoveBuild=1);
        IF @Apply=1
        BEGIN
            DELETE c FROM focus.TwinCell c JOIN @builds b ON b.TwinKey=c.TwinKey WHERE c.BuiltAtUtc<@cutoff;
            SET @Deleted=@@ROWCOUNT;
            DELETE b FROM focus.TwinBuild b JOIN @builds x ON x.TwinKey=b.TwinKey WHERE x.RemoveBuild=1;
            SET @Deleted+=@@ROWCOUNT;
        END;
        SET @detail='{"table":"focus.TwinCell","rebuild_from":"read models and canonical evaluations"}';
        INSERT focus.RetentionRun (RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,Operator,StartedAtUtc,FinishedAtUtc,ReceiptPayload)
        VALUES (@RetentionRunId,'PLAN_READ_MODEL',@Apply,@PolicyId,@cutoff,@eligible,@Deleted,@Operator,@started,SYSUTCDATETIME(),
                CONVERT(varbinary(max),CONVERT(varchar(max),JSON_MODIFY(@detail,'$.request',@request))));
    END;
    COMMIT TRANSACTION;
    SELECT RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,StartedAtUtc,FinishedAtUtc,ReceiptPayload
    FROM focus.RetentionRun WHERE RetentionRunId=@RetentionRunId;
END;
GO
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
    -- A71. The transaction lock serializes admissions. The run retains this
    -- scope until all its steps are terminal, including the forecast branch.
    DECLARE @resource nvarchar(255) = CONCAT(N'FOCUS_PIPELINE:', @ScopeKey), @lock int;
    EXEC @lock = sys.sp_getapplock @Resource=@resource, @LockMode='Exclusive',
        @LockOwner='Transaction', @LockTimeout=10000;
    IF @lock < 0 THROW 51023, 'CONTENDED', 1;
    DECLARE @existing varchar(80), @original varbinary(max);
    SELECT @existing = PipelineId, @original = RequestPayload
      FROM focus.PipelineRun WITH (UPDLOCK,HOLDLOCK)
     WHERE ScopeKey = @ScopeKey AND IdempotencyKey = @IdempotencyKey;
    IF @existing IS NOT NULL
    BEGIN
        IF @existing <> @PipelineId OR @RequestPayload IS NULL OR @original <> @RequestPayload
            OR DATALENGTH(@original) <> DATALENGTH(@RequestPayload)
            OR NOT EXISTS (SELECT 1 FROM focus.PipelineRun WHERE PipelineId=@existing
                    AND CONVERT(varbinary(256),ScopeKey)=CONVERT(varbinary(256),@ScopeKey)
                    AND CONVERT(varbinary(128),IdempotencyKey)=CONVERT(varbinary(128),@IdempotencyKey)
                    AND TargetShiftDate=@TargetShiftDate AND TargetShiftNumber=@TargetShiftNumber
                    AND TargetShiftStartUtc=@TargetShiftStartUtc AND CutoffUtc=@CutoffUtc
                    AND Mode=@Mode AND BudgetMinutes=@BudgetMinutes
                    AND CONVERT(varbinary(80),CodeRef)=CONVERT(varbinary(80),@CodeRef))
            OR (SELECT COUNT(*) FROM focus.PipelineStep WHERE PipelineId=@existing)
                <> (SELECT COUNT(*) FROM OPENJSON(@StepsJson))
            OR EXISTS (
                SELECT Step,Ordinal,Role,NeedsJson FROM focus.PipelineStep WHERE PipelineId=@existing
                EXCEPT
                SELECT Step,Ordinal,Role,NeedsJson FROM OPENJSON(@StepsJson)
                WITH (Step varchar(32) '$.step', Ordinal int '$.ordinal',Role varchar(16) '$.role',
                      NeedsJson nvarchar(max) '$.needs' AS JSON))
            THROW 51020, 'IDEMPOTENCY_CONFLICT', 1;
        COMMIT TRANSACTION;
        SELECT CAST(1 AS bit) AS Replayed;
        RETURN;
    END;
    IF EXISTS (SELECT 1 FROM focus.PipelineRun WHERE PipelineId = @PipelineId)
        THROW 51020, 'IDEMPOTENCY_CONFLICT', 1;
    IF EXISTS (SELECT 1 FROM focus.PipelineRun WITH (UPDLOCK,HOLDLOCK)
                WHERE ScopeKey=@ScopeKey AND Status IN ('pending','running'))
        THROW 51023, 'CONTENDED', 1;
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
    -- Replay was resolved above. A new key cannot replace a finalized
    -- executable even if its original signer died before saving its receipt.
    IF EXISTS (SELECT 1 FROM @steps WHERE Step='sign_accept_executable') AND (
        EXISTS (SELECT 1 FROM focus.PipelineRun
            WHERE ScopeKey=@ScopeKey AND TargetShiftDate=@TargetShiftDate
              AND TargetShiftNumber=@TargetShiftNumber AND ExecutablePlanId IS NOT NULL)
        OR EXISTS (SELECT 1 FROM focus.PublishedPlan p
            JOIN focus.PlanHeadHistory h ON h.PlanId=p.PlanId
            WHERE h.ScopeKey=@ScopeKey AND h.Purpose='EXECUTABLE'
              AND p.Purpose='EXECUTABLE' AND p.PlannedForShiftDate=@TargetShiftDate
              AND p.PlannedForShiftNumber=@TargetShiftNumber))
        THROW 51036, 'SHIFT_ALREADY_PLANNED', 1;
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
    -- An expired final attempt can already have moved the plan head.
    -- Reclaim receipt delivery only, without spending another signing attempt.
    DECLARE @completionOnly bit=0;
    IF @attempts >= @MaxAttempts AND @status='running' AND @role='signer'
        AND @Step IN ('sign_accept_executable','sign_accept_forecast')
        AND EXISTS (
            SELECT 1 FROM focus.PipelineRun r
            JOIN focus.PlanStage s ON s.ScopeKey=r.ScopeKey AND s.SourceRunId=r.SourceRunId
            JOIN focus.PublishedPlan p ON p.StageId=s.StageId AND p.Purpose=s.Purpose
            JOIN focus.PlanHeadHistory h ON h.PlanId=p.PlanId AND h.Purpose=s.Purpose AND h.ScopeKey=r.ScopeKey
            WHERE r.PipelineId=@PipelineId
               AND s.Purpose=CASE @Step WHEN 'sign_accept_executable' THEN 'EXECUTABLE' ELSE 'FORECAST' END
               AND s.IdempotencyKey=CONCAT(@PipelineId,':',s.Purpose))
        SET @completionOnly=1;
    IF @attempts >= @MaxAttempts AND @completionOnly=0
    BEGIN
        IF @status <> 'running' THROW 51026, 'EXHAUSTED', 1;
        -- Preserve the final crash as a durable failure before the Python
        -- caller reports EXHAUSTED outside the transaction.
        EXEC focus.usp_FailPipelineStep @PipelineId,@Step,@ExpectedVersion,NULL,
            'EXHAUSTED',1,@MaxAttempts,@Expired=1;
        COMMIT TRANSACTION;
        RETURN;
    END;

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
           Attempts = Attempts + CASE WHEN @completionOnly=1 THEN 0 ELSE 1 END,
           Version = Version+1, StartedAtUtc = ISNULL(StartedAtUtc,@now),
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

CREATE OR ALTER PROCEDURE focus.usp_FailPipelineStep
    @PipelineId varchar(80), @Step varchar(32), @ExpectedVersion bigint, @LeaseOwner varchar(128),
    @ErrorCode varchar(64), @Retryable bit, @MaxAttempts int, @Expired bit=0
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
       AND ((@Expired=0 AND LeaseOwner COLLATE Latin1_General_100_BIN2 = @LeaseOwner
             AND DATALENGTH(LeaseOwner) = DATALENGTH(@LeaseOwner) AND LeaseUntilUtc >= @now)
         OR (@Expired=1 AND LeaseUntilUtc < @now AND @attempts>=@MaxAttempts AND @Retryable=1 AND @ErrorCode='EXHAUSTED'));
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
    IF NOT EXISTS (SELECT 1 FROM focus.PipelineStep WHERE PipelineId=@PipelineId AND Status IN ('pending','running'))
        -- P20 section 4. Optional errors remain visible on their steps.
        UPDATE focus.PipelineRun SET CompletedAtUtc=@now,Status=CASE
          WHEN EXISTS(SELECT 1 FROM focus.PipelineStep WHERE PipelineId=@PipelineId
              AND Step NOT IN ('gridiron_week','retention') AND Status='failed') THEN 'failed'
          WHEN EXISTS(SELECT 1 FROM focus.PipelineStep WHERE PipelineId=@PipelineId
              AND Step NOT IN ('gridiron_week','retention') AND Status='blocked') THEN 'blocked'
          ELSE 'completed' END WHERE PipelineId=@PipelineId;
    COMMIT TRANSACTION;
END;
GO

CREATE OR ALTER PROCEDURE focus.usp_ClaimWorkerRun
    @WorkerRunId varchar(80), @ExpectedVersion bigint, @LeaseOwner varchar(128), @LeaseSeconds int,
    @ScopeKey nvarchar(128) = NULL, @ExpectedRole varchar(16) = NULL,
    @Peek bit=0, @KindsJson nvarchar(max)=NULL, @Limit int=1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @Peek=1
    BEGIN
        DECLARE @principal sysname=CASE @ExpectedRole
            WHEN 'source' THEN 'focus_source_worker' WHEN 'app' THEN 'focus_pipeline_worker'
            WHEN 'stager' THEN 'focus_stager' WHEN 'signer' THEN 'focus_signer'
            WHEN 'evaluator' THEN 'focus_evaluator' WHEN 'retention' THEN 'focus_retention'
            WHEN 'gridiron' THEN 'focus_gridiron_worker' END;
        IF @principal IS NULL OR @ScopeKey IS NULL OR
           (ISNULL(IS_ROLEMEMBER(@principal),0)<>1 AND ISNULL(IS_MEMBER('db_owner'),0)<>1)
            THROW 51013, 'ROLE_MISMATCH', 1;
        IF @WorkerRunId IS NOT NULL
        BEGIN
            SELECT WorkerRunId,Kind,ScopeKey,IdempotencyKey,Role,Status,RequestedBy,RequestSha,RequestPayload,
                   LeaseOwner,LeaseUntilUtc,Attempts,MaxAttempts,BudgetSeconds,CancelRequestedAtUtc,Version,
                   ResultSha,ResultReceipt,ErrorCode,CreatedAtUtc,StartedAtUtc,FinishedAtUtc
              FROM focus.WorkerRun WHERE WorkerRunId=@WorkerRunId AND Role=@ExpectedRole
              AND CONVERT(varbinary(80),WorkerRunId)=CONVERT(varbinary(80),@WorkerRunId)
              AND CONVERT(varbinary(256),ScopeKey)=CONVERT(varbinary(256),@ScopeKey);
            RETURN;
        END;
        IF ISNULL(ISJSON(@KindsJson,ARRAY),0)<>1 OR ISNULL(@Limit,0) NOT BETWEEN 1 AND 1000
            THROW 51016, 'INVALID_PIPELINE_INPUT', 1;
        SELECT TOP (@Limit) WorkerRunId,Version FROM focus.WorkerRun
          WHERE Role=@ExpectedRole AND ScopeKey=@ScopeKey AND CONVERT(varbinary(256),ScopeKey)=CONVERT(varbinary(256),@ScopeKey)
            AND (Status='queued' OR (Status='running' AND LeaseUntilUtc<SYSUTCDATETIME()))
            AND ((Status='running' AND Attempts>=MaxAttempts)
                OR (Attempts<MaxAttempts AND (CancelRequestedAtUtc IS NOT NULL OR
                    Kind COLLATE Latin1_General_100_BIN2 IN (SELECT value FROM OPENJSON(@KindsJson) WHERE type=1))
                AND NOT (Kind COLLATE Latin1_General_100_BIN2='schedule' AND RequestedBy COLLATE Latin1_General_100_BIN2=N'pipeline'
                     AND IdempotencyKey COLLATE Latin1_General_100_BIN2 LIKE 'pipeline:PIP-%')))
          ORDER BY CreatedAtUtc,WorkerRunId;
        RETURN;
    END;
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
    IF @attempts >= @max
    BEGIN
        IF @status<>'running' THROW 51017, 'EXHAUSTED', 1;
        -- No fourth execution. The final owner expired. A cancellation
        -- recorded under this same lock wins and carries no result bytes.
        DECLARE @failure varbinary(max)=CONVERT(varbinary(max),'{"code":"EXHAUSTED","status":"error"}');
        UPDATE focus.WorkerRun SET
            Status=CASE WHEN CancelRequestedAtUtc IS NULL THEN 'failed' ELSE 'cancelled' END,
            ErrorCode=CASE WHEN CancelRequestedAtUtc IS NULL THEN 'EXHAUSTED' END,
            ResultReceipt=CASE WHEN CancelRequestedAtUtc IS NULL THEN @failure END,
            ResultSha=CASE WHEN CancelRequestedAtUtc IS NULL THEN focus.ufn_Sha256Hex(@failure) END,
            FinishedAtUtc=@now, LeaseOwner=NULL, LeaseUntilUtc=NULL, Version=Version+1
          WHERE WorkerRunId=@WorkerRunId AND Version=@ExpectedVersion
            AND Status='running' AND LeaseUntilUtc<@now;
        IF @@ROWCOUNT<>1 THROW 51012, 'CONTENDED', 1;
        COMMIT TRANSACTION;
        -- A null lease tells the client to surface exhaustion after it commits.
        SELECT @version+1 AS Version, CAST(NULL AS datetime2(6)) AS LeaseUntilUtc,
               @attempts AS Attempts, @role AS Role;
        RETURN;
    END;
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
    DECLARE @cancel datetime2(6);
    SELECT @role = Role, @cancel=CancelRequestedAtUtc,@previous = Status, @original = ResultSha, @receipt = ResultReceipt, @error = ErrorCode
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
    IF (@ResultReceipt IS NULL AND (@ResultSha IS NOT NULL OR @Status<>'cancelled'))
       OR (@ResultReceipt IS NOT NULL AND (@ResultSha IS NULL
           OR @ResultSha COLLATE Latin1_General_100_BIN2 <> focus.ufn_Sha256Hex(@ResultReceipt)))
        THROW 51032, 'PAYLOAD_SHA_MISMATCH', 1;
    IF @previous IN ('completed','failed','cancelled')
    BEGIN
        IF @original IS DISTINCT FROM @ResultSha OR @receipt IS DISTINCT FROM @ResultReceipt OR @previous <> @Status
           OR @error IS DISTINCT FROM @ErrorCode THROW 51033, 'IDEMPOTENCY_CONFLICT', 1;
        COMMIT TRANSACTION;
        RETURN;
    END;
    DECLARE @now datetime2(6) = SYSUTCDATETIME();
    IF @cancel IS NOT NULL AND @Status<>'cancelled'
        SELECT @Status='cancelled',@ResultSha=NULL,@ResultReceipt=NULL,@ErrorCode=NULL;
    UPDATE focus.WorkerRun SET Status = @Status, ResultSha = @ResultSha, ResultReceipt = @ResultReceipt,
           ErrorCode = @ErrorCode, FinishedAtUtc = @now, LeaseOwner = NULL, LeaseUntilUtc = NULL, Version = Version+1
     WHERE WorkerRunId = @WorkerRunId AND Status = 'running' AND Version = @ExpectedVersion
       AND LeaseOwner COLLATE Latin1_General_100_BIN2 = @LeaseOwner
       AND DATALENGTH(LeaseOwner) = DATALENGTH(@LeaseOwner) AND LeaseUntilUtc >= @now;
    IF @@ROWCOUNT <> 1 THROW 51034, 'LEASE_LOST', 1;
    COMMIT TRANSACTION;
END;
GO
REVOKE INSERT ON [focus].[RetentionRun] FROM [focus_pipeline_worker];
GO
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Minutes from CutoffUtc to the executable plan''s finalize commit (usp_FinalizePlanAcceptance: read model verified, head moved), C49. Round the original interval half up to two decimal places for reporting only.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PipelineRun', @level2type = N'COLUMN', @level2name = N'WindowMinutesUsed';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Elapsed time from CutoffUtc to executable finalize is at most BudgetMinutes, compared before rounding.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PipelineRun', @level2type = N'COLUMN', @level2name = N'WithinBudget';
GO
