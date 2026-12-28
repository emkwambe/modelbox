-- Example Core CU, as "deployed": an INVENTED schema, written by hand for the ModelBox evidence pack.
-- It describes no real institution or product, and holds no institution's schema or data.
-- It is example_core_cu.sql with CurrentBalance at decimal(14, 2), the change step 4 makes to the
-- documented model too, and three changes nobody documented:
--   1. [Loan].[MaturesOn] is gone;
--   2. [Member].[PreferredName] is new, and nullable;
--   3. the description of [ShareAccount].[AccountStatus] reads differently.
CREATE TABLE [dbo].[Member](
	[MemberNumber] [varchar](12) NOT NULL,
	[FullName] [nvarchar](121) NOT NULL,
	[DateOfBirth] [date] NOT NULL,
	[JoinedOn] [date] NOT NULL,
	[BranchCode] [char](4) NOT NULL,
	[EStatementConsent] [bit] NULL,
	[PreferredName] [nvarchar](60) NULL,
 CONSTRAINT [PK_Member] PRIMARY KEY CLUSTERED
(
	[MemberNumber] ASC
)
) ON [PRIMARY]
GO
CREATE TABLE [dbo].[ShareAccount](
	[AccountNumber] [varchar](20) NOT NULL,
	[MemberNumber] [varchar](12) NOT NULL,
	[ShareType] [varchar](10) NOT NULL,
	[CurrentBalance] [decimal](14, 2) NOT NULL,
	[OpenedOn] [date] NOT NULL,
	[AccountStatus] [varchar](10) NOT NULL,
 CONSTRAINT [PK_ShareAccount] PRIMARY KEY CLUSTERED
(
	[AccountNumber] ASC
)
) ON [PRIMARY]
GO
CREATE TABLE [dbo].[Loan](
	[LoanNumber] [varchar](20) NOT NULL,
	[MemberNumber] [varchar](12) NOT NULL,
	[PrincipalBalance] [decimal](14, 2) NOT NULL,
	[AnnualRate] [decimal](6, 4) NOT NULL,
	[OriginatedOn] [date] NOT NULL,
 CONSTRAINT [PK_Loan] PRIMARY KEY CLUSTERED
(
	[LoanNumber] ASC
)
) ON [PRIMARY]
GO
ALTER TABLE [dbo].[ShareAccount]  WITH CHECK ADD  CONSTRAINT [FK_ShareAccount_Member] FOREIGN KEY([MemberNumber])
REFERENCES [dbo].[Member] ([MemberNumber])
GO
ALTER TABLE [dbo].[ShareAccount] CHECK CONSTRAINT [FK_ShareAccount_Member]
GO
ALTER TABLE [dbo].[Loan]  WITH CHECK ADD  CONSTRAINT [FK_Loan_Member] FOREIGN KEY([MemberNumber])
REFERENCES [dbo].[Member] ([MemberNumber])
GO
ALTER TABLE [dbo].[Loan] CHECK CONSTRAINT [FK_Loan_Member]
GO
ALTER TABLE [dbo].[ShareAccount]  WITH CHECK ADD  CONSTRAINT [CK_ShareAccount_Status] CHECK  (([AccountStatus]='closed' OR [AccountStatus]='dormant' OR [AccountStatus]='open'))
GO
ALTER TABLE [dbo].[ShareAccount] CHECK CONSTRAINT [CK_ShareAccount_Status]
GO
EXEC sys.sp_addextendedproperty @name=N'MS_Description', @value=N'One row for each member of the merged credit union.' , @level0type=N'SCHEMA',@level0name=N'dbo', @level1type=N'TABLE',@level1name=N'Member'
GO
EXEC sys.sp_addextendedproperty @name=N'MS_Description', @value=N'Open, dormant or closed. Set nightly by the servicing batch.' , @level0type=N'SCHEMA',@level0name=N'dbo', @level1type=N'TABLE',@level1name=N'ShareAccount', @level2type=N'COLUMN',@level2name=N'AccountStatus'
GO
