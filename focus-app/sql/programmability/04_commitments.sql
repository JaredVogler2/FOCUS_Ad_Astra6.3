-- 04_commitments.sql — delivery-commitment hysteresis persistence (hand-written; S10)
-- The application derives each hysteresis decision (focus.engine.commitments.observe) from the row it read at
-- @ExpectedVersion; these procedures only commit it atomically: the observation, its change events and the versioned
-- state row in ONE transaction, so an event can never exist without its state change. The observation key includes the
-- accepted plan, so a replayed or rejected run is a no-op and never adds a confirmation.
-- Error numbers 51401–51449 (51420 = optimistic version conflict, as in prompt 16).
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- @EventsJson: [{"EventId","DedupeKey","EventType","ContentSha","PayloadB64"}]
CREATE OR ALTER PROCEDURE focus.usp_RecordDeliveryObservation
    @ScopeKey nvarchar(128), @LineNumber int, @AcceptedPlanId varchar(80), @ExpectedVersion bigint,
    @Decision varchar(16), @RawProjectionDate date, @DeltaDays int, @Risk nvarchar(400), @SafetyAlert nvarchar(400),
    @CurrentDate date, @OriginalDate date, @PendingDate date, @ConfirmationCount int, @StatePayload varbinary(max),
    @ObservationPayload varbinary(max), @EventsJson nvarchar(max), @NowUtc datetime2(6), @Replayed bit OUTPUT
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @sealed bit = 0;
    SELECT @sealed = 1 FROM focus.DeliveryReceipt WITH (UPDLOCK,HOLDLOCK)
    WHERE ScopeKey = @ScopeKey AND AcceptedPlanId = @AcceptedPlanId;
    IF EXISTS (SELECT 1 FROM focus.DeliveryCommitmentObservation WITH (UPDLOCK, HOLDLOCK)
               WHERE ScopeKey = @ScopeKey AND LineNumber = @LineNumber AND AcceptedPlanId = @AcceptedPlanId)
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM focus.DeliveryCommitmentObservation
                       WHERE ScopeKey = @ScopeKey AND LineNumber = @LineNumber AND AcceptedPlanId = @AcceptedPlanId
                         AND CONVERT(varbinary(256),ScopeKey) = CONVERT(varbinary(256),@ScopeKey)
                         AND DATALENGTH(Payload) = DATALENGTH(@ObservationPayload) AND Payload = @ObservationPayload)
            THROW 51407, 'DELIVERY_OBSERVATION_CONFLICT', 1;
        SET @Replayed = 1;                                   -- replay of the same accepted plan: nothing changes
        COMMIT TRANSACTION;
        RETURN;
    END;
    IF @sealed = 1 THROW 51406, 'DELIVERY_RECEIPT_SEALED', 1;
    IF NOT EXISTS (SELECT 1 FROM focus.PublishedPlan WHERE PlanId = @AcceptedPlanId
                   AND CONVERT(varbinary(256),ScopeKey) = CONVERT(varbinary(256),@ScopeKey))
        THROW 51401, 'COMMITMENT_OBSERVATION_REQUIRES_AN_ACCEPTED_PLAN', 1;
    DECLARE @current bigint, @original date;
    SELECT @current = Version, @original = OriginalDate FROM focus.DeliveryCommitment WITH (UPDLOCK, HOLDLOCK)
    WHERE ScopeKey = @ScopeKey AND LineNumber = @LineNumber;
    IF @ExpectedVersion IS NULL OR COALESCE(@current, 0) <> @ExpectedVersion
        THROW 51420, 'COMMITMENT_VERSION_MOVED: re-read and re-derive', 1;
    IF @original IS NOT NULL AND @OriginalDate IS NOT NULL AND @OriginalDate <> @original
        THROW 51403, 'ORIGINAL_COMMITMENT_DATE_NEVER_CHANGES', 1;
    INSERT focus.DeliveryCommitmentObservation (ScopeKey, LineNumber, AcceptedPlanId, Decision, RawProjectionDate, DeltaDays, FromVersion,
                                                Risk, SafetyAlert, ObservedAtUtc, Payload)
    VALUES (@ScopeKey, @LineNumber, @AcceptedPlanId, @Decision, @RawProjectionDate, @DeltaDays, @ExpectedVersion,
            @Risk, @SafetyAlert, @NowUtc, @ObservationPayload);
    INSERT focus.Event (EventId, ScopeKey, DedupeKey, Feed, Origin, EventType, LineNumber, JobId, PhaseId, PersonId, Verified,
                        EffectiveAtUtc, RecordedAtUtc, ObservedAtUtc, IngestedAtUtc, SourceSequence, SourceRevision, SupersedesEventId,
                        ContentSha, Payload)
    SELECT e.EventId, @ScopeKey, e.DedupeKey, NULL, 'DERIVED', e.EventType, @LineNumber, NULL, NULL, NULL, 0,
           @NowUtc, @NowUtc, @NowUtc, @NowUtc, NULL, @AcceptedPlanId, NULL, e.ContentSha, focus.ufn_Base64ToBinary(e.PayloadB64)
    FROM OPENJSON(ISNULL(@EventsJson, N'[]'))
         WITH (EventId varchar(80), DedupeKey varchar(256), EventType varchar(48), ContentSha char(64), PayloadB64 varchar(max)) AS e
    WHERE NOT EXISTS (SELECT 1 FROM focus.Event AS x WHERE x.ScopeKey = @ScopeKey AND x.DedupeKey = e.DedupeKey);
    IF @CurrentDate IS NOT NULL
    BEGIN
        IF @current IS NULL
            INSERT focus.DeliveryCommitment (ScopeKey, LineNumber, OriginalDate, CurrentDate, PendingDate, ConfirmationCount,
                                             LastAcceptedPlanId, Version, StatePayload, UpdatedAtUtc)
            VALUES (@ScopeKey, @LineNumber, ISNULL(@OriginalDate, @CurrentDate), @CurrentDate, @PendingDate, @ConfirmationCount,
                    @AcceptedPlanId, 1, @StatePayload, @NowUtc);
        ELSE
            UPDATE focus.DeliveryCommitment
               SET CurrentDate = @CurrentDate, PendingDate = @PendingDate, ConfirmationCount = @ConfirmationCount,
                   LastAcceptedPlanId = @AcceptedPlanId, Version = Version + 1, StatePayload = @StatePayload, UpdatedAtUtc = @NowUtc
             WHERE ScopeKey = @ScopeKey AND LineNumber = @LineNumber AND Version = @ExpectedVersion;   -- OriginalDate never changes
    END;
    SET @Replayed = 0;
    COMMIT TRANSACTION;
