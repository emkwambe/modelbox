/**
 * The demonstration, filmed: import, decision, mapping, approval, lapse and
 * export, on the evidence pack's invented credit unions, with AI switched off.
 *
 * Every step is checked before its caption says it happened, so a film exists
 * only if the demonstration held. What has no control on screen, a column's
 * type, changes through the API, and so do the mapping entries after the first
 * three; the captions say so.
 */

import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

import { expect, test } from '@playwright/test';

import { SCHEMAS } from '../tests/appliance';
import {
  ANSWER, CORE, ENTRIES, LEGACY, MAPPING, NAME_RULE, NO_CONSENT, QUESTION, addEntry, widenBalance,
} from '../tests/merger';
import { Requests } from '../tests/network';
import { required } from '../tests/signIn';
import { Film } from './film';

const OUT = required('DEMO_OUT');
const PACE = Number(process.env.DEMO_PACE ?? '1');
const SIZE = { width: 1600, height: 900 };
const PEOPLE = {
  modeler: { email: required('DEMO_MODELER_EMAIL'), password: required('DEMO_MODELER_PASSWORD') },
  approver: { email: required('DEMO_APPROVER_EMAIL'), password: required('DEMO_APPROVER_PASSWORD') },
};
const EVIDENCE = 'Example Legacy CU’s schema: member_no is the primary key of member.';

