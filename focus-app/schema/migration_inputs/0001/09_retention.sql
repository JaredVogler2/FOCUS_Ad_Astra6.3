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

-- Plan read models of plans that are not current, accepted more than @KeepDays ago. The manifest row stays (PurgedAtUtc set).
CREATE OR ALTER PROCEDURE focus.usp_PurgePlanReadModel
    @RetentionRunId varchar(80), @PolicyId varchar(80), @KeepDays int, @Apply bit, @Operator nvarchar(128), @Deleted bigint OUTPUT
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @KeepDays IS NULL OR @KeepDays < 7 THROW 51901, 'READ_MODEL_RETENTION_TOO_SHORT: keep at least 7 days', 1;
    DECLARE @started datetime2(6) = SYSUTCDATETIME(), @cutoff datetime2(6) = DATEADD(day, -@KeepDays, SYSUTCDATETIME());
    DECLARE @plans TABLE (PlanId varchar(80) PRIMARY KEY);
    INSERT @plans (PlanId)
    SELECT p.PlanId FROM focus.PublishedPlan AS p
    JOIN focus.PlanProjectionManifest AS m ON m.PlanId = p.PlanId AND m.PurgedAtUtc IS NULL
    WHERE p.AcceptedAtUtc < @cutoff AND NOT EXISTS (SELECT 1 FROM focus.PlanHead AS h WHERE h.PlanId = p.PlanId);
    DECLARE @eligible bigint =
        (SELECT COUNT_BIG(*) FROM focus.PlanCrewMember AS x JOIN @plans AS p ON p.PlanId = x.PlanId)
      + (SELECT COUNT_BIG(*) FROM focus.PlanAssignment AS x JOIN @plans AS p ON p.PlanId = x.PlanId)
      + (SELECT COUNT_BIG(*) FROM focus.PlanDuty AS x JOIN @plans AS p ON p.PlanId = x.PlanId)
      + (SELECT COUNT_BIG(*) FROM focus.PlanJobDisposition AS x JOIN @plans AS p ON p.PlanId = x.PlanId);
    SET @Deleted = 0;
    IF @Apply = 1
    BEGIN
        BEGIN TRANSACTION;
        DECLARE @lock int;
        EXEC @lock = sp_getapplock @Resource = N'FOCUS_RETENTION:PLAN_READ_MODEL', @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 30000;
        IF @lock < 0 THROW 51902, 'RETENTION_LOCK_UNAVAILABLE', 1;
        EXEC sp_set_session_context @key = N'focus_retention', @value = 1;
        DELETE x FROM focus.PlanCrewMember AS x JOIN @plans AS p ON p.PlanId = x.PlanId;     SET @Deleted += @@ROWCOUNT;
        DELETE x FROM focus.PlanAssignment AS x JOIN @plans AS p ON p.PlanId = x.PlanId;     SET @Deleted += @@ROWCOUNT;
        DELETE x FROM focus.PlanDuty AS x JOIN @plans AS p ON p.PlanId = x.PlanId;           SET @Deleted += @@ROWCOUNT;
        DELETE x FROM focus.PlanJobDisposition AS x JOIN @plans AS p ON p.PlanId = x.PlanId; SET @Deleted += @@ROWCOUNT;
        UPDATE m SET PurgedAtUtc = SYSUTCDATETIME() FROM focus.PlanProjectionManifest AS m JOIN @plans AS p ON p.PlanId = m.PlanId;
        EXEC sp_set_session_context @key = N'focus_retention', @value = 0;
        COMMIT TRANSACTION;
    END;
    -- PlanAircraftOutcome is small and kept forever for summary reporting; it is not purged.
    INSERT focus.RetentionRun (RetentionRunId, Kind, Applied, PolicyId, CutoffUtc, RowsEligible, RowsDeleted, Operator, StartedAtUtc, FinishedAtUtc, ReceiptPayload)
    VALUES (@RetentionRunId, 'PLAN_READ_MODEL', @Apply, @PolicyId, @cutoff, @eligible, @Deleted, @Operator, @started, SYSUTCDATETIME(),
            CAST(CONCAT('{"plans":', (SELECT COUNT(*) FROM @plans), ',"rebuild_from":"focus.PlanStage.PayloadGzip"}') AS varbinary(max)));
END;
GO

