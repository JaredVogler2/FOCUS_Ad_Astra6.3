-- 08_landing_economics_test.sql — producer receipts and landing event revisions (S02) and the S07 economics row
-- constraints (status/due/zero/unknown/summary) on the real engine (A201–A210 storage side, A73–A77 storage side).
SET NOCOUNT ON;
DECLARE @ok int = 0, @msg nvarchar(4000);
-- valid SNAPSHOT receipt with current batch; valid certified-empty EVENT receipt
INSERT focus_stage.ProducerReceipt (Feed, FeedKind, Complete, CertifiedEmpty, CurrentBatchId, RowsPublished, CoveredThroughUtc, Producer, UpstreamRevision, UpdatedAtUtc)
VALUES ('work_progress','SNAPSHOT',1,0,'B1',2,'2026-10-26T09:00:00',N'mes',N'r1','2026-10-26T09:01:00'),
       ('part_events','EVENT',1,1,NULL,0,'2026-10-26T10:00:00',N'erp',N'r9','2026-10-26T09:02:00');
SET @ok += 1;
BEGIN TRY  -- EVENT feed may not carry a batch id
  INSERT focus_stage.ProducerReceipt (Feed, FeedKind, Complete, CertifiedEmpty, CurrentBatchId, Producer, UpstreamRevision, UpdatedAtUtc)
  VALUES ('holding_events','EVENT',1,0,'B9',N'hr',N'r1','2026-10-26T09:00:00');
  THROW 59101, 'TEST FAILED: EVENT receipt with batch accepted', 1;
END TRY BEGIN CATCH IF ERROR_NUMBER() <> 547 BEGIN SET @msg = ERROR_MESSAGE(); THROW 59102, @msg, 1; END END CATCH;
BEGIN TRY  -- wrong kind for a SNAPSHOT feed
  INSERT focus_stage.ProducerReceipt (Feed, FeedKind, Complete, CertifiedEmpty, Producer, UpstreamRevision, UpdatedAtUtc)
  VALUES ('shift_roster','EVENT',0,0,N'hr',N'r1','2026-10-26T09:00:00');
  THROW 59103, 'TEST FAILED: shift_roster as EVENT accepted', 1;
END TRY BEGIN CATCH IF ERROR_NUMBER() <> 547 BEGIN SET @msg = ERROR_MESSAGE(); THROW 59104, @msg, 1; END END CATCH;
BEGIN TRY  -- unknown feed
  INSERT focus_stage.ProducerReceipt (Feed, FeedKind, Complete, CertifiedEmpty, Producer, UpstreamRevision, UpdatedAtUtc)
  VALUES ('tool_requirements','SNAPSHOT',0,0,N'x',N'r1','2026-10-26T09:00:00');
  THROW 59105, 'TEST FAILED: unknown feed accepted', 1;
END TRY BEGIN CATCH IF ERROR_NUMBER() <> 547 BEGIN SET @msg = ERROR_MESSAGE(); THROW 59106, @msg, 1; END END CATCH;
PRINT 'PASS producer receipt feed/kind/batch checks';
-- event feed revisions: same key, two revisions; NULL evidence allowed
INSERT focus_stage.PartEvent (PartEventKey, SourceRevision, RecordId, EventKind, EffectiveAtUtc, ObservedAtUtc, EvidenceRef)
VALUES ('PE-1','1',50501,'ETA','2026-10-27T12:00:00','2026-10-26T08:00:00',NULL),
       ('PE-1','2',50501,'RECEIVED','2026-10-27T18:15:00','2026-10-27T18:20:00',N'RCV-1');