END;
GO

-- Seal one accepted plan's observations: the receipt is written only when every observed aircraft row exists.
CREATE OR ALTER PROCEDURE focus.usp_RecordDeliveryReceipt
    @ScopeKey nvarchar(128), @AcceptedPlanId varchar(80), @AircraftObserved int, @ContentSha char(64), @Payload varbinary(max),
    @NowUtc datetime2(6)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    IF NOT EXISTS (SELECT 1 FROM focus.PublishedPlan WHERE PlanId = @AcceptedPlanId
                   AND CONVERT(varbinary(256),ScopeKey) = CONVERT(varbinary(256),@ScopeKey))
        THROW 51408, 'DELIVERY_RECEIPT_REQUIRES_AN_ACCEPTED_PLAN', 1;
    IF EXISTS (SELECT 1 FROM focus.DeliveryReceipt WITH (UPDLOCK,HOLDLOCK) WHERE ScopeKey = @ScopeKey AND AcceptedPlanId = @AcceptedPlanId)
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM focus.DeliveryReceipt WHERE ScopeKey = @ScopeKey AND AcceptedPlanId = @AcceptedPlanId AND ContentSha = @ContentSha
                         AND AircraftObserved = @AircraftObserved AND Payload = @Payload AND DATALENGTH(Payload) = DATALENGTH(@Payload))
            THROW 51404, 'DELIVERY_RECEIPT_REPLAYED_WITH_DIFFERENT_CONTENT', 1;
        COMMIT TRANSACTION;
        RETURN;
    END;
    IF @AircraftObserved IS NULL OR (SELECT COUNT(*) FROM focus.DeliveryCommitmentObservation WHERE ScopeKey = @ScopeKey AND AcceptedPlanId = @AcceptedPlanId) <> @AircraftObserved
        THROW 51405, 'DELIVERY_RECEIPT_COUNT_MISMATCH: not every aircraft observation of the plan is recorded', 1;
    INSERT focus.DeliveryReceipt (ScopeKey, AcceptedPlanId, AircraftObserved, ContentSha, Payload, RecordedAtUtc)
    VALUES (@ScopeKey, @AcceptedPlanId, @AircraftObserved, @ContentSha, @Payload, @NowUtc);
    COMMIT TRANSACTION;
END;
GO

-- Readback: each aircraft's committed state with its latest observation (Commitments, Management and Project views).
CREATE OR ALTER VIEW focus.vDeliveryCommitmentState
AS
SELECT c.ScopeKey, c.LineNumber, c.OriginalDate, c.CurrentDate, c.PendingDate, c.ConfirmationCount, c.LastAcceptedPlanId, c.Version,
       c.UpdatedAtUtc, o.RawProjectionDate AS LastRawProjectionDate, o.DeltaDays AS LastDeltaDays, o.Risk AS LastRisk,
       o.SafetyAlert AS LastSafetyAlert, o.Decision AS LastDecision, o.ObservedAtUtc AS LastObservedAtUtc
FROM focus.DeliveryCommitment AS c
OUTER APPLY (SELECT TOP (1) x.RawProjectionDate, x.DeltaDays, x.Risk, x.SafetyAlert, x.Decision, x.ObservedAtUtc
             FROM focus.DeliveryCommitmentObservation AS x
             WHERE x.ScopeKey = c.ScopeKey AND x.LineNumber = c.LineNumber
             ORDER BY x.FromVersion DESC, x.ObservedAtUtc DESC) AS o;
GO
