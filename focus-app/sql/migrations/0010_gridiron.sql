-- P24-10 and R12b-01. Require consent and scope the purge receipts.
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
-- RSG-03. Reserve franchise, week state and roster changes for their procedures.
REVOKE INSERT ON [gridiron].[Franchise] FROM [focus_gridiron_worker];
REVOKE INSERT ON [gridiron].[RosterEntry] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[Audit] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[Award] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[BoxStat] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[Enrollment] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[FeedReceipt] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[Fixture] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[Franchise] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[FranchiseAttribute] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[FranchiseRating] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[GameResult] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[League] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[LineupSlot] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[MeasureReceipt] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[Play] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[Player] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[PlayerAttribute] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[PlayerPositionFit] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[PlayerRating] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[Policy] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[RatingRun] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[RosterEntry] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[Season] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[SeasonFranchise] FROM [focus_gridiron_worker];
REVOKE UPDATE ON [gridiron].[Week] FROM [focus_gridiron_worker];
GRANT UPDATE ON [gridiron].[League] ([RetiredAtUtc]) TO [focus_gridiron_worker];
GRANT UPDATE ON [gridiron].[Season] ([ClosedAtUtc]) TO [focus_gridiron_worker];
GRANT UPDATE ON [gridiron].[Player] ([RetiredAtUtc]) TO [focus_gridiron_worker];
GO
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Append-only consent events of person players (SYNTHETIC_PERSON in FIXTURE leagues, ENROLLED_PERSON in LIVE_PERSONAL leagues). Participation requires explicit consent. The latest effective event determines eligibility. The rating engine excludes people who have opted out (C-54).', @level0type = N'SCHEMA', @level0name = N'gridiron', @level1type = N'TABLE', @level1name = N'Enrollment';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Person player (SYNTHETIC_PERSON or ENROLLED_PERSON). Avatars cannot enroll.', @level0type = N'SCHEMA', @level0name = N'gridiron', @level1type = N'TABLE', @level1name = N'Enrollment', @level2type = N'COLUMN', @level2name = N'PlayerId';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'GAU-<sha256(event kind|entity id|discriminator)>. Franchise and week procedures use the new version. Roster events omit the discriminator. Purges use the retention run ID as the entity ID, with run time and keep days as the discriminator. Erasure and worker events use the request ID.', @level0type = N'SCHEMA', @level0name = N'gridiron', @level1type = N'TABLE', @level1name = N'Audit', @level2type = N'COLUMN', @level2name = N'AuditId';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Week, RatingRun, GameResult, Enrollment, RosterEntry, Franchise, Player, Policy, Award, Retention.', @level0type = N'SCHEMA', @level0name = N'gridiron', @level1type = N'TABLE', @level1name = N'Audit', @level2type = N'COLUMN', @level2name = N'EntityKind';
GO
