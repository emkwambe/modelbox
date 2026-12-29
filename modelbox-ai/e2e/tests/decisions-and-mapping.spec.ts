/**
 * What a reviewer must see, end to end in a real browser: a decision from its
 * question to its sign-off by a second person, and a mapping approved, lapsed
 * by a change to a model, and traced to that change (Sprint 11 Step 4a).
 *
 * Two people, each with their own browser session: the owner, who shapes the
 * decision and the mapping, and an approver who did not. Every page they pass
 * through, the home page included (Step 4b), is checked and photographed at
 * full width and at 375 px (`accessibility.ts`), and the checks are shown to
 * find what they look for.
 *
 * The API is used for what has no screen, changing a column's type, and to
 * import the two models (`journey.spec.ts` imports through the page).
 */

import { readFileSync } from 'node:fs';
import path from 'node:path';

import type { Page } from '@playwright/test';

import { brokenHeadings, focusProblems, lowContrast, tooWide, unnamedOrUnreal } from './accessibility';
import { Requests, expect, test } from './network';
import { required, signIn } from './signIn';

const SHOTS = path.resolve(__dirname, '..', 'screens');
const APPROVER = required('E2E_APPROVER_EMAIL');
const OWNER = required('E2E_EMAIL');

const SOURCE = 'CREATE TABLE src_orders (order_id INT PRIMARY KEY, amount NUMERIC(10,2));';
const TARGET = 'CREATE TABLE orders (order_id INT PRIMARY KEY, total NUMERIC(10,2));';
const DEPLOYED = 'CREATE TABLE orders (order_id INT PRIMARY KEY, total NUMERIC(12,2));';
const QUESTION = 'Does an order total include tax?';
const EXCEPTION = 'not an independent sign-off';

/** Call the API as whoever is signed in on ``page``. */
async function api<T>(page: Page, method: string, url: string, body: object = {}): Promise<T> {
  const session = await page.evaluate(() => JSON.parse(localStorage.getItem('modelbox-auth')!).state);
  const response = await page.request.fetch(`/api/v1${url.replace('{ws}', session.activeWorkspaceId)}`, {
    method,
    headers: { Authorization: `Bearer ${session.token}` },
    ...body,
  });
  expect(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`).toBe(true);
  return (await response.json()) as T;
}

async function importModel(page: Page, title: string, ddl: string): Promise<string> {
  const made = await api<{ model_id: string }>(page, 'POST', '/import/ddl?workspace_id={ws}', {
    multipart: { title, dialect: 'postgres', file: { name: 'model.sql', mimeType: 'application/sql', buffer: Buffer.from(ddl) } },
  });
  return made.model_id;
}

/** Open a blocking question about `orders.total` of the warehouse, from the list, and return its page. */
async function openDecision(page: Page, question: string, shot?: string): Promise<string> {
  await page.goto('/decisions');
  await page.getByRole('link', { name: 'Open a decision' }).click();
  await page.getByRole('textbox', { name: /^Question/ }).fill(question);
  const governs = page.getByRole('group', { name: 'Governs 1' });
  await governs.getByLabel('Model').selectOption({ label: 'Warehouse' });
  await governs.getByLabel('Table').selectOption('orders');
  await governs.getByLabel('Column').selectOption('total');
  await page.getByLabel('Blocking').check();
  if (shot) await expectAccessible(page, shot);
  await page.getByRole('button', { name: 'Open the decision' }).click();
  await page.waitForURL(/\/decisions\/[0-9a-f-]{36}$/);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(question);
  return new URL(page.url()).pathname;
}

/**
 * The canvas at both widths. Its drawing is wider than the screen by design,
 * so what is held to the screen is the validation bar and the open findings.
 */
async function photographCanvas(page: Page, shot: string, findings: boolean) {
  for (const [width, height, suffix] of [[1600, 1000, ''], [375, 812, '-375']] as const) {
    await page.setViewportSize({ width, height });
    if (findings) {
      const cut = await page.getByRole('region', { name: 'Validation' }).evaluate((bar) =>
        [bar, ...bar.querySelectorAll('strong, button, li')]
          .filter((el) => {
            const box = el.getBoundingClientRect();
            return box.left < -0.5 || box.right > window.innerWidth + 0.5 || el.scrollWidth > el.clientWidth + 1;
          })
          .map((el) => el.textContent));
      expect(cut, `cut off at ${width} px`).toEqual([]);
      await expect(page.getByRole('region', { name: 'Validation' })).toBeInViewport({ ratio: 1 });
    }
    await page.screenshot({ path: path.join(SHOTS, `${shot}${suffix}.png`) });
  }
  await page.setViewportSize({ width: 1600, height: 1000 });
}

async function saved(page: Page, button: string): Promise<{ name: string; text: string }> {
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('button', { name: button, exact: true }).click(),
  ]);
  return { name: file.suggestedFilename(), text: readFileSync(await file.path(), 'utf8') };
}

/** The basics on this page at full width, then at 375 px, with a screenshot of each. */
async function expectAccessible(page: Page, shot: string) {
  for (const [width, height, suffix] of [[1600, 1000, ''], [375, 812, '-375']] as const) {
    await page.setViewportSize({ width, height });
    expect(await tooWide(page), `wider than the screen at ${width} px`).toEqual([]);
    expect(await brokenHeadings(page), `table headings at ${width} px`).toEqual([]);
    expect(await lowContrast(page), `below 4.5:1 at ${width} px`).toEqual([]);
    expect(await unnamedOrUnreal(page), `controls at ${width} px`).toEqual([]);
    expect(await focusProblems(page), `keyboard focus at ${width} px`).toEqual([]);
    await page.evaluate(() => {
      (document.activeElement as HTMLElement | null)?.blur();
      window.scrollTo(0, 0);
      document.querySelectorAll('main *').forEach((el) => el.scrollTo(0, 0));
    });
    await page.screenshot({ path: path.join(SHOTS, `${shot}${suffix}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1600, height: 1000 });
}

