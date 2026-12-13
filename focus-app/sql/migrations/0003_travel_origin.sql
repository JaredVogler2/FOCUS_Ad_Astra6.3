-- A previous duty at an unknown location requires travel to the next known aircraft.
ALTER TABLE [focus].[PlanDuty] DROP CONSTRAINT [CK_PlanDuty_Travel];
GO
ALTER TABLE [focus].[PlanDuty] WITH CHECK ADD CONSTRAINT [CK_PlanDuty_Travel] CHECK (Kind <> 'TRAVEL' OR (ToLine IS NOT NULL AND (FromLine IS NULL OR FromLine <> ToLine)));
GO
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Aircraft line before a TRAVEL duty. NULL when the previous duty''s location is unknown (travel.unknown_origin_minutes).', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PlanDuty', @level2type = N'COLUMN', @level2name = N'FromLine';
GO
