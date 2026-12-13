-- 05_observations.sql — observation recording procedures and review views (stage 21).
-- Hand-written; applied after sql/ddl/* and 01_append_only_triggers.sql by tools/verify_sql_server.sh.
-- Target: SQL Server 2022. Error numbers 51500–51549 (51550+ are reserved for generated lifecycle triggers).
--
-- Contract shared by every procedure here:
--   * The Python evaluator (focus/performance/actuals.py, lifecycle.py, disruption.py, amendments.py) is the rule
--     authority. These procedures re-check only the invariants that must never be violated in storage, and make every
--     write idempotent: replaying identical content is a no-op; different content under the same key is
--     REVISION_CONTENT_CONFLICT and the first ingestion stays the as-known truth.
--   * Payload bytes are canonical UTF-8 JSON. Batch procedures receive them base64-encoded inside a JSON array
--     ("payload_b64") and re-hash them (SHA-256) against "content_sha"; single-record procedures receive varbinary and
--     re-hash. Never CONVERT(varbinary, nvarchar): that yields UTF-16 bytes, not the canonical UTF-8 the hashes cover
--     (the first build's 006/007/008 procedures had this defect).
--   * The observation head moves LAST (usp_RecordObservationRun), by optimistic version, forward in as-of time only.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- Batch append of lifecycle / reported / derived / commitment events. Returns two result sets:
--   1) summary (Offered, Inserted, Duplicates, Conflicts)
--   2) conflicts (DedupeKey, ExistingContentSha, OfferedContentSha) for the caller to quarantine
-- JSON item: {"event_id","dedupe_key","feed","origin","event_type","line_number","job_id","phase_id","person_id",
--             "verified","effective_at_utc","recorded_at_utc","observed_at_utc","ingested_at_utc","source_sequence",
--             "source_revision","supersedes_event_id","content_sha","payload_b64"}
CREATE OR ALTER PROCEDURE focus.usp_AppendEvents
    @ScopeKey nvarchar(128),
    @EventsJson nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    DECLARE @e TABLE (
        EventId varchar(80) NOT NULL PRIMARY KEY, DedupeKey varchar(256) NOT NULL UNIQUE, Feed varchar(32) NULL,
        Origin varchar(12) NOT NULL, EventType varchar(48) NOT NULL, LineNumber int NULL, JobId varchar(80) NULL,
        PhaseId varchar(80) NULL, PersonId varchar(80) NULL, Verified bit NOT NULL, EffectiveAtUtc datetime2(6) NOT NULL,
        RecordedAtUtc datetime2(6) NOT NULL, ObservedAtUtc datetime2(6) NOT NULL, IngestedAtUtc datetime2(6) NOT NULL,
        SourceSequence bigint NULL, SourceRevision varchar(128) NOT NULL, SupersedesEventId varchar(80) NULL,
        ContentSha char(64) NOT NULL, Payload varbinary(max) NOT NULL, Inserted bit NOT NULL DEFAULT 0);
    INSERT INTO @e (EventId, DedupeKey, Feed, Origin, EventType, LineNumber, JobId, PhaseId, PersonId, Verified,
                    EffectiveAtUtc, RecordedAtUtc, ObservedAtUtc, IngestedAtUtc, SourceSequence, SourceRevision,
                    SupersedesEventId, ContentSha, Payload)
    SELECT j.event_id, j.dedupe_key, j.feed, j.origin, j.event_type, j.line_number, j.job_id, j.phase_id, j.person_id,
           j.verified, j.effective_at_utc, j.recorded_at_utc, j.observed_at_utc, j.ingested_at_utc, j.source_sequence,
           j.source_revision, j.supersedes_event_id, LOWER(j.content_sha), b.Bytes
    FROM OPENJSON(@EventsJson) WITH (
        event_id varchar(80), dedupe_key varchar(256), feed varchar(32), origin varchar(12), event_type varchar(48),
        line_number int, job_id varchar(80), phase_id varchar(80), person_id varchar(80), verified bit,
        effective_at_utc datetime2(6), recorded_at_utc datetime2(6), observed_at_utc datetime2(6),
        ingested_at_utc datetime2(6), source_sequence bigint, source_revision varchar(128),
        supersedes_event_id varchar(80), content_sha char(64), payload_b64 varchar(max)) j
    CROSS APPLY (SELECT CAST(N'' AS xml).value('xs:base64Binary(sql:column("j.payload_b64"))', 'varbinary(max)') AS Bytes) b;

    IF EXISTS (SELECT 1 FROM @e WHERE LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', Payload), 2)) <> ContentSha)
        THROW 51505, 'PAYLOAD_SHA_MISMATCH: an event payload does not hash to its declared content_sha', 1;

    DECLARE @offered int = (SELECT COUNT(*) FROM @e);
    BEGIN TRANSACTION;
    -- Existing rows under the same dedupe key: identical content = duplicate, different content = conflict.
    UPDATE e SET Inserted = 1                                   -- mark "already present" so it is never re-inserted
    FROM @e e JOIN focus.Event x WITH (UPDLOCK, HOLDLOCK) ON x.ScopeKey = @ScopeKey AND x.DedupeKey = e.DedupeKey;
    DECLARE @conflicts TABLE (DedupeKey varchar(256), ExistingContentSha char(64), OfferedContentSha char(64));
    INSERT INTO @conflicts SELECT e.DedupeKey, x.ContentSha, e.ContentSha
    FROM @e e JOIN focus.Event x ON x.ScopeKey = @ScopeKey AND x.DedupeKey = e.DedupeKey WHERE x.ContentSha <> e.ContentSha;
    DECLARE @duplicates int = (SELECT COUNT(*) FROM @e e JOIN focus.Event x ON x.ScopeKey = @ScopeKey AND x.DedupeKey = e.DedupeKey
                               WHERE x.ContentSha = e.ContentSha);
    -- Insert in waves so a correction can supersede an event admitted in the same batch (self-referencing FK).
    DECLARE @inserted int = 0, @wave int = 1;
    WHILE @wave > 0
    BEGIN
        INSERT INTO focus.Event (EventId, ScopeKey, DedupeKey, Feed, Origin, EventType, LineNumber, JobId, PhaseId, PersonId,
                                 Verified, EffectiveAtUtc, RecordedAtUtc, ObservedAtUtc, IngestedAtUtc, SourceSequence,
                                 SourceRevision, SupersedesEventId, ContentSha, Payload)
        SELECT e.EventId, @ScopeKey, e.DedupeKey, e.Feed, e.Origin, e.EventType, e.LineNumber, e.JobId, e.PhaseId, e.PersonId,
               e.Verified, e.EffectiveAtUtc, e.RecordedAtUtc, e.ObservedAtUtc, e.IngestedAtUtc, e.SourceSequence,
               e.SourceRevision, e.SupersedesEventId, e.ContentSha, e.Payload
        FROM @e e
        WHERE e.Inserted = 0
          AND (e.SupersedesEventId IS NULL OR EXISTS (SELECT 1 FROM focus.Event s WHERE s.EventId = e.SupersedesEventId));
        SET @wave = @@ROWCOUNT;
        SET @inserted += @wave;
        UPDATE e SET Inserted = 1 FROM @e e WHERE e.Inserted = 0 AND EXISTS (SELECT 1 FROM focus.Event x WHERE x.EventId = e.EventId);
    END;
    IF EXISTS (SELECT 1 FROM @e WHERE Inserted = 0)
        THROW 51506, 'SUPERSEDED_EVENT_NOT_FOUND: a VOIDED/CORRECTION event names an event that is neither stored nor in the batch', 1;
    COMMIT TRANSACTION;
    SELECT @offered AS Offered, @inserted AS Inserted, @duplicates AS Duplicates, (SELECT COUNT(*) FROM @conflicts) AS Conflicts;
    SELECT DedupeKey, ExistingContentSha, OfferedContentSha FROM @conflicts ORDER BY DedupeKey;
END;
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- Batch append of admitted actual intervals. Same idempotency and result sets as usp_AppendEvents.
-- JSON item: {"interval_id","source_key","source_revision","phase_id","person_id","start_utc","end_utc","is_voided",
--             "ingested_at_utc","content_sha","payload_b64"}
CREATE OR ALTER PROCEDURE focus.usp_AppendActualIntervals
    @ScopeKey nvarchar(128),
    @IntervalsJson nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    DECLARE @i TABLE (
        IntervalId varchar(80) NOT NULL PRIMARY KEY, SourceKey nvarchar(160) NOT NULL, SourceRevision nvarchar(64) NOT NULL,
        PhaseId varchar(80) NOT NULL, PersonId varchar(80) NOT NULL, StartUtc datetime2(6) NOT NULL, EndUtc datetime2(6) NOT NULL,
        IsVoided bit NOT NULL, IngestedAtUtc datetime2(6) NOT NULL, ContentSha char(64) NOT NULL, Payload varbinary(max) NOT NULL,
        UNIQUE (SourceKey, SourceRevision));
    INSERT INTO @i
    SELECT j.interval_id, j.source_key, j.source_revision, j.phase_id, j.person_id, j.start_utc, j.end_utc, j.is_voided,
           j.ingested_at_utc, LOWER(j.content_sha), b.Bytes
    FROM OPENJSON(@IntervalsJson) WITH (
        interval_id varchar(80), source_key nvarchar(160), source_revision nvarchar(64), phase_id varchar(80),
        person_id varchar(80), start_utc datetime2(6), end_utc datetime2(6), is_voided bit, ingested_at_utc datetime2(6),
        content_sha char(64), payload_b64 varchar(max)) j
    CROSS APPLY (SELECT CAST(N'' AS xml).value('xs:base64Binary(sql:column("j.payload_b64"))', 'varbinary(max)') AS Bytes) b;
    IF EXISTS (SELECT 1 FROM @i WHERE LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', Payload), 2)) <> ContentSha)
        THROW 51507, 'PAYLOAD_SHA_MISMATCH: an interval payload does not hash to its declared content_sha', 1;
    BEGIN TRANSACTION;
    DECLARE @conflicts TABLE (SourceKey nvarchar(160), SourceRevision nvarchar(64), ExistingContentSha char(64), OfferedContentSha char(64));
    INSERT INTO @conflicts
    SELECT i.SourceKey, i.SourceRevision, x.ContentSha, i.ContentSha
    FROM @i i JOIN focus.ActualInterval x WITH (UPDLOCK, HOLDLOCK)
      ON x.ScopeKey = @ScopeKey AND x.SourceKey = i.SourceKey AND x.SourceRevision = i.SourceRevision
    WHERE x.ContentSha <> i.ContentSha;
    DECLARE @duplicates int = (SELECT COUNT(*) FROM @i i JOIN focus.ActualInterval x
                                 ON x.ScopeKey = @ScopeKey AND x.SourceKey = i.SourceKey AND x.SourceRevision = i.SourceRevision
                               WHERE x.ContentSha = i.ContentSha);
    INSERT INTO focus.ActualInterval (IntervalId, ScopeKey, SourceKey, SourceRevision, PhaseId, PersonId, StartUtc, EndUtc,
                                      IsVoided, IngestedAtUtc, ContentSha, Payload)
    SELECT i.IntervalId, @ScopeKey, i.SourceKey, i.SourceRevision, i.PhaseId, i.PersonId, i.StartUtc, i.EndUtc, i.IsVoided,
           i.IngestedAtUtc, i.ContentSha, i.Payload
    FROM @i i
    WHERE NOT EXISTS (SELECT 1 FROM focus.ActualInterval x
                      WHERE x.ScopeKey = @ScopeKey AND x.SourceKey = i.SourceKey AND x.SourceRevision = i.SourceRevision);
    DECLARE @inserted int = @@ROWCOUNT;
    COMMIT TRANSACTION;
    SELECT (SELECT COUNT(*) FROM @i) AS Offered, @inserted AS Inserted, @duplicates AS Duplicates, (SELECT COUNT(*) FROM @conflicts) AS Conflicts;
    SELECT SourceKey, SourceRevision, ExistingContentSha, OfferedContentSha FROM @conflicts ORDER BY SourceKey, SourceRevision;
END;
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- Batch append of defect-origin evidence (no revisions: any change under the same key is a conflict).
-- JSON item: {"evidence_id","job_id","root_job_id","rework_class","origin_team","evidence_ref","ingested_at_utc",
--             "content_sha","payload_b64"}
CREATE OR ALTER PROCEDURE focus.usp_AppendDefectEvidence
    @ScopeKey nvarchar(128),
    @DefectsJson nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    DECLARE @d TABLE (
        EvidenceId varchar(80) NOT NULL PRIMARY KEY, JobId varchar(80) NOT NULL, RootJobId varchar(80) NULL,
        ReworkClass varchar(4) NOT NULL, OriginTeam nvarchar(80) NOT NULL, EvidenceRef nvarchar(256) NOT NULL,
        IngestedAtUtc datetime2(6) NOT NULL, ContentSha char(64) NOT NULL, Payload varbinary(max) NOT NULL);
    INSERT INTO @d
    SELECT j.evidence_id, j.job_id, j.root_job_id, j.rework_class, j.origin_team, j.evidence_ref, j.ingested_at_utc,
           LOWER(j.content_sha), b.Bytes
    FROM OPENJSON(@DefectsJson) WITH (
        evidence_id varchar(80), job_id varchar(80), root_job_id varchar(80), rework_class varchar(4),
        origin_team nvarchar(80), evidence_ref nvarchar(256), ingested_at_utc datetime2(6), content_sha char(64),
        payload_b64 varchar(max)) j
    CROSS APPLY (SELECT CAST(N'' AS xml).value('xs:base64Binary(sql:column("j.payload_b64"))', 'varbinary(max)') AS Bytes) b;
    IF EXISTS (SELECT 1 FROM @d WHERE LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', Payload), 2)) <> ContentSha)
        THROW 51508, 'PAYLOAD_SHA_MISMATCH: a defect-evidence payload does not hash to its declared content_sha', 1;
    BEGIN TRANSACTION;
    DECLARE @conflicts TABLE (EvidenceId varchar(80), ExistingContentSha char(64), OfferedContentSha char(64));
    INSERT INTO @conflicts SELECT d.EvidenceId, x.ContentSha, d.ContentSha
    FROM @d d JOIN focus.DefectEvidence x WITH (UPDLOCK, HOLDLOCK) ON x.EvidenceId = d.EvidenceId WHERE x.ContentSha <> d.ContentSha;
    DECLARE @duplicates int = (SELECT COUNT(*) FROM @d d JOIN focus.DefectEvidence x ON x.EvidenceId = d.EvidenceId AND x.ContentSha = d.ContentSha);
    INSERT INTO focus.DefectEvidence (EvidenceId, ScopeKey, JobId, RootJobId, ReworkClass, OriginTeam, EvidenceRef,
                                      IngestedAtUtc, ContentSha, Payload)
    SELECT d.EvidenceId, @ScopeKey, d.JobId, d.RootJobId, d.ReworkClass, d.OriginTeam, d.EvidenceRef, d.IngestedAtUtc,
           d.ContentSha, d.Payload
    FROM @d d WHERE NOT EXISTS (SELECT 1 FROM focus.DefectEvidence x WHERE x.EvidenceId = d.EvidenceId);
    DECLARE @inserted int = @@ROWCOUNT;
    COMMIT TRANSACTION;
    SELECT (SELECT COUNT(*) FROM @d) AS Offered, @inserted AS Inserted, @duplicates AS Duplicates, (SELECT COUNT(*) FROM @conflicts) AS Conflicts;
    SELECT EvidenceId, ExistingContentSha, OfferedContentSha FROM @conflicts ORDER BY EvidenceId;
END;
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- Batch append of derived sequence violations. A violation is permanent: re-deriving it with different content is
-- returned as a conflict (the caller quarantines VIOLATION_REDERIVATION_DIFFERS); the first record stands.
-- JSON item: {"violation_id","phase_id","effective_at_utc","trigger_kind","trigger_source","trigger_event_id",
--             "trigger_interval_id","is_discretionary","classification","graph_snapshot_id","detected_at_utc",
--             "content_sha","payload_b64"}
CREATE OR ALTER PROCEDURE focus.usp_AppendSequenceViolations
    @ScopeKey nvarchar(128),
    @ViolationsJson nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    DECLARE @v TABLE (
        ViolationId varchar(80) NOT NULL PRIMARY KEY, PhaseId varchar(80) NOT NULL, EffectiveAtUtc datetime2(6) NOT NULL,
        TriggerKind varchar(8) NOT NULL, TriggerSource varchar(8) NOT NULL, TriggerEventId varchar(80) NULL,
        TriggerIntervalId varchar(80) NULL, IsDiscretionary bit NULL, Classification varchar(48) NOT NULL,
        GraphSnapshotId varchar(80) NOT NULL, DetectedAtUtc datetime2(6) NOT NULL, ContentSha char(64) NOT NULL,
        Payload varbinary(max) NOT NULL);
    INSERT INTO @v
    SELECT j.violation_id, j.phase_id, j.effective_at_utc, j.trigger_kind, j.trigger_source, j.trigger_event_id,
           j.trigger_interval_id, j.is_discretionary, j.classification, j.graph_snapshot_id, j.detected_at_utc,
           LOWER(j.content_sha), b.Bytes
    FROM OPENJSON(@ViolationsJson) WITH (
        violation_id varchar(80), phase_id varchar(80), effective_at_utc datetime2(6), trigger_kind varchar(8),
        trigger_source varchar(8), trigger_event_id varchar(80), trigger_interval_id varchar(80), is_discretionary bit,
        classification varchar(48), graph_snapshot_id varchar(80), detected_at_utc datetime2(6), content_sha char(64),
        payload_b64 varchar(max)) j
    CROSS APPLY (SELECT CAST(N'' AS xml).value('xs:base64Binary(sql:column("j.payload_b64"))', 'varbinary(max)') AS Bytes) b;
    IF EXISTS (SELECT 1 FROM @v WHERE LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', Payload), 2)) <> ContentSha)
        THROW 51509, 'PAYLOAD_SHA_MISMATCH: a violation payload does not hash to its declared content_sha', 1;
    BEGIN TRANSACTION;
    DECLARE @conflicts TABLE (ViolationId varchar(80), ExistingContentSha char(64), OfferedContentSha char(64));
    INSERT INTO @conflicts SELECT v.ViolationId, x.ContentSha, v.ContentSha
    FROM @v v JOIN focus.SequenceViolation x WITH (UPDLOCK, HOLDLOCK) ON x.ViolationId = v.ViolationId WHERE x.ContentSha <> v.ContentSha;
    DECLARE @duplicates int = (SELECT COUNT(*) FROM @v v JOIN focus.SequenceViolation x ON x.ViolationId = v.ViolationId AND x.ContentSha = v.ContentSha);
    INSERT INTO focus.SequenceViolation (ViolationId, ScopeKey, PhaseId, EffectiveAtUtc, TriggerKind, TriggerSource,
                                         TriggerEventId, TriggerIntervalId, IsDiscretionary, Classification,
                                         GraphSnapshotId, DetectedAtUtc, ContentSha, Payload)
    SELECT v.ViolationId, @ScopeKey, v.PhaseId, v.EffectiveAtUtc, v.TriggerKind, v.TriggerSource, v.TriggerEventId,
           v.TriggerIntervalId, v.IsDiscretionary, v.Classification, v.GraphSnapshotId, v.DetectedAtUtc, v.ContentSha, v.Payload
    FROM @v v WHERE NOT EXISTS (SELECT 1 FROM focus.SequenceViolation x WHERE x.ViolationId = v.ViolationId);
    DECLARE @inserted int = @@ROWCOUNT;
    COMMIT TRANSACTION;
    SELECT (SELECT COUNT(*) FROM @v) AS Offered, @inserted AS Inserted, @duplicates AS Duplicates, (SELECT COUNT(*) FROM @conflicts) AS Conflicts;
    SELECT ViolationId, ExistingContentSha, OfferedContentSha FROM @conflicts ORDER BY ViolationId;
END;
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- One approved, feasible emergency addition (command or goal_amendments feed). Accepted only inside the goal's shift
-- window; B grows, B0 and original units never change. When the team-shift's plan of record froze no units (B0 = 0) and
-- therefore wrote no goal row, a zero-minute focus.FrozenGoal row is created so the amendment, claims and decisions
-- keep a goal reference without inventing B0.
CREATE OR ALTER PROCEDURE focus.usp_RecordAmendment
    @AmendmentId varchar(80), @ScopeKey nvarchar(128), @GoalId varchar(80),
    @UnitId varchar(80), @JobId varchar(80), @PhaseId varchar(80), @LineNumber int, @Soi varchar(40), @Basis varchar(32),
    @AddedPersonMinutesDisplay decimal(19,6), @FeasibilityRef nvarchar(400), @Authority nvarchar(128),
    @DecisionAtUtc datetime2(6), @IngestedAtUtc datetime2(6), @ContentSha char(64), @Payload varbinary(max),
    -- used only when the goal row does not exist yet (B0 = 0 team-shift):
    @PlanId varchar(80) = NULL, @Team nvarchar(80) = NULL, @ShiftId varchar(48) = NULL, @ShiftDate date = NULL,
    @ShiftNumber tinyint = NULL, @WindowStartUtc datetime2(6) = NULL, @WindowEndUtc datetime2(6) = NULL,
    @OvertimeEndUtc datetime2(6) = NULL, @EmptyGoalMembershipSha char(64) = NULL, @EmptyGoalPayload varbinary(max) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @Payload), 2)) <> LOWER(@ContentSha)
        THROW 51536, 'PAYLOAD_SHA_MISMATCH: the amendment payload does not hash to its declared content sha', 1;
    BEGIN TRANSACTION;
    DECLARE @existingSha char(64) = (SELECT ContentSha FROM focus.GoalAmendment WITH (UPDLOCK, HOLDLOCK) WHERE AmendmentId = @AmendmentId);
    IF @existingSha IS NOT NULL
    BEGIN
        IF @existingSha <> LOWER(@ContentSha)
            THROW 51530, 'REVISION_CONTENT_CONFLICT: the amendment was first recorded with different content', 1;
        COMMIT TRANSACTION;
        SELECT CAST(1 AS bit) AS Replayed, @GoalId AS GoalId;
        RETURN;
    END;
    IF NOT EXISTS (SELECT 1 FROM focus.FrozenGoal WITH (UPDLOCK, HOLDLOCK) WHERE GoalId = @GoalId)
    BEGIN
        IF @PlanId IS NULL OR @Team IS NULL OR @ShiftId IS NULL OR @ShiftDate IS NULL OR @ShiftNumber IS NULL
           OR @WindowStartUtc IS NULL OR @WindowEndUtc IS NULL OR @EmptyGoalMembershipSha IS NULL OR @EmptyGoalPayload IS NULL
            THROW 51535, 'GOAL_NOT_FOUND: no goal row and no plan-of-record data to create the zero-minute goal', 1;
        INSERT INTO focus.FrozenGoal (GoalId, PlanId, ScopeKey, Team, ShiftId, ShiftDate, ShiftNumber, WindowStartUtc,
                                      WindowEndUtc, OvertimeEndUtc, OriginalPersonMinutesDisplay, UnitCount, MembershipSha,
                                      Payload, CreatedAtUtc)
        VALUES (@GoalId, @PlanId, @ScopeKey, @Team, @ShiftId, @ShiftDate, @ShiftNumber, @WindowStartUtc, @WindowEndUtc,
                @OvertimeEndUtc, 0, 0, LOWER(@EmptyGoalMembershipSha), @EmptyGoalPayload, @IngestedAtUtc);
    END;
    DECLARE @ws datetime2(6), @we datetime2(6);
    SELECT @ws = WindowStartUtc, @we = WindowEndUtc FROM focus.FrozenGoal WHERE GoalId = @GoalId;
    IF @DecisionAtUtc < @ws THROW 51531, 'SHIFT_NOT_STARTED: an amendment is accepted only during its shift', 1;
    IF @DecisionAtUtc >= @we THROW 51532, 'SHIFT_ENDED: an amendment is accepted only during its shift', 1;
    IF EXISTS (SELECT 1 FROM focus.GoalUnit WHERE GoalId = @GoalId AND PhaseId = @PhaseId)
        THROW 51533, 'ALREADY_IN_GOAL: the phase is an original unit of this goal', 1;
    IF EXISTS (SELECT 1 FROM focus.GoalAmendment WHERE GoalId = @GoalId AND PhaseId = @PhaseId)
        THROW 51534, 'ALREADY_AMENDED: the phase was already added to this goal', 1;
    INSERT INTO focus.GoalAmendment (AmendmentId, ScopeKey, GoalId, UnitId, JobId, PhaseId, LineNumber, Soi, Basis,
                                     AddedPersonMinutesDisplay, FeasibilityRef, Authority, DecisionAtUtc, IngestedAtUtc,
                                     ContentSha, Payload)
    VALUES (@AmendmentId, @ScopeKey, @GoalId, @UnitId, @JobId, @PhaseId, @LineNumber, @Soi, @Basis,
            @AddedPersonMinutesDisplay, @FeasibilityRef, @Authority, @DecisionAtUtc, @IngestedAtUtc, LOWER(@ContentSha), @Payload);
    COMMIT TRANSACTION;
    SELECT CAST(0 AS bit) AS Replayed, @GoalId AS GoalId;
END;
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- One claim revision with the units it names. A claim is evidence, never relief.
-- @UnitsJson: [{"unit_id":"UNIT-…","origin":"ORIGINAL"|"AMENDMENT"}, …] — every unit must belong to the claim's goal.
CREATE OR ALTER PROCEDURE focus.usp_RecordClaim
    @ClaimId varchar(80), @ScopeKey nvarchar(128), @GoalId varchar(80), @Cause varchar(32), @Status varchar(16),
    @Attribution varchar(8), @GoalTeam nvarchar(80), @OriginTeam nvarchar(80) = NULL, @ExecutingTeam nvarchar(80) = NULL,
    @Notes nvarchar(2000) = NULL, @EvidenceRefCount int, @ReportedBy nvarchar(128), @ReportedAtUtc datetime2(6),
    @IngestedAtUtc datetime2(6), @SupersedesClaimId varchar(80) = NULL, @ContentSha char(64), @Payload varbinary(max),
    @UnitsJson nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @Payload), 2)) <> LOWER(@ContentSha)
        THROW 51514, 'PAYLOAD_SHA_MISMATCH: the claim payload does not hash to its declared content sha', 1;
    DECLARE @u TABLE (UnitId varchar(80) NOT NULL PRIMARY KEY, UnitOrigin varchar(10) NOT NULL);
    INSERT INTO @u SELECT DISTINCT unit_id, origin FROM OPENJSON(@UnitsJson) WITH (unit_id varchar(80), origin varchar(10));
    IF NOT EXISTS (SELECT 1 FROM @u) THROW 51513, 'CLAIM_UNITS_REQUIRED: a claim names at least one missed unit', 1;
    BEGIN TRANSACTION;
    DECLARE @existingSha char(64) = (SELECT ContentSha FROM focus.DisruptionClaim WITH (UPDLOCK, HOLDLOCK) WHERE ClaimId = @ClaimId);
    IF @existingSha IS NOT NULL
    BEGIN
        IF @existingSha <> LOWER(@ContentSha)
            THROW 51510, 'REVISION_CONTENT_CONFLICT: the claim was first recorded with different content', 1;
        COMMIT TRANSACTION;
        SELECT CAST(1 AS bit) AS Replayed;
        RETURN;
    END;
    IF @SupersedesClaimId IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM focus.DisruptionClaim WHERE ClaimId = @SupersedesClaimId AND GoalId = @GoalId)
        THROW 51511, 'SUPERSEDED_CLAIM_NOT_FOUND: the superseded claim does not exist on this goal', 1;
    IF EXISTS (SELECT 1 FROM @u u WHERE
                 (u.UnitOrigin = 'ORIGINAL'  AND NOT EXISTS (SELECT 1 FROM focus.GoalUnit g      WHERE g.UnitId = u.UnitId AND g.GoalId = @GoalId))
              OR (u.UnitOrigin = 'AMENDMENT' AND NOT EXISTS (SELECT 1 FROM focus.GoalAmendment a WHERE a.UnitId = u.UnitId AND a.GoalId = @GoalId))
              OR u.UnitOrigin NOT IN ('ORIGINAL', 'AMENDMENT'))
        THROW 51512, 'UNIT_NOT_IN_GOAL: a claimed unit is not an earning unit of the claim''s goal', 1;
    INSERT INTO focus.DisruptionClaim (ClaimId, ScopeKey, GoalId, Cause, Status, Attribution, GoalTeam, OriginTeam,
                                       ExecutingTeam, Notes, EvidenceRefCount, ReportedBy, ReportedAtUtc, IngestedAtUtc,
                                       SupersedesClaimId, ContentSha, Payload)
    VALUES (@ClaimId, @ScopeKey, @GoalId, @Cause, @Status, @Attribution, @GoalTeam, @OriginTeam, @ExecutingTeam, @Notes,
            @EvidenceRefCount, @ReportedBy, @ReportedAtUtc, @IngestedAtUtc, @SupersedesClaimId, LOWER(@ContentSha), @Payload);
    INSERT INTO focus.ClaimUnit (ClaimId, UnitId, UnitOrigin, OriginalUnitId, AmendmentUnitId)
    SELECT @ClaimId, u.UnitId, u.UnitOrigin,
           CASE WHEN u.UnitOrigin = 'ORIGINAL' THEN u.UnitId END,
           CASE WHEN u.UnitOrigin = 'AMENDMENT' THEN u.UnitId END
    FROM @u u;
    COMMIT TRANSACTION;
    SELECT CAST(0 AS bit) AS Replayed;
END;
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- One reviewed excusal decision. Storage-level guards (the evaluator checks them first):
--   * the reviewed claims exist, belong to this goal and are effective SUBMITTED revisions (not superseded);
--   * nobody decides a claim they reported (SELF_REVIEW); the role is excusal_decider (CHECK constraint);
--   * PLAN_CHURN claims are decided on their own track and never mixed with other causes;
--   * APPROVED relieves at least one unit, REJECTED/PENDING none; approved units come only from the reviewed claims
--     (FK_DecisionUnit_DecisionClaim + FK_DecisionUnit_ClaimUnit);
--   * approving a cause outside the five nominally excusable ones must be flagged IsException (with a 10+ char reason);
--   * an appeal supersedes exactly one earlier decision of the same goal, and a decision is superseded at most once.
-- @ClaimIdsJson: ["CLM-…", …]   @ApprovedUnitsJson: [{"unit_id":"UNIT-…","claim_id":"CLM-…","origin":"ORIGINAL"}, …]
CREATE OR ALTER PROCEDURE focus.usp_RecordExcusalDecision
    @DecisionId varchar(80), @ScopeKey nvarchar(128), @GoalId varchar(80), @Decision varchar(16), @ReviewTrack varchar(16),
    @AuthoritySubject nvarchar(128), @AuthorityRole varchar(32), @IsException bit, @Reason nvarchar(2000),
    @DecisionAtUtc datetime2(6), @IngestedAtUtc datetime2(6), @SupersedesDecisionId varchar(80) = NULL,
    @ContentSha char(64), @Payload varbinary(max), @ClaimIdsJson nvarchar(max), @ApprovedUnitsJson nvarchar(max) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @Payload), 2)) <> LOWER(@ContentSha)
        THROW 51519, 'PAYLOAD_SHA_MISMATCH: the decision payload does not hash to its declared content sha', 1;
    DECLARE @c TABLE (ClaimId varchar(80) NOT NULL PRIMARY KEY);
    INSERT INTO @c SELECT DISTINCT value FROM OPENJSON(@ClaimIdsJson);
    DECLARE @a TABLE (UnitId varchar(80) NOT NULL PRIMARY KEY, ClaimId varchar(80) NOT NULL, UnitOrigin varchar(10) NOT NULL);
    IF @ApprovedUnitsJson IS NOT NULL
        INSERT INTO @a SELECT unit_id, claim_id, origin
        FROM OPENJSON(@ApprovedUnitsJson) WITH (unit_id varchar(80), claim_id varchar(80), origin varchar(10));
    BEGIN TRANSACTION;
    DECLARE @existingSha char(64) = (SELECT ContentSha FROM focus.ExcusalDecision WITH (UPDLOCK, HOLDLOCK) WHERE DecisionId = @DecisionId);
    IF @existingSha IS NOT NULL
    BEGIN
        IF @existingSha <> LOWER(@ContentSha)
            THROW 51520, 'REVISION_CONTENT_CONFLICT: the decision was first recorded with different content', 1;
        COMMIT TRANSACTION;
        SELECT CAST(1 AS bit) AS Replayed;
        RETURN;
    END;
    IF NOT EXISTS (SELECT 1 FROM @c)
       OR EXISTS (SELECT 1 FROM @c c WHERE NOT EXISTS (SELECT 1 FROM focus.DisruptionClaim d WHERE d.ClaimId = c.ClaimId AND d.GoalId = @GoalId))
        THROW 51521, 'CLAIMS_ACROSS_GOALS: every reviewed claim must exist on this goal', 1;
    IF EXISTS (SELECT 1 FROM @c c JOIN focus.DisruptionClaim d ON d.ClaimId = c.ClaimId WHERE d.ReportedBy = @AuthoritySubject)
        THROW 51522, 'SELF_REVIEW: nobody decides a claim they reported', 1;
    IF EXISTS (SELECT 1 FROM @c c JOIN focus.DisruptionClaim d ON d.ClaimId = c.ClaimId
               WHERE d.Status <> 'SUBMITTED' OR EXISTS (SELECT 1 FROM focus.DisruptionClaim s WHERE s.SupersedesClaimId = d.ClaimId))
        THROW 51523, 'CLAIM_NOT_EFFECTIVE: only the latest SUBMITTED revision of a claim can be decided', 1;
    DECLARE @churn int = (SELECT COUNT(*) FROM @c c JOIN focus.DisruptionClaim d ON d.ClaimId = c.ClaimId WHERE d.Cause = 'PLAN_CHURN');
    IF (@churn > 0 AND (@churn <> (SELECT COUNT(*) FROM @c) OR @ReviewTrack <> 'PLAN_CHURN'))
       OR (@churn = 0 AND @ReviewTrack <> 'STANDARD')
        THROW 51524, 'PLAN_CHURN_SEPARATE_REVIEW: PLAN_CHURN claims are decided on their own track, never mixed', 1;
    IF (@Decision = 'APPROVED' AND NOT EXISTS (SELECT 1 FROM @a)) OR (@Decision <> 'APPROVED' AND EXISTS (SELECT 1 FROM @a))
        THROW 51525, 'APPROVAL_UNITS_INVALID: APPROVED relieves at least one unit; REJECTED and PENDING relieve none', 1;
    IF EXISTS (SELECT 1 FROM @a a WHERE NOT EXISTS (SELECT 1 FROM @c c WHERE c.ClaimId = a.ClaimId)
                                  OR NOT EXISTS (SELECT 1 FROM focus.ClaimUnit cu WHERE cu.ClaimId = a.ClaimId AND cu.UnitId = a.UnitId))
        THROW 51526, 'UNIT_NOT_IN_REVIEWED_CLAIMS: approved units must be named by the reviewed claims', 1;
    IF @Decision = 'APPROVED' AND @IsException = 0
       AND EXISTS (SELECT 1 FROM @a a JOIN focus.DisruptionClaim d ON d.ClaimId = a.ClaimId
                   WHERE d.Cause NOT IN ('LATE_PART','CROSS_TEAM_PREDECESSOR','CAPACITY_SHORTAGE','SKILL_SHORTAGE','REWORK_INJECTION'))
        THROW 51527, 'EXCEPTION_NOT_FLAGGED: approving a cause outside the five nominally excusable ones is a recorded exception', 1;
    IF @SupersedesDecisionId IS NOT NULL
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM focus.ExcusalDecision WHERE DecisionId = @SupersedesDecisionId AND GoalId = @GoalId)
            THROW 51528, 'SUPERSEDED_DECISION_NOT_FOUND: an appeal supersedes an earlier decision of the same goal', 1;
        IF EXISTS (SELECT 1 FROM focus.ExcusalDecision WITH (UPDLOCK, HOLDLOCK) WHERE SupersedesDecisionId = @SupersedesDecisionId)
            THROW 51529, 'DECISION_ALREADY_SUPERSEDED: a decision can be superseded only once', 1;
    END;
    INSERT INTO focus.ExcusalDecision (DecisionId, ScopeKey, GoalId, Decision, ReviewTrack, AuthoritySubject, AuthorityRole,
                                       IsException, Reason, DecisionAtUtc, IngestedAtUtc, SupersedesDecisionId, ContentSha, Payload)
    VALUES (@DecisionId, @ScopeKey, @GoalId, @Decision, @ReviewTrack, @AuthoritySubject, @AuthorityRole, @IsException, @Reason,
            @DecisionAtUtc, @IngestedAtUtc, @SupersedesDecisionId, LOWER(@ContentSha), @Payload);
    INSERT INTO focus.DecisionClaim (DecisionId, ClaimId) SELECT @DecisionId, ClaimId FROM @c;
    INSERT INTO focus.DecisionUnit (DecisionId, UnitId, ClaimId, UnitOrigin, OriginalUnitId, AmendmentUnitId)
    SELECT @DecisionId, a.UnitId, a.ClaimId, a.UnitOrigin,
           CASE WHEN a.UnitOrigin = 'ORIGINAL' THEN a.UnitId END,
           CASE WHEN a.UnitOrigin = 'AMENDMENT' THEN a.UnitId END
    FROM @a a;
    COMMIT TRANSACTION;
    SELECT CAST(0 AS bit) AS Replayed;
END;
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- Close one collection run: its receipt for every one of the eight feeds, its quarantine list, then move the
-- observation head LAST (optimistic version, forward in as-of time only). Replay of the same run id is a no-op.
-- @FeedReceiptsJson item: {"feed","required","status","complete","rows_seen","admitted","duplicates","quarantined",
--                          "covered_through_utc","content_sha","reason"}
-- @QuarantineJson item:   {"feed","source_key","source_revision","code","detail"}
CREATE OR ALTER PROCEDURE focus.usp_RecordObservationRun
    @ObservationRunId varchar(80), @ScopeKey nvarchar(128), @AsOfUtc datetime2(6), @Mode varchar(8),
    @GraphSnapshotId varchar(80) = NULL, @ContentSha char(64), @Payload varbinary(max),
    @FeedReceiptsJson nvarchar(max), @QuarantineJson nvarchar(max) = NULL, @ExpectedHeadVersion bigint, @NowUtc datetime2(6)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @Payload), 2)) <> LOWER(@ContentSha)
        THROW 51515, 'PAYLOAD_SHA_MISMATCH: the observation run payload does not hash to its declared content sha', 1;
    BEGIN TRANSACTION;
    DECLARE @lock int, @resource nvarchar(255) = N'focus.Observation:' + @ScopeKey;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 10000;
    IF @lock < 0 THROW 51500, 'OBSERVATION_LOCK_UNAVAILABLE', 1;
    DECLARE @existingSha char(64) = (SELECT ContentSha FROM focus.ObservationRun WHERE ObservationRunId = @ObservationRunId);
    IF @existingSha IS NOT NULL
    BEGIN
        IF @existingSha <> LOWER(@ContentSha)
            THROW 51501, 'REVISION_CONTENT_CONFLICT: the observation run id already holds different content', 1;
        COMMIT TRANSACTION;
        SELECT CAST(1 AS bit) AS Replayed, (SELECT Version FROM focus.ObservationHead WHERE ScopeKey = @ScopeKey) AS HeadVersion;
        RETURN;
    END;
    DECLARE @current bigint, @currentRun varchar(80);
    SELECT @current = Version, @currentRun = ObservationRunId FROM focus.ObservationHead WITH (UPDLOCK, HOLDLOCK) WHERE ScopeKey = @ScopeKey;
    IF @ExpectedHeadVersion IS NULL OR ISNULL(@current, 0) <> @ExpectedHeadVersion
        THROW 51502, 'HEAD_MOVED: re-read the observation head and retry', 1;
    IF @currentRun IS NOT NULL AND (SELECT AsOfUtc FROM focus.ObservationRun WHERE ObservationRunId = @currentRun) > @AsOfUtc
        THROW 51503, 'the observation head only moves forward in as-of time', 1;
    INSERT INTO focus.ObservationRun (ObservationRunId, ScopeKey, AsOfUtc, Mode, GraphSnapshotId, ContentSha, Payload, CreatedAtUtc)
    VALUES (@ObservationRunId, @ScopeKey, @AsOfUtc, @Mode, @GraphSnapshotId, LOWER(@ContentSha), @Payload, @NowUtc);
    INSERT INTO focus.ObservationFeedReceipt (ObservationRunId, Feed, Required, Status, Complete, RowsSeen, Admitted, Duplicates,
                                              Quarantined, CoveredThroughUtc, ContentSha, Reason)
    SELECT @ObservationRunId, j.feed, j.required, j.status, j.complete, j.rows_seen, j.admitted, j.duplicates, j.quarantined,
           CASE WHEN j.covered_through_utc > @AsOfUtc THEN @AsOfUtc ELSE j.covered_through_utc END,   -- never covers the future
           LOWER(j.content_sha), j.reason
    FROM OPENJSON(@FeedReceiptsJson) WITH (
        feed varchar(32), required bit, status varchar(24), complete bit, rows_seen int, admitted int, duplicates int,
        quarantined int, covered_through_utc datetime2(6), content_sha char(64), reason nvarchar(400)) j;
    IF (SELECT COUNT(DISTINCT Feed) FROM focus.ObservationFeedReceipt WHERE ObservationRunId = @ObservationRunId) <> 8
        THROW 51504, 'RECEIPTS_INCOMPLETE: a collection run records exactly one receipt for each of the eight feeds', 1;
    IF @QuarantineJson IS NOT NULL
        INSERT INTO focus.ObservationQuarantine (ObservationRunId, Feed, SourceKey, SourceRevision, Code, Detail)
        SELECT DISTINCT @ObservationRunId, j.feed, j.source_key, ISNULL(j.source_revision, N''), j.code, LEFT(j.detail, 400)
        FROM OPENJSON(@QuarantineJson) WITH (feed varchar(32), source_key nvarchar(160), source_revision nvarchar(64),
                                             code varchar(48), detail nvarchar(4000)) j;
    IF @current IS NULL
        INSERT INTO focus.ObservationHead (ScopeKey, ObservationRunId, Version, UpdatedAtUtc) VALUES (@ScopeKey, @ObservationRunId, 1, @NowUtc);
    ELSE
        UPDATE focus.ObservationHead SET ObservationRunId = @ObservationRunId, Version = Version + 1, UpdatedAtUtc = @NowUtc
        WHERE ScopeKey = @ScopeKey AND Version = @ExpectedHeadVersion;                                    -- LAST
    COMMIT TRANSACTION;
    SELECT CAST(0 AS bit) AS Replayed, ISNULL(@current, 0) + 1 AS HeadVersion;
END;
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- Coverage of the latest collection per scope (GET /api/v1/context shows each feed's status, usability, watermark).
-- Usable = Complete and ROWS/CERTIFIED_EMPTY; an official evaluation also needs the watermark at or after the shift's
-- credit deadline, which the evaluator checks per team-shift.
CREATE OR ALTER VIEW focus.vObservationCoverage
AS
SELECT h.ScopeKey, h.Version AS HeadVersion, r.ObservationRunId, r.AsOfUtc, r.Mode, f.Feed, f.Required, f.Status, f.Complete,
       CAST(CASE WHEN f.Complete = 1 AND f.Status IN ('ROWS', 'CERTIFIED_EMPTY') THEN 1 ELSE 0 END AS bit) AS Usable,
       f.CoveredThroughUtc, f.RowsSeen, f.Admitted, f.Duplicates, f.Quarantined, f.Reason
FROM focus.ObservationHead h
JOIN focus.ObservationRun r ON r.ObservationRunId = h.ObservationRunId
JOIN focus.ObservationFeedReceipt f ON f.ObservationRunId = r.ObservationRunId;
GO

-- The excusal review queue: effective SUBMITTED claims (latest revision, not withdrawn) that no effective decision
-- (one not superseded by an appeal) has reviewed yet. Readers see the claim and its units; never a computed score.
CREATE OR ALTER VIEW focus.vClaimReviewQueue
AS
SELECT c.ScopeKey, c.ClaimId, c.GoalId, g.Team, g.ShiftId, g.ShiftDate, g.ShiftNumber, c.Cause, c.Attribution, c.OriginTeam,
       c.ExecutingTeam, c.Notes, c.EvidenceRefCount, c.ReportedBy, c.ReportedAtUtc,
       CASE WHEN c.Cause = 'PLAN_CHURN' THEN 'PLAN_CHURN' ELSE 'STANDARD' END AS ReviewTrack,
       CAST(CASE WHEN c.Cause IN ('LATE_PART','CROSS_TEAM_PREDECESSOR','CAPACITY_SHORTAGE','SKILL_SHORTAGE','REWORK_INJECTION')
                 THEN 1 ELSE 0 END AS bit) AS NominallyExcusable,
       (SELECT COUNT(*) FROM focus.ClaimUnit u WHERE u.ClaimId = c.ClaimId) AS Units
FROM focus.DisruptionClaim c
JOIN focus.FrozenGoal g ON g.GoalId = c.GoalId
WHERE c.Status = 'SUBMITTED'
  AND NOT EXISTS (SELECT 1 FROM focus.DisruptionClaim s WHERE s.SupersedesClaimId = c.ClaimId)
  AND NOT EXISTS (SELECT 1 FROM focus.DecisionClaim dc
                  JOIN focus.ExcusalDecision d ON d.DecisionId = dc.DecisionId
                  WHERE dc.ClaimId = c.ClaimId
                    AND d.Decision IN ('APPROVED', 'REJECTED')
                    AND NOT EXISTS (SELECT 1 FROM focus.ExcusalDecision a WHERE a.SupersedesDecisionId = d.DecisionId));
GO
