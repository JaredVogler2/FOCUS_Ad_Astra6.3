-- 06_evaluation.sql — canonical evaluation revisions, the light team-shift rows and their job records (stage 22),
-- plus the read views every surface uses. Hand-written; applied after 05_observations.sql.
-- Target: SQL Server 2022. Error numbers 51800–51849 (51850+ are reserved for generated lifecycle triggers; 51821 is the
-- EvaluationEvidence trigger).
--
-- One formula, one authority: focus/performance/score.py computes every score. NOTHING here computes, rounds,
-- re-weights or pools a score. These procedures only store what the evaluator produced, append-only, idempotently:
--   * an evaluation series (ScopeKey, SeriesKey) appends revision n+1 superseding n only when the evidence, goal set or
--     policy changed; identical inputs are a no-op;
--   * the series head moves by optimistic version under sp_getapplock, in the same transaction as the revision;
--   * for a GOAL evaluation the team-shift row and its job record are written in that same unit of work.
-- Payload transport: varbinary parameters are canonical UTF-8 bytes (or gzip of them, for evidence); JSON parameters
-- carry binary columns base64-encoded ("*_b64"), never CONVERT(varbinary, nvarchar) (that is UTF-16).
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- ---------------------------------------------------------------------------------------------------------------------
-- Upsert the light row of one team-shift to the evaluation revision it carries, and append its job record.
--   * the row must describe an existing GOAL evaluation of the same scope/team/shift/revision/status;
--   * a row never regresses to an older revision (an older or equal revision is skipped, reported in @Outcome);
--   * Superintendent, SuperintendentNote and BusinessUnit are fixed when the row is first written (D-25): a correction
--     changes the numbers, never the attribution;
--   * job outcome rows are keyed by (ScopeKey, EvaluationId, Seq) and append-only; when supplied they must add up to the
--     evaluation's components: planned (done+missed+excused+open) = B, done = Cp, excused = E, unplanned = U.
-- @RowJson (object): {"scope_key","team","shift_id","production_day","shift_number","window_start_utc","window_end_utc",
--   "superintendent","superintendent_note","business_unit","status","evaluation_id","revision","goal_id",
--   "plan_of_record_id","plan_finalized_after_shift_start","policy_sha","b0","b","e","d","cp","u","uc","o",
--   "score","grade","hours_worked","hours_available","loss_by_cause_b64","components_b64","evaluated_at_utc"}
-- @JobOutcomesJson (array): [{"seq","unit_id","soi","job_id","line_number","phase_kind","phase_ordinal","minutes","outcome",
--   "origin","out_of_sequence","causes","priority_tier"}, …]   (unit_id: the earning unit of a planned unit; null for unplanned work)
CREATE OR ALTER PROCEDURE focus.usp_UpsertTeamShiftPerformance
    @RowJson nvarchar(max),
    @JobOutcomesJson nvarchar(max) = NULL,
    @Outcome varchar(16) OUTPUT,
    @JobRowsInserted int OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    DECLARE @ScopeKey nvarchar(128), @Team nvarchar(80), @ShiftId varchar(48), @ProductionDay date, @ShiftNumber tinyint,
            @WindowStartUtc datetime2(6), @WindowEndUtc datetime2(6), @Superintendent nvarchar(50),
            @SuperintendentNote nvarchar(400), @BusinessUnit nvarchar(128), @Status varchar(16), @EvaluationId varchar(80),
            @Revision int, @GoalId varchar(80), @PlanOfRecordId varchar(80), @PlanLate bit, @PolicySha char(64),
            @B0 decimal(19,6), @B decimal(19,6), @E decimal(19,6), @D decimal(19,6), @Cp decimal(19,6), @U decimal(19,6),
            @Uc decimal(19,6), @O decimal(19,6), @Score decimal(4,1), @Grade char(1), @HoursWorked decimal(19,6),
            @HoursAvailable decimal(19,6), @LossB64 varchar(max), @ComponentsB64 varchar(max), @EvaluatedAtUtc datetime2(6);
    SELECT @ScopeKey = scope_key, @Team = team, @ShiftId = shift_id, @ProductionDay = production_day, @ShiftNumber = shift_number,
           @WindowStartUtc = window_start_utc, @WindowEndUtc = window_end_utc, @Superintendent = superintendent,
           @SuperintendentNote = superintendent_note, @BusinessUnit = business_unit, @Status = status,
           @EvaluationId = evaluation_id, @Revision = revision, @GoalId = goal_id, @PlanOfRecordId = plan_of_record_id,
           @PlanLate = plan_finalized_after_shift_start, @PolicySha = policy_sha, @B0 = b0, @B = b, @E = e, @D = d, @Cp = cp,
           @U = u, @Uc = uc, @O = o, @Score = score, @Grade = grade, @HoursWorked = hours_worked,
           @HoursAvailable = hours_available, @LossB64 = loss_by_cause_b64, @ComponentsB64 = components_b64,
           @EvaluatedAtUtc = evaluated_at_utc
    FROM OPENJSON(@RowJson) WITH (
        scope_key nvarchar(128), team nvarchar(80), shift_id varchar(48), production_day date, shift_number tinyint,
        window_start_utc datetime2(6), window_end_utc datetime2(6), superintendent nvarchar(50),
        superintendent_note nvarchar(400), business_unit nvarchar(128), status varchar(16), evaluation_id varchar(80),
        revision int, goal_id varchar(80), plan_of_record_id varchar(80), plan_finalized_after_shift_start bit,
        policy_sha char(64), b0 decimal(19,6), b decimal(19,6), e decimal(19,6), d decimal(19,6), cp decimal(19,6),
        u decimal(19,6), uc decimal(19,6), o decimal(19,6), score decimal(4,1), grade char(1), hours_worked decimal(19,6),
        hours_available decimal(19,6), loss_by_cause_b64 varchar(max), components_b64 varchar(max),
        evaluated_at_utc datetime2(6));
    IF @EvaluationId IS NULL OR @ComponentsB64 IS NULL
        THROW 51813, 'TEAM_SHIFT_ROW_INVALID: evaluation_id and components_b64 are required', 1;
    DECLARE @Components varbinary(max) = CAST(N'' AS xml).value('xs:base64Binary(sql:variable("@ComponentsB64"))', 'varbinary(max)');
    DECLARE @Loss varbinary(max) = CASE WHEN @LossB64 IS NULL THEN NULL
                                        ELSE CAST(N'' AS xml).value('xs:base64Binary(sql:variable("@LossB64"))', 'varbinary(max)') END;
    IF NOT EXISTS (SELECT 1 FROM focus.Evaluation e
                   WHERE e.EvaluationId = @EvaluationId AND e.ScopeKey = @ScopeKey AND e.Kind = 'GOAL' AND e.Team = @Team
                     AND e.ShiftId = @ShiftId AND e.Revision = @Revision AND e.Status = @Status AND e.PolicySha = @PolicySha
                     AND ISNULL(e.GoalId, '') = ISNULL(@GoalId, ''))
        THROW 51810, 'ROW_EVALUATION_MISMATCH: the row must carry an existing GOAL evaluation of the same team, shift, revision, status and policy', 1;

    BEGIN TRANSACTION;
    DECLARE @curRevision int, @curEvaluation varchar(80);
    SELECT @curRevision = Revision, @curEvaluation = EvaluationId
    FROM focus.TeamShiftPerformance WITH (UPDLOCK, HOLDLOCK)
    WHERE ScopeKey = @ScopeKey AND Team = @Team AND ShiftId = @ShiftId;
    IF @curRevision IS NULL
    BEGIN
        INSERT INTO focus.TeamShiftPerformance (ScopeKey, Team, ShiftId, ProductionDay, ShiftNumber, WindowStartUtc, WindowEndUtc,
            Superintendent, SuperintendentNote, BusinessUnit, Status, EvaluationId, Revision, GoalId, PlanOfRecordId,
            PlanFinalizedAfterShiftStart, PolicySha, B0Display, BDisplay, EDisplay, DDisplay, CpDisplay, UDisplay, UcDisplay,
            ODisplay, ScoreDisplay, Grade, HoursWorkedDisplay, HoursAvailableDisplay, LossByCausePayload, ComponentsPayload,
            EvaluatedAtUtc, Version)
        VALUES (@ScopeKey, @Team, @ShiftId, @ProductionDay, @ShiftNumber, @WindowStartUtc, @WindowEndUtc, @Superintendent,
            @SuperintendentNote, @BusinessUnit, @Status, @EvaluationId, @Revision, @GoalId, @PlanOfRecordId, @PlanLate,
            @PolicySha, @B0, @B, @E, @D, @Cp, @U, @Uc, @O, @Score, @Grade, @HoursWorked, @HoursAvailable, @Loss, @Components,
            @EvaluatedAtUtc, 1);
        SET @Outcome = 'INSERTED';
    END
    ELSE IF @curEvaluation = @EvaluationId
        SET @Outcome = 'UNCHANGED';
    ELSE IF @curRevision >= @Revision
        SET @Outcome = 'STALE_SKIPPED';                                  -- never regress to an older revision
    ELSE
    BEGIN
        UPDATE focus.TeamShiftPerformance
        SET ProductionDay = @ProductionDay, ShiftNumber = @ShiftNumber, WindowStartUtc = @WindowStartUtc,
            WindowEndUtc = @WindowEndUtc, Status = @Status, EvaluationId = @EvaluationId, Revision = @Revision,
            GoalId = @GoalId, PlanOfRecordId = @PlanOfRecordId, PlanFinalizedAfterShiftStart = @PlanLate, PolicySha = @PolicySha,
            B0Display = @B0, BDisplay = @B, EDisplay = @E, DDisplay = @D, CpDisplay = @Cp, UDisplay = @U, UcDisplay = @Uc,
            ODisplay = @O, ScoreDisplay = @Score, Grade = @Grade, HoursWorkedDisplay = @HoursWorked,
            HoursAvailableDisplay = @HoursAvailable, LossByCausePayload = @Loss, ComponentsPayload = @Components,
            EvaluatedAtUtc = @EvaluatedAtUtc, Version = Version + 1
            -- Superintendent, SuperintendentNote and BusinessUnit are deliberately not updated (fixed at first write).
        WHERE ScopeKey = @ScopeKey AND Team = @Team AND ShiftId = @ShiftId AND Revision = @curRevision;
        SET @Outcome = 'UPDATED';
    END;

    SET @JobRowsInserted = 0;
    IF @JobOutcomesJson IS NOT NULL
    BEGIN
        DECLARE @j TABLE (Seq int NOT NULL PRIMARY KEY, UnitId varchar(80) NULL, Soi varchar(40) NULL, JobId varchar(80) NULL, LineNumber int NULL,
                          PhaseKind varchar(16) NULL, PhaseOrdinal int NULL, Minutes decimal(19,6) NULL, Outcome varchar(12) NOT NULL,
                          Origin varchar(8) NULL, OutOfSequence bit NOT NULL, Causes varchar(256) NULL, PriorityTier varchar(4) NULL);
        INSERT INTO @j
        SELECT seq, unit_id, soi, job_id, line_number, phase_kind, phase_ordinal, minutes, outcome, origin, out_of_sequence, causes, priority_tier
        FROM OPENJSON(@JobOutcomesJson) WITH (
            seq int, unit_id varchar(80), soi varchar(40), job_id varchar(80), line_number int, phase_kind varchar(16), phase_ordinal int,
            minutes decimal(19,6), outcome varchar(12), origin varchar(8), out_of_sequence bit, causes varchar(256),
            priority_tier varchar(4));
        -- A record adds up to its score's components (tolerance covers 6-decimal display rounding of each row).
        DECLARE @n int = (SELECT COUNT(*) FROM @j), @tol decimal(19,6);
        SET @tol = 0.000001 * (@n + 1);
        DECLARE @planned decimal(19,6) = (SELECT ISNULL(SUM(Minutes), 0) FROM @j WHERE Outcome IN ('done','missed','excused','open')),
                @done decimal(19,6)    = (SELECT ISNULL(SUM(Minutes), 0) FROM @j WHERE Outcome = 'done'),
                @excused decimal(19,6) = (SELECT ISNULL(SUM(Minutes), 0) FROM @j WHERE Outcome = 'excused'),
                @unplanned decimal(19,6) = (SELECT ISNULL(SUM(Minutes), 0) FROM @j WHERE Outcome = 'unplanned');
        IF (@B IS NOT NULL AND ABS(@planned - @B) > @tol) OR (@Cp IS NOT NULL AND ABS(@done - @Cp) > @tol)
           OR (@E IS NOT NULL AND ABS(@excused - @E) > @tol) OR (@U IS NOT NULL AND ABS(@unplanned - @U) > @tol)
            THROW 51812, 'JOB_RECORD_DOES_NOT_ADD_UP: planned/done/excused/unplanned minutes must equal B/Cp/E/U', 1;
        INSERT INTO focus.JobOutcome (ScopeKey, EvaluationId, Seq, Team, ShiftId, ProductionDay, Superintendent, UnitId, Soi, JobId,
                                      LineNumber, PhaseKind, PhaseOrdinal, Minutes, Outcome, Origin, OutOfSequence, Causes, PriorityTier)
        SELECT @ScopeKey, @EvaluationId, j.Seq, @Team, @ShiftId, @ProductionDay,
               ISNULL((SELECT Superintendent FROM focus.TeamShiftPerformance t
                       WHERE t.ScopeKey = @ScopeKey AND t.Team = @Team AND t.ShiftId = @ShiftId), @Superintendent),
               j.UnitId, j.Soi, j.JobId, j.LineNumber, j.PhaseKind, j.PhaseOrdinal, j.Minutes, j.Outcome, j.Origin, j.OutOfSequence,
               j.Causes, j.PriorityTier
        FROM @j j
        WHERE NOT EXISTS (SELECT 1 FROM focus.JobOutcome x WHERE x.ScopeKey = @ScopeKey AND x.EvaluationId = @EvaluationId AND x.Seq = j.Seq);
        SET @JobRowsInserted = @@ROWCOUNT;
    END;
    COMMIT TRANSACTION;
