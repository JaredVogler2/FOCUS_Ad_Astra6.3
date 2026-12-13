-- 09_retention.sql — retention purges (hand-written). Executed only by focus_retention.
-- Retention NEVER deletes accepted plans, frozen goals, events, claims, decisions, evaluations, policies, source-run
-- receipts or audit rows. It deletes only:
--   * rebuildable projections (plan read models, snapshot projections, twin cells) — each verified rebuildable from an
--     immutable payload that is kept; and
--   * per-unit evaluation evidence after the retention period (D-25). Every GOAL revision using the evidence
--     and the current revision of each corresponding team-shift must have compact job records (focus.JobOutcome).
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
