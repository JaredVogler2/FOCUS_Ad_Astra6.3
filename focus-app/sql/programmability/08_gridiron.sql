-- 08_gridiron.sql — Gridiron canonical-input views, read views and procedures (stages 24, 25, 28).
-- Hand-written; applied after sql/ddl/*.sql and the earlier programmability files. Target: SQL Server 2022.
-- Normative spec: docs/reference/12_GRIDIRON.md.
--
-- Rules this file enforces or serves:
--   * Gridiron is a CONSUMER ONLY of canonical FOCUS facts. The vCanonical* views below are the only path by which the
--     weekly worker (role focus_gridiron_worker) reads FOCUS data. They are data-minimized: no superintendent names, no
--     evidence references, no display components where exact payloads exist. Ownership chaining (dbo owns both
--     schemas) lets SELECT on a view suffice; the worker needs no grant on any focus table.
--   * Nothing here computes a FOCUS score. Period results (attainment, adherence, OOS share) are derived in Python by
--     focus.performance.score / the D-25 rollup from the exact ComponentsPayload; Gridiron only reads the inputs.
--   * Lifecycle (immutability) triggers for gridiron tables are GENERATED in 01_append_only_triggers.sql (errors 52050+).
--     This file uses THROW numbers 52000–52049 and shared retention errors 51908/51909. No lifecycle triggers.
--   * Heads move only by optimistic version under sp_getapplock; every state change appends a gridiron.Audit row.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- =====================================================================================================================
-- Canonical-input views (read by focus_gridiron_worker only)
-- =====================================================================================================================

-- Current canonical team-shift rows (one per team-shift, the revision FOCUS currently carries). Exact components are in
-- ComponentsPayload; the worker pools them with focus.performance.score.pooled (sum, then divide), never here.
CREATE OR ALTER VIEW gridiron.vCanonicalTeamShift
AS
SELECT tsp.ScopeKey, tsp.Team, tsp.ShiftId, tsp.ProductionDay, tsp.ShiftNumber, tsp.WindowStartUtc, tsp.WindowEndUtc,
       tsp.Status, tsp.EvaluationId, tsp.Revision, tsp.GoalId, tsp.PlanOfRecordId, tsp.PolicySha,
       tsp.ComponentsPayload, tsp.EvaluatedAtUtc, tsp.Version
FROM focus.TeamShiftPerformance AS tsp;
GO

-- The job records of the CURRENT evaluation revision of each team-shift (older revisions' rows are excluded).
CREATE OR ALTER VIEW gridiron.vCanonicalJobOutcome
AS
SELECT jo.ScopeKey, jo.Team, jo.ShiftId, jo.ProductionDay, jo.EvaluationId, jo.Seq, jo.UnitId, jo.JobId, jo.Soi, jo.LineNumber,
       jo.PhaseKind, jo.PhaseOrdinal, jo.Minutes, jo.Outcome, jo.Origin, jo.OutOfSequence
FROM focus.JobOutcome AS jo
JOIN focus.TeamShiftPerformance AS tsp
  ON tsp.ScopeKey = jo.ScopeKey AND tsp.Team = jo.Team AND tsp.ShiftId = jo.ShiftId AND tsp.EvaluationId = jo.EvaluationId;
GO

-- Frozen earning units of each team-shift's goal of record (behind-gate factor for the COMEBACK attribute).
CREATE OR ALTER VIEW gridiron.vCanonicalGoalUnit
AS
SELECT tsp.ScopeKey, tsp.Team, tsp.ShiftId, tsp.ProductionDay, tsp.EvaluationId, gu.GoalId, gu.UnitSeq, gu.UnitId,
       gu.JobId, gu.PhaseKind, gu.SegmentOrdinal, gu.LineNumber, gu.StandardPersonMinutesDisplay, gu.GateBasis,
       gu.BehindFactorDisplay
FROM focus.TeamShiftPerformance AS tsp
JOIN focus.GoalUnit AS gu ON gu.GoalId = tsp.GoalId;
GO

-- Each team-shift's goal of record with its exact canonical payload (frozen unit minutes and behind-gate factors, exact
-- rationals). COMEBACK reads exact minutes from this payload, never from the display columns.
CREATE OR ALTER VIEW gridiron.vCanonicalGoalOfRecord
AS
SELECT tsp.ScopeKey, tsp.Team, tsp.ShiftId, tsp.ProductionDay, tsp.EvaluationId, g.GoalId, g.PlanId, g.WindowEndUtc,
       g.OvertimeEndUtc, g.UnitCount, g.MembershipSha, g.Payload
FROM focus.TeamShiftPerformance AS tsp
JOIN focus.FrozenGoal AS g ON g.GoalId = tsp.GoalId;
GO

-- Explicit, producer-verified defect-origin evidence (FIRST_PASS_QUALITY). No evidence references or payloads.
CREATE OR ALTER VIEW gridiron.vCanonicalDefectOrigin
AS
SELECT d.ScopeKey, d.EvidenceId, d.JobId, d.RootJobId, d.ReworkClass, d.OriginTeam, d.IngestedAtUtc, d.ContentSha
FROM focus.DefectEvidence AS d;
GO

-- Coverage of the defect_evidence observation feed per collection run; IsHead marks the scope's observation head.
-- BALL_SECURITY is UNKNOWN unless the feed is ROWS or CERTIFIED_EMPTY, Complete, and covered through the week cutoff.
CREATE OR ALTER VIEW gridiron.vCanonicalDefectFeedCoverage
AS
SELECT r.ScopeKey, r.ObservationRunId, r.AsOfUtc, r.Mode, fr.Status, fr.Complete, fr.CoveredThroughUtc, fr.RowsSeen,
       fr.Admitted, fr.ContentSha,
       CAST(CASE WHEN h.ObservationRunId IS NULL THEN 0 ELSE 1 END AS bit) AS IsHead
FROM focus.ObservationRun AS r
JOIN focus.ObservationFeedReceipt AS fr ON fr.ObservationRunId = r.ObservationRunId AND fr.Feed = 'defect_evidence'
LEFT JOIN focus.ObservationHead AS h ON h.ScopeKey = r.ScopeKey AND h.ObservationRunId = r.ObservationRunId;
GO

-- Crew membership of each team-shift's plan of record (person-player cards only: FIXTURE leagues, or LIVE_PERSONAL with
-- an approved policy). PersonId is read by the trusted worker to compute the per-scope HMAC identity token; it is never
-- written to any gridiron table. Plan read-model rows are retained ~30 days, so person ratings must be computed (and any
-- revision made) inside that window; later revisions mark person inputs UNKNOWN (INPUT_PURGED).
CREATE OR ALTER VIEW gridiron.vCanonicalCrewMembership
AS
SELECT tsp.ScopeKey, tsp.Team, tsp.ShiftId, tsp.ProductionDay, tsp.EvaluationId, pa.PlanId, pa.AssignmentId, pa.JobId,
       pa.PhaseKind, pa.SegmentOrdinal, pa.ElapsedMinutes, pa.CrewSize, pcm.PersonId, pcm.RoleCode, pcm.IsSynthetic
FROM focus.TeamShiftPerformance AS tsp
JOIN focus.PlanAssignment AS pa ON pa.PlanId = tsp.PlanOfRecordId AND pa.Team = tsp.Team AND pa.ShiftId = tsp.ShiftId
JOIN focus.PlanCrewMember AS pcm ON pcm.PlanId = pa.PlanId AND pcm.AssignmentId = pa.AssignmentId;
GO

-- Effective team membership of persons in the snapshot of each scope's current accepted EXECUTABLE plan. Read only to
-- build the membership receipt of a person roster entry (FIXTURE synthetic people; LIVE_PERSONAL after OD-19). The worker
-- hashes PersonId into the receipt and the identity token; neither the id nor the team history is stored.
CREATE OR ALTER VIEW gridiron.vCanonicalTeamAuthority
AS
SELECT ph.ScopeKey, pp.PlanId, pp.SnapshotId, pp.AcceptedAtUtc, ta.PersonId, ta.EffectiveTeam, ta.EffectiveBasis
FROM focus.PlanHead AS ph
JOIN focus.PublishedPlan AS pp ON pp.PlanId = ph.PlanId
JOIN focus.SnapshotTeamAuthority AS ta ON ta.SnapshotId = pp.SnapshotId
WHERE ph.Purpose = 'EXECUTABLE';
GO

-- How far FOCUS evaluation has run per scope: the latest data cut of a pipeline whose evaluate step completed. A week is
-- due only when this watermark has reached the week's EvidenceCutoffUtc (policy gridiron.week_close).
CREATE OR ALTER VIEW gridiron.vEvaluateWatermark
AS
SELECT r.ScopeKey, MAX(r.CutoffUtc) AS EvaluatedThroughUtc
FROM focus.PipelineRun AS r
JOIN focus.PipelineStep AS s ON s.PipelineId = r.PipelineId
WHERE s.Step = 'evaluate' AND s.Status = 'completed'
GROUP BY r.ScopeKey;
GO

-- =====================================================================================================================
-- Read views (web application, through the scoped API)
-- =====================================================================================================================

-- The current result of every fixture = its highest revision (revisions are written under the week lock).
CREATE OR ALTER VIEW gridiron.vCurrentGameResult
AS
SELECT f.SeasonId, f.WeekId, f.FixtureId, f.Slot, f.Phase, f.HomeFranchiseId, f.AwayFranchiseId, f.HomeSeed, f.AwaySeed,
       g.GameResultId, g.Revision, g.Outcome, g.EngineVersion, g.Seed, g.HomePoints, g.AwayPoints, g.WentToOvertime,
       g.WinnerFranchiseId, g.TiebreakRule, g.PlayCount, g.PlayLogSha, g.BoxScoreSha, g.ReasonCode, g.RatingRunId,
       g.CreatedAtUtc
FROM gridiron.Fixture AS f
CROSS APPLY (SELECT TOP (1) gr.GameResultId, gr.Revision, gr.Outcome, gr.EngineVersion, gr.Seed, gr.HomePoints,
                    gr.AwayPoints, gr.WentToOvertime, gr.WinnerFranchiseId, gr.TiebreakRule, gr.PlayCount, gr.PlayLogSha,
                    gr.BoxScoreSha, gr.ReasonCode, gr.RatingRunId, gr.CreatedAtUtc
             FROM gridiron.GameResult AS gr
             WHERE gr.FixtureId = f.FixtureId
             ORDER BY gr.Revision DESC) AS g;
GO

-- Franchise ratings of each week's head rating run (never "latest by clock").
CREATE OR ALTER VIEW gridiron.vCurrentFranchiseRating
AS
SELECT w.SeasonId, w.WeekId, w.WeekNumber, w.IsoWeek, w.Phase, w.State AS WeekState, w.Version AS WeekVersion,
       rr.Revision AS RatingRevision, fr.RatingRunId, fr.FranchiseId, fr.Status, fr.OverallRating, fr.OffenseRating,
       fr.DefenseRating, fr.CanonicalStatus, fr.ReasonCodes
FROM gridiron.Week AS w
JOIN gridiron.RatingRun AS rr ON rr.RatingRunId = w.CurrentRatingRunId
JOIN gridiron.FranchiseRating AS fr ON fr.RatingRunId = w.CurrentRatingRunId;
GO

-- League/season/week context in one row per week (navigation and the context endpoint).
CREATE OR ALTER VIEW gridiron.vLeagueWeek
AS
SELECT l.ScopeKey, l.LeagueId, l.LeagueCode, l.Mode AS LeagueMode, l.SiteTimezone, s.SeasonId, s.SeasonCode, s.RegularWeeks,
       s.PlayoffFranchises, s.FranchiseCount, s.GridironPolicyId, p.Status AS PolicyStatus, p.PlayerCardsEnabled,
       p.PublicIndividualLeaderboards, w.WeekId, w.WeekNumber, w.Phase, w.IsoWeek, w.WeekStartUtc, w.WeekEndUtc,
       w.EvidenceCutoffUtc, w.State AS WeekState, w.CurrentRatingRunId, w.Version AS WeekVersion
FROM gridiron.League AS l
JOIN gridiron.Season AS s ON s.LeagueId = l.LeagueId
JOIN gridiron.Policy AS p ON p.GridironPolicyId = s.GridironPolicyId
JOIN gridiron.Week AS w ON w.SeasonId = s.SeasonId;
GO

-- =====================================================================================================================
-- Procedures (EXECUTE granted to focus_gridiron_worker; the purge and erase procedures to focus_retention only)
-- Error numbers: 52001–52049.
-- =====================================================================================================================

-- Create or update a franchise (versioned head). Code, FOCUS team and league never change once created.
CREATE OR ALTER PROCEDURE gridiron.usp_UpsertFranchise
    @FranchiseId varchar(80), @LeagueId varchar(80), @FranchiseCode varchar(40), @FocusTeam nvarchar(80),
    @DisplayName nvarchar(100), @ShortName nvarchar(8), @ColorHex char(7), @InkHex char(7), @Motto nvarchar(140),
    @IsActive bit, @ExpectedVersion bigint, @ActorSubjectHash char(64), @RequestId varchar(80), @NowUtc datetime2(6),
    @NewVersion bigint OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @lock int, @resource nvarchar(255) = N'GRIDIRON_FRANCHISE:' + @LeagueId;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 10000;
    IF @lock < 0 THROW 52001, 'GRIDIRON_LOCK_UNAVAILABLE: franchise lock not acquired', 1;
    DECLARE @current bigint, @curCode varchar(40), @curTeam nvarchar(80), @curLeague varchar(80), @scope nvarchar(128);
    SELECT @current = Version, @curCode = FranchiseCode, @curTeam = FocusTeam, @curLeague = LeagueId
    FROM gridiron.Franchise WITH (UPDLOCK, HOLDLOCK) WHERE FranchiseId = @FranchiseId;
    SELECT @scope = ScopeKey FROM gridiron.League WHERE LeagueId = @LeagueId;
    IF @scope IS NULL THROW 52002, 'GRIDIRON_LEAGUE_UNKNOWN', 1;
    IF @ExpectedVersion IS NULL OR ISNULL(@current, 0) <> @ExpectedVersion THROW 52003, 'GRIDIRON_VERSION_CONFLICT: franchise version moved; re-read and retry', 1;
    IF @current IS NULL
    BEGIN
        INSERT INTO gridiron.Franchise(FranchiseId, LeagueId, FranchiseCode, FocusTeam, DisplayName, ShortName, ColorHex, InkHex,
                                       Motto, IsActive, Version, UpdatedAtUtc)
        VALUES (@FranchiseId, @LeagueId, @FranchiseCode, @FocusTeam, @DisplayName, @ShortName, @ColorHex, @InkHex, @Motto,
                @IsActive, 1, @NowUtc);
        SET @NewVersion = 1;
    END
    ELSE
    BEGIN
        IF @curCode <> @FranchiseCode OR @curTeam <> @FocusTeam OR @curLeague <> @LeagueId
            THROW 52004, 'GRIDIRON_FRANCHISE_IDENTITY_IMMUTABLE: code, FOCUS team and league never change', 1;
        UPDATE gridiron.Franchise
           SET DisplayName = @DisplayName, ShortName = @ShortName, ColorHex = @ColorHex, InkHex = @InkHex, Motto = @Motto,
               IsActive = @IsActive, Version = Version + 1, UpdatedAtUtc = @NowUtc
         WHERE FranchiseId = @FranchiseId AND Version = @ExpectedVersion;
        SET @NewVersion = @ExpectedVersion + 1;
    END;
    INSERT INTO gridiron.Audit(AuditId, ScopeKey, EventKind, ActorSubjectHash, EntityKind, EntityId, ReasonCode, RequestId,
                               IdempotencyKey, BeforeSha, AfterSha, CreatedAtUtc)
    VALUES ('GAU-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(N'FRANCHISE_UPSERTED|', @FranchiseId, N'|', @NewVersion)), 2)),
            @scope, 'FRANCHISE_UPSERTED', @ActorSubjectHash, 'Franchise', @FranchiseId, 'UPSERT', @RequestId, NULL, NULL, NULL, @NowUtc);
    COMMIT TRANSACTION;
END;
GO

-- Add a roster entry: same franchise, consent and membership rules, at most one active entry per player per week.
-- Replaying the same RosterEntryId with identical content is a no-op (@Replayed = 1).
CREATE OR ALTER PROCEDURE gridiron.usp_AddRosterEntry
    @RosterEntryId varchar(80), @SeasonId varchar(80), @FranchiseId varchar(80), @PlayerId varchar(80),
    @PositionCode varchar(4), @EffectiveFromWeek tinyint, @MembershipReceiptSha char(64), @ActorSubjectHash char(64),
    @RequestId varchar(80), @NowUtc datetime2(6), @Replayed bit OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    SET @Replayed = 0;
    BEGIN TRANSACTION;
    DECLARE @lock int, @resource nvarchar(255) = N'GRIDIRON_ROSTER:' + @SeasonId;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 10000;
    IF @lock < 0 THROW 52005, 'GRIDIRON_LOCK_UNAVAILABLE: roster lock not acquired', 1;
    IF EXISTS (SELECT 1 FROM gridiron.RosterEntry WHERE RosterEntryId = @RosterEntryId)
    BEGIN
        IF EXISTS (SELECT 1 FROM gridiron.RosterEntry
                   WHERE RosterEntryId = @RosterEntryId AND SeasonId = @SeasonId AND FranchiseId = @FranchiseId
                     AND PlayerId = @PlayerId AND PositionCode = @PositionCode AND EffectiveFromWeek = @EffectiveFromWeek
                     AND ISNULL(MembershipReceiptSha, '') = ISNULL(@MembershipReceiptSha, ''))
        BEGIN
            SET @Replayed = 1;
            COMMIT TRANSACTION;
            RETURN;
        END;
        THROW 52010, 'GRIDIRON_IDEMPOTENCY_CONFLICT: roster entry id already holds different content', 1;
    END;
    DECLARE @kind varchar(16), @playerLeague varchar(80), @seasonLeague varchar(80), @scope nvarchar(128);
    SELECT @kind = PlayerKind, @playerLeague = LeagueId FROM gridiron.Player WHERE PlayerId = @PlayerId;
    SELECT @seasonLeague = s.LeagueId, @scope = l.ScopeKey
    FROM gridiron.Season AS s JOIN gridiron.League AS l ON l.LeagueId = s.LeagueId WHERE s.SeasonId = @SeasonId;
    IF @kind IS NULL OR @seasonLeague IS NULL OR @playerLeague <> @seasonLeague
        THROW 52011, 'GRIDIRON_ROSTER_SCOPE: player and season must belong to the same league', 1;
    IF @kind = 'AVATAR' AND @MembershipReceiptSha IS NOT NULL
        THROW 52012, 'GRIDIRON_ROSTER_AVATAR_RECEIPT: avatars carry no membership receipt (no person behind them)', 1;
    IF @kind <> 'AVATAR' AND @MembershipReceiptSha IS NULL
        THROW 52013, 'TEAM_MEMBERSHIP_UNVERIFIED: a person needs the FOCUS effective team-membership receipt', 1;
    IF @kind <> 'AVATAR' AND ISNULL((SELECT TOP (1) e.Decision FROM gridiron.Enrollment AS e
                                             WHERE e.SeasonId = @SeasonId AND e.PlayerId = @PlayerId AND e.EffectiveAtUtc <= @NowUtc
                                             ORDER BY e.EffectiveAtUtc DESC, e.DecisionAtUtc DESC, e.EnrollmentId DESC), 'NONE') <> 'OPT_IN'
        THROW 52014, 'GRIDIRON_NOT_OPTED_IN: nobody is rostered without an effective OPT_IN', 1;
    IF EXISTS (SELECT 1 FROM gridiron.RosterEntry WITH (UPDLOCK, HOLDLOCK)
               WHERE SeasonId = @SeasonId AND PlayerId = @PlayerId
                 AND (EffectiveThroughWeek IS NULL OR EffectiveThroughWeek >= @EffectiveFromWeek))
        THROW 52015, 'GRIDIRON_ROSTER_OVERLAP: a player has at most one active franchise per week; end the earlier entry first', 1;
    INSERT INTO gridiron.RosterEntry(RosterEntryId, SeasonId, FranchiseId, PlayerId, PositionCode, EffectiveFromWeek,
                                     EffectiveThroughWeek, EndReason, MembershipReceiptSha, CreatedAtUtc)
    VALUES (@RosterEntryId, @SeasonId, @FranchiseId, @PlayerId, @PositionCode, @EffectiveFromWeek, NULL, NULL,
            @MembershipReceiptSha, @NowUtc);
    INSERT INTO gridiron.Audit(AuditId, ScopeKey, EventKind, ActorSubjectHash, EntityKind, EntityId, ReasonCode, RequestId,
                               IdempotencyKey, BeforeSha, AfterSha, CreatedAtUtc)
    VALUES ('GAU-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(N'ROSTER_ADDED|', @RosterEntryId)), 2)),
            @scope, 'ROSTER_ADDED', @ActorSubjectHash, 'RosterEntry', @RosterEntryId, 'ADD', @RequestId, NULL, NULL, NULL, @NowUtc);
    COMMIT TRANSACTION;
END;
GO

-- End a roster entry once (transfer, release, opt-out, retirement). The generated trigger allows exactly this change.
CREATE OR ALTER PROCEDURE gridiron.usp_EndRosterEntry
    @RosterEntryId varchar(80), @ThroughWeek tinyint, @EndReason varchar(16), @ActorSubjectHash char(64),
    @RequestId varchar(80), @NowUtc datetime2(6)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @season varchar(80), @from tinyint, @through tinyint, @scope nvarchar(128);
    SELECT @season = r.SeasonId, @from = r.EffectiveFromWeek, @through = r.EffectiveThroughWeek, @scope = l.ScopeKey
    FROM gridiron.RosterEntry AS r WITH (UPDLOCK, HOLDLOCK)
    JOIN gridiron.Season AS s ON s.SeasonId = r.SeasonId
    JOIN gridiron.League AS l ON l.LeagueId = s.LeagueId
    WHERE r.RosterEntryId = @RosterEntryId;
    IF @season IS NULL THROW 52016, 'GRIDIRON_ROSTER_UNKNOWN', 1;
    IF @through IS NOT NULL THROW 52017, 'GRIDIRON_ROSTER_ALREADY_ENDED: an entry ends once', 1;
    IF @ThroughWeek < @from OR @EndReason NOT IN ('TRANSFERRED','RELEASED','OPTED_OUT','RETIRED')
        THROW 52018, 'GRIDIRON_ROSTER_END_INVALID: through week precedes the start or the reason is unknown', 1;
    UPDATE gridiron.RosterEntry SET EffectiveThroughWeek = @ThroughWeek, EndReason = @EndReason WHERE RosterEntryId = @RosterEntryId;
    INSERT INTO gridiron.Audit(AuditId, ScopeKey, EventKind, ActorSubjectHash, EntityKind, EntityId, ReasonCode, RequestId,
                               IdempotencyKey, BeforeSha, AfterSha, CreatedAtUtc)
    VALUES ('GAU-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(N'ROSTER_ENDED|', @RosterEntryId)), 2)),
            @scope, 'ROSTER_ENDED', @ActorSubjectHash, 'RosterEntry', @RosterEntryId, @EndReason, @RequestId, NULL, NULL, NULL, @NowUtc);
    COMMIT TRANSACTION;
END;
GO

-- Validate one game result against the database facts before its week advances (read-only; throws on the first
-- violation). The Python engine checks the same invariants before persisting; this is the independent second check.
CREATE OR ALTER PROCEDURE gridiron.usp_CheckGameResult
    @GameResultId varchar(80)
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @fixture varchar(80), @outcome varchar(16), @run varchar(80), @home varchar(80), @away varchar(80),
            @homePts smallint, @awayPts smallint, @plays smallint, @winner varchar(80), @phase varchar(12),
            @fixtureWeek varchar(80), @weekNumber tinyint, @season varchar(80), @runWeek varchar(80);
    SELECT @fixture = g.FixtureId, @outcome = g.Outcome, @run = g.RatingRunId, @homePts = g.HomePoints, @awayPts = g.AwayPoints,
           @plays = g.PlayCount, @winner = g.WinnerFranchiseId, @home = f.HomeFranchiseId, @away = f.AwayFranchiseId,
           @phase = f.Phase, @fixtureWeek = f.WeekId, @season = f.SeasonId
    FROM gridiron.GameResult AS g JOIN gridiron.Fixture AS f ON f.FixtureId = g.FixtureId
    WHERE g.GameResultId = @GameResultId;
    IF @fixture IS NULL THROW 52031, 'GRIDIRON_RESULT_UNKNOWN', 1;
    SELECT @runWeek = WeekId FROM gridiron.RatingRun WHERE RatingRunId = @run;
    SELECT @weekNumber = WeekNumber FROM gridiron.Week WHERE WeekId = @fixtureWeek;
    IF @runWeek IS NULL OR @runWeek <> @fixtureWeek
        THROW 52032, 'GRIDIRON_RESULT_RUN_WEEK_MISMATCH: a result must use a rating run of its own week', 1;
    IF @outcome <> 'SIMULATED' RETURN 0;
    IF EXISTS (SELECT 1 FROM (VALUES (@home), (@away)) AS t(FranchiseId)
               WHERE (SELECT COUNT(*) FROM gridiron.LineupSlot AS s WHERE s.GameResultId = @GameResultId AND s.FranchiseId = t.FranchiseId AND s.Side = 'OFFENSE') <> 11
                  OR (SELECT COUNT(*) FROM gridiron.LineupSlot AS s WHERE s.GameResultId = @GameResultId AND s.FranchiseId = t.FranchiseId AND s.Side = 'DEFENSE') <> 11
                  OR (SELECT COUNT(*) FROM gridiron.LineupSlot AS s WHERE s.GameResultId = @GameResultId AND s.FranchiseId = t.FranchiseId AND s.Side = 'SPECIAL') <> 2)
        THROW 52033, 'GRIDIRON_LINEUP_INCOMPLETE: each franchise fields 11 offense, 11 defense and K + P', 1;
    IF EXISTS (SELECT 1 FROM gridiron.LineupSlot AS s
               WHERE s.GameResultId = @GameResultId AND s.FranchiseId NOT IN (@home, @away))
        THROW 52034, 'GRIDIRON_LINEUP_FOREIGN_FRANCHISE: only the two franchises of the fixture may field players', 1;
    IF EXISTS (SELECT 1 FROM gridiron.LineupSlot AS s
               WHERE s.GameResultId = @GameResultId
                 AND NOT EXISTS (SELECT 1 FROM gridiron.RosterEntry AS r
                                 WHERE r.SeasonId = @season AND r.FranchiseId = s.FranchiseId AND r.PlayerId = s.PlayerId
                                   AND r.EffectiveFromWeek <= @weekNumber
                                   AND (r.EffectiveThroughWeek IS NULL OR r.EffectiveThroughWeek >= @weekNumber)))
        THROW 52035, 'GRIDIRON_LINEUP_NOT_ROSTERED: every starter is on that franchise''s roster for the week (no borrowing)', 1;
    IF EXISTS (SELECT s.FranchiseId FROM gridiron.LineupSlot AS s WHERE s.GameResultId = @GameResultId
               GROUP BY s.FranchiseId HAVING COUNT(DISTINCT s.SquadKind) > 1)
        THROW 52036, 'GRIDIRON_SQUAD_MIXED: a squad is all avatars or all persons, never mixed', 1;
    IF (SELECT COUNT(*) FROM gridiron.Play WHERE GameResultId = @GameResultId) <> @plays
       OR (SELECT MAX(PlayNumber) FROM gridiron.Play WHERE GameResultId = @GameResultId) <> @plays
       OR (SELECT MIN(PlayNumber) FROM gridiron.Play WHERE GameResultId = @GameResultId) <> 1
        THROW 52037, 'GRIDIRON_PLAY_LOG_GAP: plays are numbered 1..PlayCount with no gap', 1;
    IF ISNULL((SELECT SUM(CAST(PointsScored AS int)) FROM gridiron.Play WHERE GameResultId = @GameResultId AND ScoringFranchiseId = @home), 0) <> @homePts
       OR ISNULL((SELECT SUM(CAST(PointsScored AS int)) FROM gridiron.Play WHERE GameResultId = @GameResultId AND ScoringFranchiseId = @away), 0) <> @awayPts
        THROW 52038, 'GRIDIRON_SCORE_MISMATCH: points must equal the sum of scoring plays', 1;
    IF NOT EXISTS (SELECT 1 FROM gridiron.Play WHERE GameResultId = @GameResultId AND PlayNumber = @plays
                   AND HomePointsAfter = @homePts AND AwayPointsAfter = @awayPts)
        THROW 52039, 'GRIDIRON_FINAL_PLAY_MISMATCH: the last play carries the final points', 1;
    IF (@phase <> 'REGULAR' AND (@winner IS NULL OR @winner NOT IN (@home, @away)))
       OR (@phase = 'REGULAR' AND ((@homePts > @awayPts AND ISNULL(@winner, '') <> @home)
                                OR (@awayPts > @homePts AND ISNULL(@winner, '') <> @away)
                                OR (@homePts = @awayPts AND @winner IS NOT NULL)))
        THROW 52040, 'GRIDIRON_WINNER_INCONSISTENT: playoff games have a winner; regular-season winners follow the points', 1;
    IF NOT EXISTS (SELECT 1 FROM gridiron.BoxStat WHERE GameResultId = @GameResultId)
        THROW 52041, 'GRIDIRON_BOX_SCORE_MISSING: the box score is persisted with the play log', 1;
    RETURN 0;
END;
GO

-- Move a week through UPCOMING → OPEN → RATING_FROZEN → SIMULATED → CLOSED with the expected version.
CREATE OR ALTER PROCEDURE gridiron.usp_AdvanceWeek
    @WeekId varchar(80), @ExpectedVersion bigint, @ToState varchar(16), @RatingRunId varchar(80) = NULL,
    @ActorSubjectHash char(64), @RequestId varchar(80), @NowUtc datetime2(6), @NewVersion bigint OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @lock int, @resource nvarchar(255) = N'GRIDIRON_WEEK:' + @WeekId;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 10000;
    IF @lock < 0 THROW 52006, 'GRIDIRON_LOCK_UNAVAILABLE: week lock not acquired', 1;
    DECLARE @state varchar(16), @version bigint, @season varchar(80), @weekNumber tinyint, @start datetime2(6),
            @cutoff datetime2(6), @head varchar(80), @scope nvarchar(128);
    SELECT @state = w.State, @version = w.Version, @season = w.SeasonId, @weekNumber = w.WeekNumber, @start = w.WeekStartUtc,
           @cutoff = w.EvidenceCutoffUtc, @head = w.CurrentRatingRunId, @scope = l.ScopeKey
    FROM gridiron.Week AS w WITH (UPDLOCK, HOLDLOCK)
    JOIN gridiron.Season AS s ON s.SeasonId = w.SeasonId
    JOIN gridiron.League AS l ON l.LeagueId = s.LeagueId
    WHERE w.WeekId = @WeekId;
    IF @state IS NULL THROW 52019, 'GRIDIRON_WEEK_UNKNOWN', 1;
    IF @ExpectedVersion IS NULL OR @version <> @ExpectedVersion THROW 52020, 'GRIDIRON_VERSION_CONFLICT: week version moved; re-read and retry', 1;
    IF NOT ((@state = 'UPCOMING' AND @ToState = 'OPEN') OR (@state = 'OPEN' AND @ToState = 'RATING_FROZEN')
         OR (@state = 'RATING_FROZEN' AND @ToState = 'SIMULATED') OR (@state = 'SIMULATED' AND @ToState = 'CLOSED'))
        THROW 52021, 'GRIDIRON_ILLEGAL_TRANSITION: weeks move UPCOMING→OPEN→RATING_FROZEN→SIMULATED→CLOSED', 1;
    IF @ToState = 'OPEN' AND @NowUtc < @start
        THROW 52022, 'GRIDIRON_WEEK_NOT_STARTED', 1;
    IF @ToState = 'RATING_FROZEN'
    BEGIN
        IF @NowUtc < @cutoff THROW 52023, 'GRIDIRON_EVIDENCE_CUTOFF_NOT_REACHED: late completions are still arriving (D-26)', 1;
        IF NOT EXISTS (SELECT 1 FROM gridiron.RatingRun WHERE RatingRunId = @RatingRunId AND WeekId = @WeekId AND Outcome = 'FROZEN')
            THROW 52024, 'GRIDIRON_RATING_RUN_INVALID: freeze needs a FROZEN rating run of this week', 1;
        SET @head = @RatingRunId;
    END;
    IF @ToState = 'SIMULATED' AND EXISTS (
        SELECT 1 FROM gridiron.Fixture AS f
        WHERE f.WeekId = @WeekId
          AND ISNULL((SELECT TOP (1) g.RatingRunId FROM gridiron.GameResult AS g WHERE g.FixtureId = f.FixtureId ORDER BY g.Revision DESC), '') <> @head)
        THROW 52025, 'GRIDIRON_RESULTS_INCOMPLETE: every fixture needs a current result on the head rating run', 1;
    IF @ToState = 'CLOSED' AND EXISTS (
        SELECT 1 FROM gridiron.SeasonFranchise AS sf
        WHERE sf.SeasonId = @season
          AND NOT EXISTS (SELECT 1 FROM gridiron.StandingRow AS st
                          WHERE st.SeasonId = @season AND st.ThroughWeekNumber = @weekNumber AND st.FranchiseId = sf.FranchiseId))
        THROW 52026, 'GRIDIRON_STANDINGS_MISSING: standings through the week are rebuilt before it closes', 1;
    UPDATE gridiron.Week
       SET State = @ToState, CurrentRatingRunId = @head, Version = Version + 1, UpdatedAtUtc = @NowUtc
     WHERE WeekId = @WeekId AND Version = @ExpectedVersion;
    SET @NewVersion = @ExpectedVersion + 1;
    INSERT INTO gridiron.Audit(AuditId, ScopeKey, EventKind, ActorSubjectHash, EntityKind, EntityId, ReasonCode, RequestId,
                               IdempotencyKey, BeforeSha, AfterSha, CreatedAtUtc)
    VALUES ('GAU-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(N'WEEK_ADVANCED|', @WeekId, N'|', @NewVersion)), 2)),
            @scope, 'WEEK_ADVANCED', @ActorSubjectHash, 'Week', @WeekId, @state + '->' + @ToState, @RequestId, NULL, NULL, NULL, @NowUtc);
    COMMIT TRANSACTION;
END;
GO

-- A late FOCUS correction: move the week's head to a superseding FROZEN rating run (revision + 1) and send the week back
-- to RATING_FROZEN so its fixtures are re-simulated as new result revisions. Earlier results stay as history.
CREATE OR ALTER PROCEDURE gridiron.usp_ReviseWeekRatings
    @WeekId varchar(80), @ExpectedVersion bigint, @NewRatingRunId varchar(80), @ReasonCode varchar(64),
    @ActorSubjectHash char(64), @RequestId varchar(80), @NowUtc datetime2(6), @NewVersion bigint OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @lock int, @resource nvarchar(255) = N'GRIDIRON_WEEK:' + @WeekId;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 10000;
    IF @lock < 0 THROW 52007, 'GRIDIRON_LOCK_UNAVAILABLE: week lock not acquired', 1;
    DECLARE @state varchar(16), @version bigint, @head varchar(80), @headRevision int, @scope nvarchar(128);
    SELECT @state = w.State, @version = w.Version, @head = w.CurrentRatingRunId, @scope = l.ScopeKey
    FROM gridiron.Week AS w WITH (UPDLOCK, HOLDLOCK)
    JOIN gridiron.Season AS s ON s.SeasonId = w.SeasonId
    JOIN gridiron.League AS l ON l.LeagueId = s.LeagueId
    WHERE w.WeekId = @WeekId;
    IF @state IS NULL THROW 52046, 'GRIDIRON_WEEK_UNKNOWN', 1;
    IF @ExpectedVersion IS NULL OR @version <> @ExpectedVersion THROW 52047, 'GRIDIRON_VERSION_CONFLICT: week version moved; re-read and retry', 1;
    IF @state NOT IN ('RATING_FROZEN','SIMULATED','CLOSED')
        THROW 52027, 'GRIDIRON_REVISION_TOO_EARLY: only a frozen week can be revised', 1;
    SELECT @headRevision = Revision FROM gridiron.RatingRun WHERE RatingRunId = @head;
    IF NOT EXISTS (SELECT 1 FROM gridiron.RatingRun
                   WHERE RatingRunId = @NewRatingRunId AND WeekId = @WeekId AND Outcome = 'FROZEN'
                     AND SupersedesRatingRunId = @head AND Revision = @headRevision + 1)
        THROW 52028, 'GRIDIRON_REVISION_INVALID: the new run must be FROZEN, of this week, and supersede the head as revision + 1', 1;
    IF @ReasonCode IS NULL OR LEN(@ReasonCode) = 0
        THROW 52029, 'GRIDIRON_REVISION_REASON_REQUIRED', 1;
    UPDATE gridiron.Week
       SET State = 'RATING_FROZEN', CurrentRatingRunId = @NewRatingRunId, Version = Version + 1, UpdatedAtUtc = @NowUtc
     WHERE WeekId = @WeekId AND Version = @ExpectedVersion;
    SET @NewVersion = @ExpectedVersion + 1;
    INSERT INTO gridiron.Audit(AuditId, ScopeKey, EventKind, ActorSubjectHash, EntityKind, EntityId, ReasonCode, RequestId,
                               IdempotencyKey, BeforeSha, AfterSha, CreatedAtUtc)
    VALUES ('GAU-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(N'RATINGS_REVISED|', @WeekId, N'|', @NewVersion)), 2)),
            @scope, 'RATINGS_REVISED', @ActorSubjectHash, 'Week', @WeekId, @ReasonCode, @RequestId, NULL, NULL, NULL, @NowUtc);
    COMMIT TRANSACTION;
END;
GO

-- R12b-01. Only focus_retention may run these procedures. Both preview and apply produce one receipt and
-- one audit event, in the same transaction as the affected rows. The first call fixes the cutoff. A retry with
-- the same key returns its original receipt even when the worker clock advanced. The planning policy supplies the
-- FK to focus.Policy. The separate Gridiron revision supplying KeepDays is recorded in the receipt. A site's
-- planning bundle may cover multiple business scopes, so apply the exact league scope and mode before counting.
-- Player retention excludes franchise receipts, franchise ratings and game results.
CREATE OR ALTER PROCEDURE gridiron.usp_PurgePlayerEvidence
    @RetentionRunId varchar(80), @PolicyId varchar(80), @KeepDays int, @Apply bit, @Operator nvarchar(128),
    @NowUtc datetime2(6), @ActorSubjectHash char(64), @Purged int OUTPUT,
    @ScopeKey nvarchar(128)=NULL, @Mode varchar(8)='FIXTURE', @GridironPolicyId varchar(80)=NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    SET @Purged=0;
    IF @KeepDays IS NULL OR @KeepDays<30
        THROW 52042, 'GRIDIRON_RETENTION_TOO_SHORT: keep at least 30 days', 1;
    IF @ScopeKey IS NULL SELECT @ScopeKey=ScopeKey FROM focus.Policy WHERE PolicyId=@PolicyId;
    IF NULLIF(@ScopeKey,N'') IS NULL OR @Mode IS NULL OR CONVERT(varbinary(8),@Mode)<>CONVERT(varbinary(8),'FIXTURE')
       OR @NowUtc IS NULL OR @Apply IS NULL OR NULLIF(@Operator,N'') IS NULL OR NULLIF(@RetentionRunId,'') IS NULL
       OR @ActorSubjectHash IS NULL OR LEN(@ActorSubjectHash)<>64 OR @ActorSubjectHash COLLATE Latin1_General_100_BIN2 LIKE '%[^a-fA-F0-9]%'
        THROW 51908, 'RETENTION_SCOPE_REQUIRED', 1;
    DECLARE @lock int, @eligible bigint, @detail varchar(max), @started datetime2(6)=SYSUTCDATETIME(),
            @cutoff datetime2(6)=DATEADD(day,-@KeepDays,@NowUtc),
            @event varchar(40)=CASE @Apply WHEN 1 THEN 'EVIDENCE_PURGED' ELSE 'EVIDENCE_PREVIEW' END;
    DECLARE @request char(64)=CONVERT(char(64),HASHBYTES('SHA2_256',
        (SELECT @event AS event_kind, @PolicyId AS policy_id, @GridironPolicyId AS gridiron_policy_id,
                @KeepDays AS keep_days, @Mode AS mode, @ScopeKey AS [scope], @Operator AS actor, @ActorSubjectHash AS actor_hash
         FOR JSON PATH, WITHOUT_ARRAY_WRAPPER, INCLUDE_NULL_VALUES)),2);
    BEGIN TRY
        BEGIN TRANSACTION;
        EXEC @lock=sp_getapplock @Resource=N'GRIDIRON_RETENTION', @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=30000;
        IF @lock<0 THROW 52008, 'GRIDIRON_LOCK_UNAVAILABLE: retention lock not acquired', 1;
        IF EXISTS (SELECT 1 FROM focus.RetentionRun WITH (UPDLOCK,HOLDLOCK) WHERE RetentionRunId=@RetentionRunId)
        BEGIN
            SELECT @Purged=RowsDeleted FROM focus.RetentionRun
            WHERE RetentionRunId=@RetentionRunId AND Kind='GRIDIRON_PLAYER_EVIDENCE'
              AND CONVERT(varbinary(80),RetentionRunId)=CONVERT(varbinary(80),@RetentionRunId)
              AND JSON_VALUE(CONVERT(varchar(max),ReceiptPayload),'$.request')=@request;
            IF @@ROWCOUNT=0 THROW 51909, 'RETENTION_ID_REUSED', 1;
        END
        ELSE
        BEGIN
            DECLARE @runs TABLE (RatingRunId varchar(80) PRIMARY KEY);
            INSERT INTO @runs (RatingRunId)
            SELECT r.RatingRunId
            FROM gridiron.League AS l
            JOIN gridiron.Season AS s ON s.LeagueId=l.LeagueId
            JOIN gridiron.Week AS w ON w.SeasonId=s.SeasonId
            JOIN gridiron.RatingRun AS r ON r.WeekId=w.WeekId
            WHERE CONVERT(varbinary(256),l.ScopeKey)=CONVERT(varbinary(256),@ScopeKey)
              AND l.Mode=@Mode AND r.CreatedAtUtc<@cutoff;

            DECLARE @fits bigint, @attrs bigint, @receipts bigint, @ratings bigint;
            SELECT @fits=COUNT_BIG(*) FROM gridiron.PlayerPositionFit AS x WITH (UPDLOCK,HOLDLOCK)
                JOIN @runs AS r ON r.RatingRunId=x.RatingRunId;
            SELECT @attrs=COUNT_BIG(*) FROM gridiron.PlayerAttribute AS x WITH (UPDLOCK,HOLDLOCK)
                JOIN @runs AS r ON r.RatingRunId=x.RatingRunId;
            SELECT @receipts=COUNT_BIG(*) FROM gridiron.MeasureReceipt AS x WITH (UPDLOCK,HOLDLOCK)
                JOIN @runs AS r ON r.RatingRunId=x.RatingRunId WHERE x.SubjectKind='PLAYER';
            SELECT @ratings=COUNT_BIG(*) FROM gridiron.PlayerRating AS x WITH (UPDLOCK,HOLDLOCK)
                JOIN @runs AS r ON r.RatingRunId=x.RatingRunId;
            SET @eligible=@fits+@attrs+@receipts+@ratings;
            SET @detail=(SELECT @request AS [request], @KeepDays AS keep_days, @GridironPolicyId AS gridiron_policy_id,
                              @fits AS PlayerPositionFit, @attrs AS PlayerAttribute, @receipts AS MeasureReceipt,
                              @ratings AS PlayerRating
                         FOR JSON PATH, WITHOUT_ARRAY_WRAPPER, INCLUDE_NULL_VALUES);
            IF @Apply=1 AND @eligible>0
            BEGIN
                EXEC sp_set_session_context @key=N'focus_retention', @value=1;
                DELETE x FROM gridiron.PlayerPositionFit AS x JOIN @runs AS r ON r.RatingRunId=x.RatingRunId;
                SET @Purged=ROWCOUNT_BIG();
                DELETE x FROM gridiron.PlayerAttribute AS x JOIN @runs AS r ON r.RatingRunId=x.RatingRunId;
                SET @Purged+=ROWCOUNT_BIG();
                DELETE x FROM gridiron.MeasureReceipt AS x JOIN @runs AS r ON r.RatingRunId=x.RatingRunId
                    WHERE x.SubjectKind='PLAYER';
                SET @Purged+=ROWCOUNT_BIG();
                DELETE x FROM gridiron.PlayerRating AS x JOIN @runs AS r ON r.RatingRunId=x.RatingRunId;
                SET @Purged+=ROWCOUNT_BIG();
                EXEC sp_set_session_context @key=N'focus_retention', @value=NULL;
            END;
            INSERT gridiron.Audit(AuditId, ScopeKey, EventKind, ActorSubjectHash, EntityKind, EntityId,
                                  ReasonCode, RequestId, CreatedAtUtc)
            VALUES ('GAU-'+LOWER(CONVERT(char(64),HASHBYTES('SHA2_256',
                       CONCAT(@event,N'|',@RetentionRunId,N'|',CONVERT(varchar(40),@NowUtc,126),N'|',@KeepDays)),2)),
                    @ScopeKey,@event,@ActorSubjectHash,'Retention',@RetentionRunId,CONCAT('ROWS=',@Purged),@RetentionRunId,@NowUtc);
            INSERT focus.RetentionRun(RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,
                                      Operator,StartedAtUtc,FinishedAtUtc,ReceiptPayload)
            VALUES (@RetentionRunId,'GRIDIRON_PLAYER_EVIDENCE',@Apply,@PolicyId,@cutoff,@eligible,@Purged,
                    @Operator,@started,SYSUTCDATETIME(),CONVERT(varbinary(max),@detail));
        END;
        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF XACT_STATE()<>0 ROLLBACK TRANSACTION;
        EXEC sp_set_session_context @key=N'focus_retention', @value=NULL;
        THROW;
    END CATCH;
    SELECT RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,StartedAtUtc,FinishedAtUtc,ReceiptPayload
    FROM focus.RetentionRun WHERE RetentionRunId=@RetentionRunId;
END;
GO

-- Only plays from old game results in closed seasons expire. Results, lineups, box scores and PlayLogSha
-- stay so that the seed and frozen inputs can regenerate and verify the play log.
CREATE OR ALTER PROCEDURE gridiron.usp_PurgeGameReplays
    @RetentionRunId varchar(80), @PolicyId varchar(80), @KeepDays int, @Apply bit, @Operator nvarchar(128),
    @NowUtc datetime2(6), @ActorSubjectHash char(64), @Purged int OUTPUT,
    @ScopeKey nvarchar(128)=NULL, @Mode varchar(8)='FIXTURE', @GridironPolicyId varchar(80)=NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    SET @Purged=0;
    IF @KeepDays IS NULL OR @KeepDays<90
        THROW 52043, 'GRIDIRON_RETENTION_TOO_SHORT: keep at least 90 days', 1;
    IF @ScopeKey IS NULL SELECT @ScopeKey=ScopeKey FROM focus.Policy WHERE PolicyId=@PolicyId;
    IF NULLIF(@ScopeKey,N'') IS NULL OR @Mode IS NULL OR CONVERT(varbinary(8),@Mode)<>CONVERT(varbinary(8),'FIXTURE')
       OR @NowUtc IS NULL OR @Apply IS NULL OR NULLIF(@Operator,N'') IS NULL OR NULLIF(@RetentionRunId,'') IS NULL
       OR @ActorSubjectHash IS NULL OR LEN(@ActorSubjectHash)<>64 OR @ActorSubjectHash COLLATE Latin1_General_100_BIN2 LIKE '%[^a-fA-F0-9]%'
        THROW 51908, 'RETENTION_SCOPE_REQUIRED', 1;
    DECLARE @lock int, @eligible bigint, @detail varchar(max), @started datetime2(6)=SYSUTCDATETIME(),
            @cutoff datetime2(6)=DATEADD(day,-@KeepDays,@NowUtc),
            @event varchar(40)=CASE @Apply WHEN 1 THEN 'REPLAYS_PURGED' ELSE 'REPLAYS_PREVIEW' END;
    DECLARE @request char(64)=CONVERT(char(64),HASHBYTES('SHA2_256',
        (SELECT @event AS event_kind, @PolicyId AS policy_id, @GridironPolicyId AS gridiron_policy_id,
                @KeepDays AS keep_days, @Mode AS mode, @ScopeKey AS [scope], @Operator AS actor, @ActorSubjectHash AS actor_hash
         FOR JSON PATH, WITHOUT_ARRAY_WRAPPER, INCLUDE_NULL_VALUES)),2);
    BEGIN TRY
        BEGIN TRANSACTION;
        EXEC @lock=sp_getapplock @Resource=N'GRIDIRON_RETENTION', @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=30000;
        IF @lock<0 THROW 52009, 'GRIDIRON_LOCK_UNAVAILABLE: retention lock not acquired', 1;
        IF EXISTS (SELECT 1 FROM focus.RetentionRun WITH (UPDLOCK,HOLDLOCK) WHERE RetentionRunId=@RetentionRunId)
        BEGIN
            SELECT @Purged=RowsDeleted FROM focus.RetentionRun
            WHERE RetentionRunId=@RetentionRunId AND Kind='GRIDIRON_REPLAY'
              AND CONVERT(varbinary(80),RetentionRunId)=CONVERT(varbinary(80),@RetentionRunId)
              AND JSON_VALUE(CONVERT(varchar(max),ReceiptPayload),'$.request')=@request;
            IF @@ROWCOUNT=0 THROW 51909, 'RETENTION_ID_REUSED', 1;
        END
        ELSE
        BEGIN
            DECLARE @games TABLE (GameResultId varchar(80) PRIMARY KEY);
            INSERT INTO @games (GameResultId)
            SELECT g.GameResultId
            FROM gridiron.League AS l
            JOIN gridiron.Season AS s ON s.LeagueId=l.LeagueId
            JOIN gridiron.Fixture AS f ON f.SeasonId=s.SeasonId
            JOIN gridiron.GameResult AS g ON g.FixtureId=f.FixtureId
            WHERE CONVERT(varbinary(256),l.ScopeKey)=CONVERT(varbinary(256),@ScopeKey)
              AND l.Mode=@Mode AND s.ClosedAtUtc IS NOT NULL AND g.CreatedAtUtc<@cutoff;
            SELECT @eligible=COUNT_BIG(*) FROM gridiron.Play AS p WITH (UPDLOCK,HOLDLOCK)
                JOIN @games AS g ON g.GameResultId=p.GameResultId;
            SET @detail=(SELECT @request AS [request], @KeepDays AS keep_days, @GridironPolicyId AS gridiron_policy_id,
                              @eligible AS Play
                         FOR JSON PATH, WITHOUT_ARRAY_WRAPPER, INCLUDE_NULL_VALUES);
            IF @Apply=1 AND @eligible>0
            BEGIN
                EXEC sp_set_session_context @key=N'focus_retention', @value=1;
                DELETE p FROM gridiron.Play AS p JOIN @games AS g ON g.GameResultId=p.GameResultId;
                SET @Purged=ROWCOUNT_BIG();
                EXEC sp_set_session_context @key=N'focus_retention', @value=NULL;
            END;
            INSERT gridiron.Audit(AuditId, ScopeKey, EventKind, ActorSubjectHash, EntityKind, EntityId,
                                  ReasonCode, RequestId, CreatedAtUtc)
            VALUES ('GAU-'+LOWER(CONVERT(char(64),HASHBYTES('SHA2_256',
                       CONCAT(@event,N'|',@RetentionRunId,N'|',CONVERT(varchar(40),@NowUtc,126),N'|',@KeepDays)),2)),
                    @ScopeKey,@event,@ActorSubjectHash,'Retention',@RetentionRunId,CONCAT('ROWS=',@Purged),@RetentionRunId,@NowUtc);
            INSERT focus.RetentionRun(RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,
                                      Operator,StartedAtUtc,FinishedAtUtc,ReceiptPayload)
            VALUES (@RetentionRunId,'GRIDIRON_REPLAY',@Apply,@PolicyId,@cutoff,@eligible,@Purged,
                    @Operator,@started,SYSUTCDATETIME(),CONVERT(varbinary(max),@detail));
        END;
        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF XACT_STATE()<>0 ROLLBACK TRANSACTION;
        EXEC sp_set_session_context @key=N'focus_retention', @value=NULL;
        THROW;
    END CATCH;
    SELECT RetentionRunId,Kind,Applied,PolicyId,CutoffUtc,RowsEligible,RowsDeleted,StartedAtUtc,FinishedAtUtc,ReceiptPayload
    FROM focus.RetentionRun WHERE RetentionRunId=@RetentionRunId;
END;
GO

-- Retention (focus_retention only): erase one person-player's work-derived evidence now (opt-out with erasure, or an
-- erasure request), whatever its age. Lineups, plays and box stats are kept (football rows): they carry the
-- pseudonymous player id and, in lineups, the position fit at kickoff (LineupSlot.FitRatingAtKickoff, part of the
-- lineup proof behind LineupSha). Franchise ratings never contained person data.
CREATE OR ALTER PROCEDURE gridiron.usp_ErasePlayerEvidence
    @PlayerId varchar(80), @NowUtc datetime2(6), @ActorSubjectHash char(64), @RequestId varchar(80), @Erased int OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @lock int;
    EXEC @lock = sp_getapplock @Resource = N'GRIDIRON_RETENTION', @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 30000;
    IF @lock < 0 THROW 52030, 'GRIDIRON_LOCK_UNAVAILABLE: retention lock not acquired', 1;
    DECLARE @scope nvarchar(128), @kind varchar(16);
    SELECT @scope = l.ScopeKey, @kind = p.PlayerKind
    FROM gridiron.Player AS p
    JOIN gridiron.League AS l ON l.LeagueId = p.LeagueId
    WHERE p.PlayerId = @PlayerId;
    IF @scope IS NULL THROW 52044, 'GRIDIRON_PLAYER_UNKNOWN', 1;
    IF @kind = 'AVATAR' THROW 52045, 'GRIDIRON_ERASE_AVATAR: avatars carry no personal evidence', 1;
    EXEC sp_set_session_context @key = N'focus_retention', @value = 1;
    DECLARE @n int = 0;
    DELETE FROM gridiron.PlayerPositionFit WHERE PlayerId = @PlayerId; SET @n += @@ROWCOUNT;
    DELETE FROM gridiron.PlayerAttribute WHERE PlayerId = @PlayerId; SET @n += @@ROWCOUNT;
    DELETE FROM gridiron.MeasureReceipt WHERE SubjectKind = 'PLAYER' AND SubjectId = @PlayerId; SET @n += @@ROWCOUNT;
    DELETE FROM gridiron.PlayerRating WHERE PlayerId = @PlayerId; SET @n += @@ROWCOUNT;
    SET @Erased = @n;
    EXEC sp_set_session_context @key = N'focus_retention', @value = 0;
    INSERT INTO gridiron.Audit(AuditId, ScopeKey, EventKind, ActorSubjectHash, EntityKind, EntityId, ReasonCode, RequestId,
                               IdempotencyKey, BeforeSha, AfterSha, CreatedAtUtc)
    VALUES ('GAU-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(N'EVIDENCE_ERASED|', @PlayerId, N'|', @RequestId)), 2)),
            @scope, 'EVIDENCE_ERASED', @ActorSubjectHash, 'Player', @PlayerId, CONCAT('ROWS=', @n), @RequestId, NULL, NULL, NULL, @NowUtc);
    COMMIT TRANSACTION;
END;
GO