END;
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

-- ---------------------------------------------------------------------------------------------------------------------
-- The one read projection every surface uses for "the current score" (iOS, Classic, Arena, API, MCP, Gridiron).
CREATE OR ALTER VIEW focus.vCurrentEvaluation
AS
SELECT h.ScopeKey, h.SeriesKey, h.Version AS HeadVersion, h.UpdatedAtUtc AS HeadUpdatedAtUtc,
       e.EvaluationId, e.Kind, e.Label, e.Revision, e.GoalId, e.Team, e.ShiftId, e.CutoffUtc, e.KnowledgeTimeUtc,
       e.PolicyId, e.PolicySha, e.PolicyStatus, e.GoalSetSha, e.EvidenceSha, e.Status, e.Score, e.Grade,
       e.B0Display, e.BDisplay, e.EDisplay, e.DDisplay, e.CpDisplay, e.UDisplay, e.UcDisplay, e.ODisplay,
       e.StatusReasons, e.SupersedesEvaluationId,
       CAST(CASE WHEN ev.EvidenceSha IS NULL THEN 1 ELSE 0 END AS bit) AS DetailsExpired   -- DETAILS_EXPIRED after the 90-day purge
FROM focus.EvaluationHead h
JOIN focus.Evaluation e ON e.EvaluationId = h.EvaluationId
LEFT JOIN focus.EvaluationEvidence ev ON ev.EvidenceSha = e.EvidenceSha;
GO

