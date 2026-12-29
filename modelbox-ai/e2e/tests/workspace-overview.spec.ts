/**
 * The home page over the evidence pack's invented merger: a mapping whose
 * approval lapsed, a blocking decision awaiting its answer, and a drift
 * comparison, each made through the API by two people, then read off the page
 * in a browser at full width and at 375 px.
 *
 * It runs last (the specs run in name order) and clears the workspace's models
 * and mappings first, so the page shows this story and no other spec's.
 */

import { readFileSync } from 'node:fs';
import path from 'node:path';

import type { Page } from '@playwright/test';

import { SHOTS, expectAccessible, tooWide } from './accessibility';
import { SCHEMAS, api, importModel } from './appliance';
import { expect, test } from './network';
import { required, signIn } from './signIn';

const APPROVER = required('E2E_APPROVER_EMAIL');
const QUESTION = 'What identifies a member after the merger?';
const ANSWER = 'member_no, as Example Legacy CU issued it: it is unique and never reused.';
const MAPPING = 'Example Legacy CU to Example Core CU';

/** Target table and column, and the source it comes from; without one, it is explicitly unmapped. */
const ENTRIES: readonly [string, string, string?, ...string[]][] = [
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

const schema = (file: string) => readFileSync(path.join(SCHEMAS, file), 'utf8');

async function clear(owner: Page) {
  for (const { document_id } of await api<{ document_id: string }[]>(owner, 'GET', '/workspaces/{ws}/mappings')) {
    await api(owner, 'DELETE', `/mappings/${document_id}`);
  }
  for (const { model_id } of (await api<{ models: { model_id: string }[] }>(owner, 'GET', '/workspaces/{ws}/overview')).models) {
    await api(owner, 'DELETE', `/model/${model_id}`);
  }
}

/** The merger as far as it has got: the ids of the target model, the mapping and the decision. */
async function merger(owner: Page, approver: Page) {
  const legacy = await importModel(owner, 'Example Legacy CU (invented)', schema('example_legacy_cu.sql'), {
    name: 'example_legacy_cu.sql' });
  const core = await importModel(owner, 'Example Core CU (invented)', schema('example_core_cu.sql'), {
    name: 'example_core_cu.sql', dialect: 'tsql' });

  const { document } = await api<{ document: { document_id: string } }>(owner, 'POST', `/model/${core}/mappings`, {
    data: { source_model_id: legacy, title: MAPPING, source_system: 'Example Legacy CU', target_system: 'Example Core CU' } });
  for (const [entity, column, source, ...columns] of ENTRIES) {
    await api(owner, 'POST', `/mappings/${document.document_id}/entries`, {
      data: {
        target: { entity, column },
        kind: source ? 'mapped' : 'not_yet_mapped',
        sources: columns.map((c) => ({ entity: source, column: c })),
        fields: !source
          ? { rule_description: 'Example Legacy CU does not record consent. It must be collected.' }
          : columns.length > 1 ? { rule_description: 'First name, one space, last name.' } : {},
      },
    });
  }
  await api(approver, 'POST', `/mappings/${document.document_id}/approve`, { data: {} });
  await api(approver, 'POST', `/model/${legacy}/approve`);

  // The change that the approval did not cover.
  const model = await api<{ entities: { entity_name: string; columns: { name: string; data_type: string; source_data_type: string }[] }[]; relationships: object[] }>(
    owner, 'GET', `/model/${core}`);
  const balance = model.entities.find((e) => e.entity_name === 'ShareAccount')!
    .columns.find((c) => c.name === 'CurrentBalance')!;
  const was = balance.data_type;
  balance.data_type = was.replace('12', '14');
  balance.source_data_type = balance.source_data_type.replace('12', '14'); // The type as declared.
  expect(balance.data_type, 'fixture sanity: the change is a change').not.toBe(was);
  await api(owner, 'PUT', `/model/${core}/graph`, {
    data: { entities: model.entities, relationships: model.relationships } });
  // The deployed schema has that change already, and three of its own.
  await api(owner, 'POST', `/model/${core}/drift`, { multipart: { dialect: 'tsql', format: 'json', file: {
    name: 'example_core_cu_deployed.sql', mimeType: 'application/sql',
    buffer: Buffer.from(schema('example_core_cu_deployed.sql')) } } });

  const { decision_id } = await api<{ decision_id: string }>(owner, 'POST', '/workspaces/{ws}/decisions', {
    data: { question: QUESTION, blocking: true,
      elements: [{ model_id: core, entity_name: 'Member', column_name: 'MemberNumber' }] } });
  await api(owner, 'POST', `/decisions/${decision_id}/proposals`, { data: { hypothesis: ANSWER } });
  await api(owner, 'POST', `/decisions/${decision_id}/evidence`, {
    data: { kind: 'document', ref_text: 'Example Legacy CU’s schema: member_no is the primary key of member.' } });
  return { core, mapping: document.document_id, decision: decision_id };
}

test('the home page says what stands between the merger and a final export', async ({ page: owner, browser, baseURL }) => {
  await signIn(owner);
  await owner.goto('/settings/members');
  await owner.getByLabel(`Role of ${APPROVER}`).selectOption('APPROVER');
  await expect(owner.getByLabel(`Role of ${APPROVER}`)).toBeEnabled();
  const theirs = await browser.newContext({ baseURL });
  const approver = await theirs.newPage();
  await signIn(approver, APPROVER);
  await expect(approver.getByRole('group', { name: 'Active workspace' })).toContainText('APPROVER');
  await clear(owner);
  // Nothing yet: said, not an empty box.
  await owner.goto('/');
  await expect(owner.getByRole('region', { name: 'Needs attention' })).toContainText('Nothing needs attention');
  const { core, mapping, decision } = await merger(owner, approver);
  await theirs.close();

  await owner.goto('/');
  const main = owner.getByRole('main');
  await expect(main).toContainText('Workspace overview · example data');

  await test.step('three cards, each with its reason and the way to its record', async () => {
    const cards = owner.getByRole('list', { name: 'Needs attention' }).getByRole('listitem');
    await expect(cards).toHaveCount(3);
    const lapsed = cards.filter({ hasText: MAPPING });
    await expect(lapsed).toContainText('ShareAccount.CurrentBalance changed type');
    await expect(lapsed).toContainText('The approval covered the old schema');
    const open = cards.filter({ hasText: QUESTION });
    await expect(open).toContainText(`Proposed: ${ANSWER}`);
    await expect(open).toContainText('Evidence cited: 1');
    await expect(open).toContainText('sign-off by someone who did not shape it');
    const drift = cards.filter({ hasText: 'drift found' });
    await expect(drift).toContainText('1 breaking, 1 non-breaking, 1 informational');
    for (const [card, name, href] of [
      [lapsed, 'Review the change', `/mappings/${mapping}`],
      [open, 'Open the decision', `/decisions/${decision}`],
      [drift, 'Read the drift report', `/drift?model=${core}`],
    ] as const) {
      await expect(card.getByRole('link')).toHaveText(name);
      await expect(card.getByRole('link')).toHaveAttribute('href', href);
    }
  });

  await test.step('five steps with their live counts, and each model’s label with its reason', async () => {
    const steps = owner.getByRole('region', { name: 'The governance workflow' }).getByRole('listitem');
    await expect(steps).toHaveCount(5);
    for (const [i, count] of [
      '2 of 2 imported models reconciled', /1 open, \d+ settled/, /18 target columns: .*1 explicitly unmapped, .*0 silent/,
      '0 approved, 1 lapsed, 0 draft', '1 final, 1 draft',
    ].entries()) {
      await expect(steps.nth(i)).toContainText(count);
    }
    const rows = owner.getByRole('region', { name: 'Models' }).getByRole('row');
    await expect(rows.filter({ hasText: 'Example Legacy CU' })).toContainText(/reconciled, 3 tables.*Final/);
    await expect(rows.filter({ hasText: 'Example Core CU' })).toContainText(/reconciled, 3 tables.*Draft.*open decisions 1/);
  });

  await expectAccessible(owner, 'home');

  await test.step('on a phone: the menu closed until asked for, the steps stacked, the table in its box', async () => {
    await owner.setViewportSize({ width: 375, height: 812 });
    const box = owner.getByRole('group', { name: 'Models table' });
    expect(await box.evaluate((el) => el.scrollWidth > el.clientWidth), 'the table is wider than its box').toBe(true);
    const lefts = await owner.getByRole('region', { name: 'The governance workflow' }).getByRole('listitem')
      .evaluateAll((items) => items.map((li) => Math.round(li.getBoundingClientRect().left)));
    expect(new Set(lefts).size, 'one column of steps').toBe(1);

    const pages = owner.getByRole('navigation', { name: 'Pages' });
    await expect(pages).toBeHidden();
    await owner.getByRole('button', { name: 'Menu' }).click();
    await expect(pages).toBeVisible();
    expect(await tooWide(owner)).toEqual([]);
    await owner.screenshot({ path: path.join(SHOTS, 'home-menu-375.png'), fullPage: true });
    await pages.getByRole('link', { name: 'Models' }).click();
    await owner.waitForURL(/\/models$/);
    await expect(pages).toBeHidden();
    await owner.setViewportSize({ width: 1600, height: 1000 });
  });

  await test.step('the drift card opens its model’s latest counts', async () => {
    await owner.goto('/');
    await owner.getByRole('link', { name: /^Read the drift report/ }).click();
    await expect(owner.getByLabel('Model', { exact: true })).toHaveValue(core);
    await expect(owner.getByRole('region', { name: 'Latest comparison' })).toContainText(
      '1 breaking, 1 non-breaking, 1 informational');
  });

  await test.step('the footer’s documents are served by the appliance', async () => {
    for (const [link, heading] of [['Proof Log', /Proof Log/], ['Security FAQ', /Security/]] as const) {
      await owner.goto('/');
      await owner.locator('footer').getByRole('link', { name: link }).click();
      await expect(owner.getByRole('article').getByRole('heading', { level: 1 })).toContainText(heading);
    }
    await expectAccessible(owner, 'docs-security-faq');
  });
});