PRINT 'PASS event revisions and NULL evidence';
-- S07 economics row checks
DECLARE @pol varchar(80) = 'POL-' + REPLICATE('e',64), @run varchar(80) = 'RUN-' + REPLICATE('7',64), @snp varchar(80) = 'SNP-' + REPLICATE('7',64), @r bit;
INSERT focus.Policy (PolicyId, PolicyKey, Revision, ScopeKey, Purpose, Status, EffectiveFromUtc, ContentSha, SemanticSha, Payload)
VALUES (@pol,'rebuild-v1',1,N'SITE=DEMO;PROGRAM=787','ALL','DEMONSTRATION','2026-01-01',REPLICATE('e',64),REPLICATE('f',64),CAST('{}' AS varbinary(max)));
EXEC focus.usp_BeginSourceRun @run, N'SITE=DEMO;PROGRAM=787', 'k-s07', 'FIXTURE', '2026-10-26T10:00:00', @pol, 'ref', N't', @r OUTPUT;
INSERT focus.Snapshot (SnapshotId, SourceRunId, PolicyId, Namespace, CensusAircraft, CensusJobs, AdmittedJobs, BlockedJobs, QuarantinedJobs, ExcludedJobs, ContentSha, PayloadGzip)
VALUES (@snp, @run, @pol, 'FIXTURE', 6, 19, 18, 1, 0, 0, REPLICATE('7',64), COMPRESS(CAST('{}' AS varbinary(max))));
INSERT focus.SnapshotAircraftEconomics (SnapshotId, LineNumber, Status, Authority, CustomerCode, MinorModel, TermId, SelectorType, TermVersion, DailyRateText, DailyRateCentsDisplay, Currency, Curve, CapPolicy, Cs744UnloadDate, DueProxyDate, DueUtc, DueBasis, ReasonCodes)
VALUES (@snp, 1301, 'KNOWN', 'ASSUMED', 'DEMO', 9, NEWID(), 'CUSTOMER_MODEL', 1, '40.0000', 4000.00, 'USD', 'LINEAR_DAILY', 'EXPLICIT_ONLY', '2026-10-28', '2026-10-30', '2026-10-31T04:00:00', 'CS_PLANNING_PROXY', N'ASSUMED_PLANNING_TERM;CAP_FIELD_NOT_APPLIED');
INSERT focus.SnapshotAircraftEconomics (SnapshotId, LineNumber, Status, Authority, FirstUnknownReason, ReasonCodes, Curve, CapPolicy, Cs744UnloadDate, DueProxyDate, DueUtc, DueBasis)
VALUES (@snp, 1306, 'UNKNOWN', 'UNKNOWN', 'AIRCRAFT_NOT_MAPPED', N'AIRCRAFT_NOT_MAPPED', 'LINEAR_DAILY', 'EXPLICIT_ONLY', '2026-10-28', '2026-10-30', '2026-10-31T04:00:00', 'CS_PLANNING_PROXY');
BEGIN TRY   -- KNOWN without a due instant
  INSERT focus.SnapshotAircraftEconomics (SnapshotId, LineNumber, Status, Authority, TermId, DailyRateText, DailyRateCentsDisplay, Curve, CapPolicy, DueBasis)
  VALUES (@snp, 1302, 'KNOWN', 'ASSUMED', NEWID(), '10.0000', 1000.00, 'LINEAR_DAILY', 'EXPLICIT_ONLY', 'CS_PLANNING_PROXY');
  THROW 59111, 'TEST FAILED: KNOWN without due accepted', 1;
END TRY BEGIN CATCH IF ERROR_NUMBER() <> 547 BEGIN SET @msg = ERROR_MESSAGE(); THROW 59112, @msg, 1; END END CATCH;
BEGIN TRY   -- ZERO with a positive rate
  INSERT focus.SnapshotAircraftEconomics (SnapshotId, LineNumber, Status, Authority, TermId, DailyRateText, DailyRateCentsDisplay, Curve, CapPolicy, Cs744UnloadDate, DueProxyDate, DueUtc, DueBasis)
  VALUES (@snp, 1303, 'ZERO', 'ASSUMED', NEWID(), '50.0000', 5000.00, 'LINEAR_DAILY', 'EXPLICIT_ONLY', '2026-10-28', '2026-10-30', '2026-10-31T04:00:00', 'CS_PLANNING_PROXY');
  THROW 59113, 'TEST FAILED: ZERO with positive rate accepted', 1;
END TRY BEGIN CATCH IF ERROR_NUMBER() <> 547 BEGIN SET @msg = ERROR_MESSAGE(); THROW 59114, @msg, 1; END END CATCH;
BEGIN TRY   -- UNKNOWN without a first reason
  INSERT focus.SnapshotAircraftEconomics (SnapshotId, LineNumber, Status, Authority, Curve, CapPolicy, DueBasis)
  VALUES (@snp, 1304, 'UNKNOWN', 'UNKNOWN', 'LINEAR_DAILY', 'EXPLICIT_ONLY', 'CS_PLANNING_PROXY');
  THROW 59115, 'TEST FAILED: UNKNOWN without reason accepted', 1;
END TRY BEGIN CATCH IF ERROR_NUMBER() <> 547 BEGIN SET @msg = ERROR_MESSAGE(); THROW 59116, @msg, 1; END END CATCH;
INSERT focus.SnapshotEconomicsSummary (SnapshotId, AircraftTotal, RateKnown, DueKnown, PricedKnown, PastDueAtCutoff, AircraftWithoutRateJson, AircraftWithoutDueJson, UnknownByReasonJson, RateTableSha, BuiltAtUtc)
VALUES (@snp, 6, 5, 6, 5, 0, N'[1306]', N'[]', N'{"AIRCRAFT_NOT_MAPPED":1}', NULL, SYSUTCDATETIME());
BEGIN TRY   -- priced cannot exceed rate-known
  UPDATE focus.SnapshotEconomicsSummary SET PricedKnown = 6 WHERE SnapshotId = @snp;
  THROW 59117, 'TEST FAILED: PricedKnown > RateKnown accepted', 1;
END TRY BEGIN CATCH IF ERROR_NUMBER() <> 547 BEGIN SET @msg = ERROR_MESSAGE(); THROW 59118, @msg, 1; END END CATCH;
PRINT 'PASS S07 status, due, zero, unknown and summary checks';