-- Every revision of every series, as known, with the current one flagged (history views; corrections never rewrite).
CREATE OR ALTER VIEW focus.vEvaluationHistory
AS
SELECT e.ScopeKey, e.SeriesKey, e.EvaluationId, e.Revision, e.SupersedesEvaluationId, e.Kind, e.Team, e.ShiftId, e.GoalId,
       e.CutoffUtc, e.KnowledgeTimeUtc, e.PolicySha, e.PolicyStatus, e.Status, e.Score, e.Grade, e.StatusReasons, e.CreatedAtUtc,
       CAST(CASE WHEN h.EvaluationId = e.EvaluationId THEN 1 ELSE 0 END AS bit) AS IsCurrent
FROM focus.Evaluation e
LEFT JOIN focus.EvaluationHead h ON h.ScopeKey = e.ScopeKey AND h.SeriesKey = e.SeriesKey;
GO

-- Supplementary team XP totals (recognition stream incl. reversing corrections). Levels, streaks and progress are
-- computed by focus/analytics/progression.py from these sums; XP never feeds eligibility, crews or any score.
CREATE OR ALTER VIEW focus.vTeamXp
AS
SELECT r.ScopeKey, r.Team, SUM(r.ValueDisplay) AS XpDisplay, COUNT_BIG(*) AS Events,
       SUM(CASE WHEN r.EventType = 'correction_applied' THEN 1 ELSE 0 END) AS Corrections, MAX(r.CreatedAtUtc) AS LastEventUtc
FROM focus.RecognitionEvent r
GROUP BY r.ScopeKey, r.Team;
GO
