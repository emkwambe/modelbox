/**
 * The evidence pack's invented merger, as the specs and the filmed
 * demonstration tell it: what maps to what, and the change made after the
 * approval. A column's type has no control on screen, so it changes through the
 * API.
 */

import type { Page } from '@playwright/test';

import { api } from './appliance';
import { expect } from './network';

export const QUESTION = 'What identifies a member after the merger?';
export const ANSWER = 'member_no, as Example Legacy CU issued it: it is unique and never reused.';
export const MAPPING = 'Example Legacy CU to Example Core CU';
export const LEGACY = 'Example Legacy CU (invented)';
export const CORE = 'Example Core CU (invented)';
export const NAME_RULE = 'First name, one space, last name.';
export const NO_CONSENT = 'Example Legacy CU does not record consent. It must be collected.';

/** Target table and column, and the source it comes from; without one, it is explicitly unmapped. */
export type Entry = readonly [string, string, string?, ...string[]];
export const ENTRIES: readonly Entry[] = [
  ['Member', 'MemberNumber', 'member', 'member_no'],
  ['Member', 'FullName', 'member', 'first_name', 'last_name'],
  ['Member', 'DateOfBirth', 'member', 'birth_date'],
  ['Member', 'JoinedOn', 'member', 'joined_date'],
  ['Member', 'BranchCode', 'member', 'home_branch'],
  ['Member', 'EStatementConsent'],
  ['ShareAccount', 'AccountNumber', 'share_account', 'share_account_no'],
  ['ShareAccount', 'MemberNumber', 'share_account', 'member_no'],
  ['ShareAccount', 'ShareType', 'share_account', 'share_type'],
  ['ShareAccount', 'CurrentBalance', 'share_account', 'balance'],
  ['ShareAccount', 'OpenedOn', 'share_account', 'opened_date'],
  ['ShareAccount', 'AccountStatus', 'share_account', 'status'],
  ['Loan', 'LoanNumber', 'loan', 'loan_no'],
  ['Loan', 'MemberNumber', 'loan', 'member_no'],
  ['Loan', 'PrincipalBalance', 'loan', 'principal_balance'],
  ['Loan', 'AnnualRate', 'loan', 'annual_rate'],
  ['Loan', 'OriginatedOn', 'loan', 'originated_date'],
  ['Loan', 'MaturesOn', 'loan', 'maturity_date'],
];

/** Record one entry of the mapping. */
export async function addEntry(page: Page, mapping: string, [entity, column, source, ...columns]: Entry) {
  await api(page, 'POST', `/mappings/${mapping}/entries`, {
    data: {
      target: { entity, column },
      kind: source ? 'mapped' : 'not_yet_mapped',
      sources: columns.map((c) => ({ entity: source, column: c })),
      fields: !source ? { rule_description: NO_CONSENT } : columns.length > 1 ? { rule_description: NAME_RULE } : {},
    },
  });
}

/** Give ShareAccount.CurrentBalance two more digits: a change the approval did not cover. */
export async function widenBalance(page: Page, core: string) {
  const model = await api<{
    entities: { entity_name: string; columns: { name: string; data_type: string; source_data_type: string }[] }[];
    relationships: object[];
  }>(page, 'GET', `/model/${core}`);
  const balance = model.entities
    .find((e) => e.entity_name === 'ShareAccount')!
    .columns.find((c) => c.name === 'CurrentBalance')!;
  const was = balance.data_type;
  balance.data_type = was.replace('12', '14');
  balance.source_data_type = balance.source_data_type.replace('12', '14'); // The type as declared.
  expect(balance.data_type, 'fixture sanity: the change is a change').not.toBe(was);
  await api(page, 'PUT', `/model/${core}/graph`, {
    data: { entities: model.entities, relationships: model.relationships },
  });
}