test('the merger, filmed', async ({ browser, baseURL }) => {
  const context = await browser.newContext({
    baseURL, viewport: SIZE, acceptDownloads: true,
    recordVideo: { dir: mkdtempSync(path.join(tmpdir(), 'demo-')), size: SIZE },
  });
  const requests = new Requests(context);
  const page = await context.newPage();
  page.on('dialog', (dialog) => void (dialog.type() === 'beforeunload' ? dialog.accept() : dialog.dismiss()));
  const film = new Film(page, OUT, PACE);
  const main = page.getByRole('main');

  /** Sign whoever is there out, and ``person`` in, on the page they are on. */
  async function become(person: keyof typeof PEOPLE) {
    const out = page.getByRole('button', { name: 'Sign out' });
    if (await out.count()) await film.click(out);
    await film.click(main.getByRole('button', { name: 'Sign in' }));
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('Email').fill(PEOPLE[person].email);
    await dialog.getByLabel('Password').fill(PEOPLE[person].password);
    await film.click(dialog.locator('form').getByRole('button', { name: 'Sign in' }));
    await expect(dialog).toBeHidden();
    await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();
  }

  async function importFile(file: string, dialect: string, title: string) {
    await film.go('/import');
    await film.pick(page.getByLabel('Dialect of the file'), dialect);
    await film.type(page.getByLabel('Model title'), title);
    await page.getByLabel('DDL file').setInputFiles(path.join(SCHEMAS, file));
    await film.click(page.getByRole('button', { name: 'Import', exact: true }));
    const result = page.getByRole('region', { name: 'Import result' });
    await expect(result.getByRole('heading', { level: 2 })).toHaveText(title, { timeout: 120_000 });
    await film.look(result, 'start');
    return result;
  }

  await test.step('opening', async () => {
    await film.go('/import');
    await expect(main.getByRole('button', { name: 'Sign in' })).toBeVisible();
    await film.card('One credit union merges into another',
      'From a schema export to an approved mapping, in ModelBox.',
      'Both credit unions, their schemas and the two people are invented.',
      'AI assistance is switched off for the whole recording.');
    await become('modeler');
  });

  await test.step('import', async () => {
    await film.card('1. Import', 'What does each system actually contain?');
    let result = await importFile('example_legacy_cu.sql', 'postgres', LEGACY);
    await expect(result).toContainText('Reconciled: 3 tables');
    await film.say('The credit union being merged in: a PostgreSQL export. ModelBox counts the tables, columns, keys and '
      + 'constraints in the file, and compares them with what it imported. Every count matches.');
    await film.still();

    result = await importFile('example_core_cu.sql', 'tsql', CORE);
    await expect(result).toContainText('Reconciled: 3 tables');
    await film.say('The continuing credit union’s target: a SQL Server export, reconciled in the same way.');
    await film.still();

    result = await importFile('example_legacy_cu_unreadable.sql', 'postgres', 'An extract with one broken statement (invented)');
    await expect(result).toContainText('Unreconciled');
    await expect(result).toContainText(/Statement \d+ \(line \d+\)/);
    await film.say('When a statement cannot be read, the import says so. It is marked unreconciled, and the statement is '
      + 'named by its line.');
    await film.still();
  });

  await test.step('decision', async () => {
    await film.card('2. Decision', 'Who decided what identifies a member, and on what evidence?');
    await film.go('/decisions');
    await film.click(page.getByRole('link', { name: 'Open a decision' }));
    await film.say('A question, and the column it governs. It is blocking: until it is settled, every export of the '
      + 'target model is labelled a draft.');
    await film.type(page.getByRole('textbox', { name: /^Question/ }), QUESTION);
    const governs = page.getByRole('group', { name: 'Governs 1' });
    await film.pick(governs.getByLabel('Model'), { label: CORE });
    await film.pick(governs.getByLabel('Table'), 'Member');
    await film.pick(governs.getByLabel('Column'), 'MemberNumber');
    await page.getByLabel('Blocking').check();
    await film.click(page.getByRole('button', { name: 'Open the decision' }));
    await page.waitForURL(/\/decisions\/[0-9a-f-]{36}$/);
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(QUESTION);

    const act = (name: string) => page.getByRole('region', { name, exact: true });
    const history = page.getByRole('region', { name: 'History' });
    await film.say('One person proposes an answer, cites the evidence, names the domain owner and decides.');
    await film.type(act('Propose an answer').getByLabel('Your answer'), ANSWER);
    await film.click(act('Propose an answer').getByRole('button', { name: 'Propose', exact: true }));
    await expect(history).toContainText('Event 2 of 2');
    await film.type(act('Cite evidence').getByLabel('Evidence', { exact: true }), EVIDENCE);
    await film.click(act('Cite evidence').getByRole('button', { name: 'Cite', exact: true }));
    await expect(history).toContainText('Event 3 of 3');
    await film.type(act('Name the domain owner').getByLabel('Domain owner'), 'Member Services');
    await film.click(act('Name the domain owner').getByRole('button', { name: 'Save domain owner' }));
    await expect(history).toContainText('Event 4 of 4');
    await film.click(act('Decide').getByRole('button', { name: 'Record my decision' }));
    await expect(history).toContainText('Event 5 of 5');

    const signOff = act('Sign off');
    await expect(signOff).toContainText('Not available: you cannot settle a decision you shaped');
    await expect(signOff.getByRole('button')).toHaveCount(0);
    await film.look(signOff);
    await film.say('Whoever shaped a blocking decision is not offered its sign-off, not even the workspace’s owner.');
    await film.still();

    await film.say('So a second person signs in: an approver.');
    await become('approver');
    await film.click(act('Sign off').getByRole('button', { name: 'Sign off', exact: true }));
    await expect(history.getByRole('listitem')).toHaveCount(6);
    await expect(history.getByRole('listitem').last()).toContainText('Signed off');
    await film.look(history.getByRole('listitem').last());
    await film.say('Signed off. The history keeps every event in order: who, what and when. ModelBox adds to it and '
      + 'does not rewrite it.');
    await film.still();
  });

  let mapping = '';
  let core = '';
  await test.step('mapping', async () => {
    await film.card('3. Mapping', 'Is every target column accounted for?');
    await film.go('/import');
    await become('modeler');
    await film.go('/models');
    await film.click(main.getByRole('link', { name: CORE }).or(main.getByRole('button', { name: CORE })).first());
    await page.waitForURL(/\/canvas\/[0-9a-f-]{36}$/);
    core = new URL(page.url()).pathname.split('/').pop()!;
    // An imported model is laid out when it first opens. Until the layout is
    // saved, leaving the canvas asks first.
    await expect(page.getByText('unsaved changes')).toBeVisible();
    await film.click(page.getByRole('button', { name: 'Save', exact: true }));
    await expect(page.getByText('unsaved changes')).toHaveCount(0);
    await film.click(page.getByRole('button', { name: 'Mapping', exact: true }));
    const panel = page.getByRole('region', { name: 'Source-to-target mapping' });
    await film.pick(panel.getByLabel('Source model'), { label: LEGACY });
    await film.type(panel.getByLabel('Mapping title'), MAPPING);
    await film.click(panel.getByRole('button', { name: 'New mapping' }));
    const counts = panel.getByText(/target columns mapped/);
    await expect(counts).toContainText('0 of 18 target columns mapped, 0 explicitly unmapped, 18 silent');
    await film.say('Eighteen target columns. A column nobody has accounted for is counted as silent, so it cannot be '
      + 'forgotten quietly.');

    const entry = (column: string) => panel.getByLabel(`Entry for ${column}`);
    await film.pick(entry('Member.MemberNumber').getByLabel('Source columns for Member.MemberNumber'), 'member.member_no');
    await film.click(entry('Member.MemberNumber').getByRole('button', { name: 'Save entry' }));
    await expect(counts).toContainText('1 of 18');
    await film.pick(entry('Member.FullName').getByLabel('Source columns for Member.FullName'),
      ['member.first_name', 'member.last_name']);
    await film.type(entry('Member.FullName').getByLabel('Rule for Member.FullName'), NAME_RULE);
    await film.click(entry('Member.FullName').getByRole('button', { name: 'Save entry' }));
    await expect(counts).toContainText('2 of 18');
    await film.say('One column can take several sources, with the rule in plain language. The rule is recorded, not run.');
    await film.pick(entry('Member.EStatementConsent').getByLabel('Kind for Member.EStatementConsent'), 'not_yet_mapped');
    await film.type(entry('Member.EStatementConsent').getByLabel('Rule for Member.EStatementConsent'), NO_CONSENT);
    await film.click(entry('Member.EStatementConsent').getByRole('button', { name: 'Save entry' }));
    await expect(counts).toContainText('2 of 18 target columns mapped, 1 explicitly unmapped, 15 silent');
    await film.say('The old system never recorded consent to electronic statements. That is written down as explicitly '
      + 'unmapped, with the reason.');
    await film.still();

    await film.click(panel.getByRole('link', { name: 'Open on its own page' }));
    await page.waitForURL(/\/mappings\/[0-9a-f-]{36}$/);
    mapping = new URL(page.url()).pathname;
    const done = ['Member.MemberNumber', 'Member.FullName', 'Member.EStatementConsent'];
    for (const one of ENTRIES.filter(([entity, column]) => !done.includes(`${entity}.${column}`))) {
      await addEntry(page, mapping.split('/').pop()!, one);
    }
    await film.go(mapping);
    await expect(counts).toContainText('17 of 18 target columns mapped, 1 explicitly unmapped, 0 silent');
    await film.say('To save time, the other fifteen were entered through the API. Seventeen mapped, one explicitly '
      + 'unmapped, none silent.');
    await film.still();
  });

  const approval = page.getByRole('region', { name: 'Approval' });
  await test.step('approval', async () => {
    await film.card('4. Approval', 'Who approved this mapping?');
    await film.go(mapping);
    await expect(approval).toContainText('Not available: you cannot approve a mapping document you shaped');
    await film.say('Whoever wrote the mapping cannot approve it. The approver signs in again.');
    await film.still();
    await become('approver');
    await film.click(approval.getByRole('button', { name: 'Approve this mapping', exact: true }));
    await expect(approval).toContainText(`Approved by ${PEOPLE.approver.email} on `);
    await film.say('Approved. The approval covers the mapping, and the schema of both models as they are now.');
    await film.still();
  });

  await test.step('lapse', async () => {
    await film.card('5. Lapse', 'Is it still right after a table changes?',
      'Someone now widens one column of the target, ShareAccount.CurrentBalance, from 12 digits to 14.',
      'ModelBox has no control on screen for a column’s type, so this change goes through the API.');
    await become('modeler');
    await widenBalance(page, core);
    await film.go(mapping);
    const banner = main.getByText(/^Returned to draft on /);
    await expect(banner).toContainText('ShareAccount.CurrentBalance changed type');
    await expect(approval).toContainText(`the change was made by ${PEOPLE.modeler.email}`);
    await film.say('The approval no longer holds. The banner names the column, what changed, the date and who changed it. '
      + 'Nobody had to remember to look.');
    await film.still();
    await film.click(main.getByRole('link', { name: 'See the change to ShareAccount.CurrentBalance' }));
    await page.waitForURL(new RegExp(`/canvas/${core}\\?table=ShareAccount&column=CurrentBalance$`));
    await expect(page.locator('.react-flow__node[data-id="ShareAccount"]')).toContainText('14');
    await film.say('And it links to the column that changed.');
    await film.still();
  });

  await test.step('export', async () => {
    await film.card('6. Export', 'Is this file final, or a draft?');
    await film.go(mapping);
    const panel = page.getByRole('region', { name: 'Source-to-target mapping' });
    await film.say('The mapping’s export carries its standing inside the file.');
    await film.pick(panel.getByLabel('Export format'), 'markdown');
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      film.click(panel.getByRole('button', { name: 'Export', exact: true })),
    ]);
    const text = readFileSync(await download.path(), 'utf8');
    expect(text).toContain('approval lapsed (target model schema changed)');
    await film.file(download.suggestedFilename(), text, 6); // What it says about itself; its table follows.

    await film.go(`/canvas/${core}`);
    await film.click(page.getByRole('button', { name: 'Export artifacts' }));
    await page.getByLabel('Artifact format').selectOption('ddl');
    await page.getByLabel('SQL dialect').selectOption('postgres');
    await film.click(page.getByRole('button', { name: 'Generate', exact: true }));
    await expect(page.getByRole('status', { name: 'Export approval' })).toContainText('draft: not approved at version',
      { timeout: 120_000 });
    await expect(page.locator('.monaco-editor .view-lines')).toContainText('draft'); // In the file itself.
    await film.say('The target model’s own DDL says the same: a draft, and why. It reads final only when the model is '
      + 'approved at its current version and no blocking decision about it is open.');
    await film.still();
  });

  await test.step('what left', async () => {
    await film.card('What was sent to an AI provider?');
    await film.go('/settings/egress');
    await expect(main).toContainText('0 events');
    await film.say('The egress ledger records prompts sent to AI providers. For this whole recording it is empty.');
    await film.still();
    await film.card('What this did not show',
      'The schemas are small and invented. This is not a test on a real core system.',
      'The mapping’s rules are recorded, not run against data.',
      'Separation of duties compares people by account; model sign-off is not subject to it; and a recorded '
        + 'single-operator exception exists.',
      'The ledger covers AI providers, not every network connection.');
  });

  film.writeCaptions();
  expect(requests.outside(baseURL!), 'requests to a host other than the appliance').toEqual([]);
  const video = page.video()!;
  await context.close();
  await video.saveAs(path.join(OUT, 'demonstration.webm'));
});