-- Snapshot projections (every focus table named Snapshot<Something> with a SnapshotId column) of snapshots older than
-- @KeepDays that no current plan head uses. focus.Snapshot itself (the immutable payload) is never deleted here.
CREATE OR ALTER PROCEDURE focus.usp_PurgeSnapshotProjections
    @RetentionRunId varchar(80), @PolicyId varchar(80), @KeepDays int, @Apply bit, @Operator nvarchar(128), @Deleted bigint OUTPUT
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @KeepDays IS NULL OR @KeepDays < 7 THROW 51903, 'SNAPSHOT_PROJECTION_RETENTION_TOO_SHORT: keep at least 7 days', 1;
    DECLARE @started datetime2(6) = SYSUTCDATETIME(), @cutoff datetime2(6) = DATEADD(day, -@KeepDays, SYSUTCDATETIME());
    CREATE TABLE #snapshots (SnapshotId varchar(80) PRIMARY KEY);
    INSERT #snapshots (SnapshotId)
    SELECT s.SnapshotId FROM focus.Snapshot AS s
    WHERE s.CreatedAtUtc < @cutoff
      AND NOT EXISTS (SELECT 1 FROM focus.PlanHead AS h JOIN focus.PublishedPlan AS p ON p.PlanId = h.PlanId WHERE p.SnapshotId = s.SnapshotId);
    DECLARE @tables TABLE (TableName sysname PRIMARY KEY);
    INSERT @tables (TableName)
    SELECT t.name FROM sys.tables AS t JOIN sys.schemas AS sc ON sc.schema_id = t.schema_id
    WHERE sc.name = N'focus' AND t.name LIKE N'Snapshot[A-Z]%'
      AND EXISTS (SELECT 1 FROM sys.columns AS c WHERE c.object_id = t.object_id AND c.name = N'SnapshotId');
    DECLARE @name sysname, @sql nvarchar(max), @n bigint, @eligible bigint = 0;
    SET @Deleted = 0;
    IF @Apply = 1
    BEGIN
        DECLARE @lock int;
        BEGIN TRANSACTION;
        EXEC @lock = sp_getapplock @Resource = N'FOCUS_RETENTION:SNAPSHOT_PROJECTION', @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 30000;
        IF @lock < 0 THROW 51904, 'RETENTION_LOCK_UNAVAILABLE', 1;
        EXEC sp_set_session_context @key = N'focus_retention', @value = 1;
    END;
    DECLARE c CURSOR LOCAL FAST_FORWARD FOR SELECT TableName FROM @tables ORDER BY TableName;
    OPEN c; FETCH NEXT FROM c INTO @name;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        SET @sql = N'SELECT @n = COUNT_BIG(*) FROM focus.' + QUOTENAME(@name) + N' AS x JOIN #snapshots AS s ON s.SnapshotId = x.SnapshotId;';
        EXEC sp_executesql @sql, N'@n bigint OUTPUT', @n = @n OUTPUT;
        SET @eligible += @n;
        IF @Apply = 1
        BEGIN
            SET @sql = N'DELETE x FROM focus.' + QUOTENAME(@name) + N' AS x JOIN #snapshots AS s ON s.SnapshotId = x.SnapshotId; SET @n = @@ROWCOUNT;';
            EXEC sp_executesql @sql, N'@n bigint OUTPUT', @n = @n OUTPUT;
            SET @Deleted += @n;
        END;
        FETCH NEXT FROM c INTO @name;
    END;
    CLOSE c; DEALLOCATE c;
    IF @Apply = 1
    BEGIN
        EXEC sp_set_session_context @key = N'focus_retention', @value = 0;
        COMMIT TRANSACTION;
    END;
    INSERT focus.RetentionRun (RetentionRunId, Kind, Applied, PolicyId, CutoffUtc, RowsEligible, RowsDeleted, Operator, StartedAtUtc, FinishedAtUtc, ReceiptPayload)
    VALUES (@RetentionRunId, 'SNAPSHOT_PROJECTION', @Apply, @PolicyId, @cutoff, @eligible, @Deleted, @Operator, @started, SYSUTCDATETIME(),
            CAST(CONCAT('{"snapshots":', (SELECT COUNT(*) FROM #snapshots), ',"tables":', (SELECT COUNT(*) FROM @tables), ',"rebuild_from":"focus.Snapshot.PayloadGzip"}') AS varbinary(max)));
END;
GO

-- Per-unit evaluation evidence after the owner's 90 days (D-25), only where every GOAL evaluation using it has its job record.
CREATE OR ALTER PROCEDURE focus.usp_PurgeEvaluationEvidence
    @RetentionRunId varchar(80), @PolicyId varchar(80), @Apply bit, @Operator nvarchar(128), @Deleted bigint OUTPUT
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    DECLARE @started datetime2(6) = SYSUTCDATETIME();
    CREATE TABLE #evidence (EvidenceSha char(64) PRIMARY KEY);
    INSERT #evidence (EvidenceSha)
    SELECT ev.EvidenceSha FROM focus.EvaluationEvidence AS ev
    WHERE ev.PurgeEligibleAtUtc < SYSUTCDATETIME()
      AND NOT EXISTS (SELECT 1 FROM focus.Evaluation AS e
                      WHERE e.EvidenceSha = ev.EvidenceSha AND e.Kind = 'GOAL'
                        AND NOT EXISTS (SELECT 1 FROM focus.JobOutcome AS j WHERE j.EvaluationId = e.EvaluationId));
    DECLARE @eligible bigint = (SELECT COUNT_BIG(*) FROM #evidence);
    SET @Deleted = 0;
    IF @Apply = 1
    BEGIN
        BEGIN TRANSACTION;
        DECLARE @lock int;
        EXEC @lock = sp_getapplock @Resource = N'FOCUS_RETENTION:EVALUATION_EVIDENCE', @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 30000;
        IF @lock < 0 THROW 51905, 'RETENTION_LOCK_UNAVAILABLE', 1;
        EXEC sp_set_session_context @key = N'focus_retention', @value = 1;
        DELETE ev FROM focus.EvaluationEvidence AS ev JOIN #evidence AS x ON x.EvidenceSha = ev.EvidenceSha;
        SET @Deleted = @@ROWCOUNT;
        EXEC sp_set_session_context @key = N'focus_retention', @value = 0;
        COMMIT TRANSACTION;
    END;
    INSERT focus.RetentionRun (RetentionRunId, Kind, Applied, PolicyId, CutoffUtc, RowsEligible, RowsDeleted, Operator, StartedAtUtc, FinishedAtUtc, ReceiptPayload)
    VALUES (@RetentionRunId, 'EVALUATION_EVIDENCE', @Apply, @PolicyId, @started, @eligible, @Deleted, @Operator, @started, SYSUTCDATETIME(),
            CAST('{"rule":"older than 90 days and every GOAL evaluation has focus.JobOutcome rows","surface":"DETAILS_EXPIRED"}' AS varbinary(max)));
END;
GO

-- Twin cells older than @KeepDays (rebuildable from read models and evaluations).
CREATE OR ALTER PROCEDURE focus.usp_PurgeTwinCells
    @RetentionRunId varchar(80), @PolicyId varchar(80), @KeepDays int, @Apply bit, @Operator nvarchar(128), @Deleted bigint OUTPUT
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @KeepDays IS NULL OR @KeepDays < 7 THROW 51906, 'TWIN_RETENTION_TOO_SHORT: keep at least 7 days', 1;
    DECLARE @started datetime2(6) = SYSUTCDATETIME(), @cutoff datetime2(6) = DATEADD(day, -@KeepDays, SYSUTCDATETIME());
    DECLARE @eligible bigint = (SELECT COUNT_BIG(*) FROM focus.TwinCell WHERE BuiltAtUtc < @cutoff);
    SET @Deleted = 0;
    IF @Apply = 1
    BEGIN
        DELETE FROM focus.TwinCell WHERE BuiltAtUtc < @cutoff;
        SET @Deleted = @@ROWCOUNT;
        DELETE b FROM focus.TwinBuild AS b
        WHERE b.BuiltAtUtc < @cutoff AND NOT EXISTS (SELECT 1 FROM focus.TwinCell AS c WHERE c.TwinKey = b.TwinKey);
        SET @Deleted += @@ROWCOUNT;
    END;
    INSERT focus.RetentionRun (RetentionRunId, Kind, Applied, PolicyId, CutoffUtc, RowsEligible, RowsDeleted, Operator, StartedAtUtc, FinishedAtUtc, ReceiptPayload)
    VALUES (@RetentionRunId, 'PLAN_READ_MODEL', @Apply, @PolicyId, @cutoff, @eligible, @Deleted, @Operator, @started, SYSUTCDATETIME(),
            CAST('{"table":"focus.TwinCell","rebuild_from":"read models and canonical evaluations"}' AS varbinary(max)));
END;
GO
