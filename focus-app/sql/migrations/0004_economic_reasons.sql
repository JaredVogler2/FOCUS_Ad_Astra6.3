-- Preserve the full S07 reason even when it exceeds the old display width.
ALTER TABLE [focus].[PlanAircraftOutcome] DROP CONSTRAINT [CK_PlanAircraftOutcome_Cost];
GO
ALTER TABLE [focus].[PlanAircraftOutcome] ALTER COLUMN [CostUnknownReason] varchar(48) NULL;
GO
ALTER TABLE [focus].[PlanAircraftOutcome] WITH CHECK ADD CONSTRAINT [CK_PlanAircraftOutcome_Cost] CHECK (CostState IN ('KNOWN','CONDITIONAL','ZERO','UNKNOWN') AND (CostState <> 'UNKNOWN' OR CostUnknownReason IS NOT NULL));
GO
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Term SourceReference (e.g. "airline_economic_proxy.csv sha256=<hex>; operator=<name>").', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'SnapshotAircraftEconomics', @level2type = N'COLUMN', @level2name = N'RateSourceReference';
GO
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Deferred phases - every phase the plan leaves unplaced, whatever the deferral reason (comparator key deferred_phases). Order 6.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'CandidatePlan', @level2type = N'COLUMN', @level2name = N'UnplacedForCapacity';
GO
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'First cause: the line''s S07 FirstUnknownReason code (focus.SnapshotAircraftEconomics) when its economics are UNKNOWN or UNSUPPORTED, otherwise COMPLETION_UNKNOWN when only the finish is unknown.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PlanAircraftOutcome', @level2type = N'COLUMN', @level2name = N'CostUnknownReason';
GO