/** Propose, cite, name the owner and decide, each through its own control. */
async function shape(page: Page, answer: string) {
  const act = (name: string) => page.getByRole('region', { name, exact: true });
  await act('Propose an answer').getByLabel('Your answer').fill(answer);
  await act('Propose an answer').getByRole('button', { name: 'Propose', exact: true }).click();
  await expect(page.getByRole('region', { name: 'History' })).toContainText('Event 2 of 2');
  await act('Cite evidence').getByLabel('Evidence', { exact: true }).fill('Order policy, section 2');
  await act('Cite evidence').getByRole('button', { name: 'Cite', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Evidence cited' })).toContainText('Order policy, section 2');
  await act('Name the domain owner').getByLabel('Domain owner').fill('Finance');
  await act('Name the domain owner').getByRole('button', { name: 'Save domain owner' }).click();
  await expect(page.getByText('Domain owner: Finance · opened')).toBeVisible();
  await act('Decide').getByRole('button', { name: 'Record my decision' }).click();
  await expect(page.getByRole('region', { name: 'History' })).toContainText('Event 5 of 5');
}

test('a decision signed off by a second person, and a mapping approved, lapsed and traced', async ({
  page: owner,
  browser,
  baseURL,
}) => {
  await signIn(owner);
  const theirs = await browser.newContext({ baseURL, viewport: { width: 1600, height: 1000 }, acceptDownloads: true });
  const requests = new Requests(theirs);
  const approver = await theirs.newPage();
  let source = '';
  let target = '';
  let mapping = '';

  await test.step('the owner adds an approver, who signs in', async () => {
    await owner.goto('/settings/members');
    await owner.getByLabel('Email of the user to add').fill(APPROVER);
    await owner.getByLabel('Role for the new member').selectOption('APPROVER');
    await owner.getByRole('button', { name: 'Add member' }).click();
    await expect(owner.getByLabel(`Role of ${APPROVER}`)).toHaveValue('APPROVER');
    await signIn(approver, APPROVER);
    await expect(approver.getByLabel('Active workspace')).toContainText('APPROVER');
    source = await importModel(owner, 'Shop', SOURCE);
    target = await importModel(owner, 'Warehouse', TARGET);
  });

  await test.step('the owner answers the question and is not offered its sign-off', async () => {
    await openDecision(owner, QUESTION, 'decisions-new');
    await owner.goto('/decisions');
    await expect(owner.getByRole('button', { name: 'Blocking (1)' })).toBeVisible();
    await owner.getByRole('link', { name: QUESTION }).click();
    await expect(owner.getByRole('heading', { level: 1 })).toHaveText(QUESTION);
    await shape(owner, 'Yes: every total is gross');
    const signOff = owner.getByRole('region', { name: 'Sign off', exact: true });
    await expect(signOff).toContainText('Not available: you cannot settle a decision you shaped');
    await expect(signOff.getByRole('button')).toHaveCount(0);
  });

  await test.step('the approver takes the agenda, signs off, and the decision leaves it', async () => {
    await approver.goto('/decisions');
    await approver.getByRole('button', { name: 'Blocking (1)' }).click();
    const agenda = await saved(approver, 'Workshop agenda');
    expect(agenda.name).toMatch(/^agenda-.*\.md$/);
    expect(agenda.text).toContain('Does an order total include tax');

    await approver.getByRole('link', { name: QUESTION }).click();
    await approver.getByRole('button', { name: 'Sign off', exact: true }).click();
    const history = approver.getByRole('region', { name: 'History' });
    await expect(history.getByRole('listitem')).toHaveCount(6);
    await expect(history.getByRole('listitem').last()).toContainText(`Signed off${APPROVER}`);
    await expect(approver.locator('.mb-badge', { hasText: /^signed off$/ })).toBeVisible();
    await expect(approver.getByText(EXCEPTION, { exact: true })).toHaveCount(0);
    const limits = approver.getByRole('region', { name: 'Separation of duties' });
    await expect(limits.getByRole('listitem')).toHaveCount(3);
    await expectAccessible(approver, 'decision');

    await approver.goto('/decisions');
    await approver.getByRole('button', { name: 'Settled (1)' }).click();
    await expect(approver.getByRole('link', { name: QUESTION })).toBeVisible();
    await expect(approver.getByRole('button', { name: 'Open (0)' })).toBeVisible();
    expect((await saved(approver, 'Workshop agenda')).text).not.toContain('Does an order total include tax');
    expect((await saved(approver, 'Export decisions')).text).toContain('Does an order total include tax');
    await expectAccessible(approver, 'decisions');
  });

  await test.step('the governed column opens on the canvas', async () => {
    await approver.getByRole('link', { name: QUESTION }).click();
    await approver.getByRole('link', { name: 'orders.total' }).click();
    await approver.waitForURL(/\/canvas\/[0-9a-f-]{36}\?table=orders&column=total$/);
    await expect(approver.locator('code', { hasText: 'orders.total' })).toBeVisible();
  });

  await test.step('the owner maps every column, the counts following, and cannot approve it', async () => {
    await owner.goto(`/canvas/${target}`);
    await owner.getByRole('button', { name: 'Mapping', exact: true }).click();
    const panel = owner.getByRole('region', { name: 'Source-to-target mapping' });
    await panel.getByLabel('Source model').selectOption({ label: 'Shop' });
    await panel.getByLabel('Mapping title').fill('Shop to warehouse');
    await panel.getByRole('button', { name: 'New mapping' }).click();
    const counts = panel.getByText(/target columns mapped/);
    await expect(counts).toContainText('0 of 2 target columns mapped, 0 explicitly unmapped, 2 silent');
    for (const [to, from, done] of [['order_id', 'order_id', 1], ['total', 'amount', 2]] as const) {
      const entry = panel.getByLabel(`Entry for orders.${to}`);
      await entry.getByLabel(`Source columns for orders.${to}`).selectOption(`src_orders.${from}`);
      await entry.getByRole('button', { name: 'Save entry' }).click();
      await expect(counts).toContainText(`${done} of 2 target columns mapped, 0 explicitly unmapped, ${2 - done} silent`);
    }
    const approval = panel.getByRole('region', { name: 'Approval' });
    await expect(approval).toContainText('Not available: you cannot approve a mapping document you shaped');
    await expect(approval.getByRole('button')).toHaveCount(0);
    await panel.getByRole('link', { name: 'Open on its own page' }).click();
    await owner.waitForURL(/\/mappings\/[0-9a-f-]{36}$/);
    mapping = new URL(owner.url()).pathname;
  });

  await test.step('the approver approves it on its own page', async () => {
    await approver.goto(mapping);
    await approver.getByRole('button', { name: 'Approve this mapping', exact: true }).click();
    await expect(approver.getByRole('region', { name: 'Approval' })).toContainText(`Approved by ${APPROVER} on `);
  });

  await test.step('a column type changes: the mapping is a draft again, and says why', async () => {
    const model = await api<{ entities: { columns: { name: string; data_type: string }[] }[]; relationships: object[] }>(
      owner, 'GET', `/model/${source}`);
    const amount = model.entities[0]!.columns.find((c) => c.name === 'amount')!;
    const was = amount.data_type;
    amount.data_type = 'INT';
    const before = new Date();
    await api(owner, 'PUT', `/model/${source}/graph`, {
      data: { entities: model.entities, relationships: model.relationships },
    });
    const days = [before, new Date()].map((d) =>
      d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }));

    await approver.reload();
    const banner = approver.getByText(/^Returned to draft on /);
    await expect(banner).toBeVisible();
    // Either side of midnight, whichever the save fell on.
    const text = await banner.textContent();
    expect(days.map((d) => `Returned to draft on ${d}: src_orders.amount changed type (${was} to INT).`)).toContain(text);
    await expect(approver.getByRole('region', { name: 'Approval' })).toContainText(`the change was made by ${OWNER}`);
    await expectAccessible(approver, 'mapping-lapsed');

    // The counts stay in view when the columns are scrolled to their end.
    await approver.setViewportSize({ width: 375, height: 812 });
    await approver.getByRole('list', { name: 'Target columns' }).getByRole('listitem').last().scrollIntoViewIfNeeded();
    await expect(approver.getByText(/^2 of 2 target columns mapped, 0 explicitly unmapped, 0 silent/)).toBeInViewport();
    await approver.setViewportSize({ width: 1600, height: 1000 });

    await approver.getByRole('link', { name: 'See the change to src_orders.amount' }).click();
    await approver.waitForURL(new RegExp(`/canvas/${source}\\?table=src_orders&column=amount$`));
    await expect(approver.locator('code', { hasText: 'src_orders.amount' })).toBeVisible();
    await expect(approver.locator('.react-flow__node[data-id="src_orders"]')).toContainText('INT');
  });

  await test.step('the lapsed mapping in its list, a deployed schema compared, and the audit trail', async () => {
    await owner.goto('/');
    await owner.getByRole('navigation', { name: 'Pages' }).getByRole('link', { name: 'Mappings' }).click();
    const listed = owner.getByRole('list', { name: 'Mappings' }).getByRole('listitem');
    await expect(listed).toHaveCount(1);
    await expect(listed).toContainText('Shop to warehouse');
    await expect(listed).toContainText('approval lapsed');
    // Which model; the mapping's own page names the column.
    await expect(listed).toContainText('Since the approval: source model schema changed.');
    await expectAccessible(owner, 'mappings');

    await owner.goto('/drift');
    await owner.getByLabel('Model', { exact: true }).selectOption({ label: 'Warehouse' });
    await owner.getByLabel('Deployed schema DDL file').setInputFiles({
      name: 'deployed.sql', mimeType: 'application/sql', buffer: Buffer.from(DEPLOYED) });
    await owner.getByLabel('Dialect of the file').selectOption('postgres');
    await owner.getByRole('button', { name: 'Compare' }).click();
    await expect(owner.getByLabel('Drift report result')).toContainText('orders.total');
    await expectAccessible(owner, 'drift');

    await owner.goto('/settings/audit');
    const events = owner.getByRole('list', { name: 'Audit events' });
    await expect(events).toContainText('member added');
    const trail = await saved(owner, 'Export the trail (JSON Lines)');
    expect(trail.text).toContain(source);
    await expect(events.getByRole('listitem').first()).toContainText('records exported');
    await expectAccessible(owner, 'audit');
  });

  await test.step('the canvas: the findings in their own bar, and a measure beside its type', async () => {
    await owner.goto(`/canvas/${target}`);
    const bar = owner.getByRole('region', { name: 'Validation' });
    await expect(bar).toContainText(/^Structure valid · \d+ findings?/);
    await bar.getByRole('button', { name: 'Show findings' }).click();
    await expect(bar.getByRole('list', { name: 'Findings' })).toContainText('orders');
    await photographCanvas(owner, 'canvas-findings', true);

    // A reference model, for a table with measures.
    await owner.goto('/');
    await owner.getByRole('button', { name: 'Explore the requirements library' }).click();
    await owner.getByLabel('Search templates').fill('Subscription Analytics');
    await owner.getByRole('button', { name: 'Load canvas →' }).click();
    await owner.waitForURL(/\/canvas$/);
    const measure = owner.locator('.react-flow__node li', { hasText: 'Σ SUM' }).first();
    await expect(measure).toContainText(/DECIMAL|NUMERIC|NUMBER|INT/);
    await photographCanvas(owner, 'canvas-measures', false);
  });

  await test.step('with nobody else eligible, the owner settles both under a recorded exception', async () => {
    await owner.goto('/settings/members');
    await owner.getByLabel(`Role of ${APPROVER}`).selectOption('MEMBER');
    await expect(owner.getByLabel(`Role of ${APPROVER}`)).toBeEnabled();
    const currency = 'Which currency is a total in?';
    const second = await openDecision(owner, currency);

    // Both wait for somebody, and the home page says so.
    await owner.goto('/');
    const waiting = owner.getByRole('list', { name: 'Waiting' });
    await expect(waiting.getByRole('listitem')).toHaveCount(2);
    await expect(waiting).toContainText(`${currency}Blocking decision, no answer yet.`);
    await expect(waiting).toContainText('Shop to warehouseMapping approval lapsed: ');
    await expect(owner.getByRole('group', { name: 'AI provider' })).toContainText('No AI provider configured for synthesis.');
    await expect(owner.getByRole('region', { name: 'Models' })).toContainText('Warehouse');
    await expectAccessible(owner, 'home');

    await owner.goto(second);
    await shape(owner, 'The shop currency');
    for (const [url, button] of [[second, 'Sign off'], [mapping, 'Approve this mapping']] as const) {
      await owner.goto(url);
      const settle = owner.getByRole('button', { name: `${button} under the exception` });
      await expect(settle).toBeDisabled();
      await expect(owner.getByRole('button', { name: button, exact: true })).toHaveCount(0);
      await owner.getByLabel(`I understand this is ${EXCEPTION}.`).check();
      await settle.click();
      await expect(settle).toHaveCount(0);
      await expect(owner.getByText(EXCEPTION, { exact: true })).toBeVisible();
      await expect(owner.getByText('signed off', { exact: true })).toHaveCount(0);
    }
    // A member now: the page offers what the server would allow, and no more.
    await approver.goto(second);
    await expect(approver.getByRole('region', { name: 'Sign off', exact: true })).toContainText(
      'Not available: Action requires minimum role of APPROVER.');
  });

  await test.step('a viewer is told why, and given no form, no import and no provider test', async () => {
    await owner.goto('/settings/members');
    await owner.getByLabel(`Role of ${APPROVER}`).selectOption('VIEWER');
    await expect(owner.getByLabel(`Role of ${APPROVER}`)).toBeEnabled();
    const refusal = 'Not available: Action requires minimum role of MEMBER.';
    await approver.goto('/decisions/new');
    await expect(approver.getByRole('main')).toContainText(refusal);
    await expect(approver.getByRole('button', { name: 'Open the decision' })).toHaveCount(0);
    await approver.goto('/');
    await expect(approver.getByRole('main')).toContainText(`Import a schema export. ${refusal}`);
    await expect(approver.getByRole('link', { name: 'Import a schema export' })).toHaveCount(0);
  });

  await test.step('a configured provider is not called ready: the test asks the server', async () => {
    // This appliance has no provider. Only the health report is altered, to
    // show the control; the test itself is answered by the real route.
    await owner.route('**/api/health', async (route) => {
      const response = await route.fetch();
      const health = await response.json();
      health.providers.tasks.unstructured_doc_parsing.ready = true;
      await route.fulfill({ response, json: health });
    });
    await owner.goto('/');
    const provider = owner.getByRole('group', { name: 'AI provider' });
    await expect(provider).toContainText('Configured, not tested.');
    await provider.getByRole('button', { name: 'Test provider' }).click();
    await expect(provider).toContainText('The test was not sent.');
    await expect(provider).not.toContainText('answered the test');
    await expectAccessible(owner, 'home-provider-tested');
  });

  expect(requests.outside(baseURL!), 'the approver’s requests to a host other than the appliance').toEqual([]);
  await theirs.close();
});

test('negative controls: each accessibility check finds what it looks for', async ({ page }) => {
  await signIn(page);
  await page.goto('/decisions');
  await expect(page.getByRole('button', { name: /^All \(/ })).toBeVisible();
  for (const check of [lowContrast, unnamedOrUnreal, tooWide, brokenHeadings, focusProblems]) {
    expect(await check(page), `${check.name} on the page as it is`).toEqual([]);
  }
  await page.evaluate(() => {
    const bad = document.createElement('div');
    bad.innerHTML =
      '<p style="color:#94a3b8;background:#ffffff">pale</p>' +
      '<button type="button"></button><div role="button">pretend</div>' +
      '<table style="width:40px;overflow-wrap:anywhere"><tr><th>Paradigm</th></tr></table>' +
      '<div style="width:3000px">wide</div>' +
      '<div style="position:relative;right:3000px">off the left</div>' +
      '<button type="button" class="ringless" style="outline:none">ringless</button>';
    document.querySelector('main')!.append(bad);
  });
  expect((await lowContrast(page)).join()).toContain('"pale"');
  const controls = (await unnamedOrUnreal(page)).join();
  expect(controls).toContain('no name');
  expect(controls).toContain('not a real control');
  expect((await brokenHeadings(page)).join()).toContain('broken: Paradigm');
  const wide = (await tooWide(page)).join();
  expect(wide).toContain('width:3000px');
  expect(wide).toContain('right:3000px');
  expect((await focusProblems(page)).join()).toContain('ringless');
});
