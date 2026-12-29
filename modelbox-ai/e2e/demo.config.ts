/**
 * The filmed demonstration (`demo/`), apart from the engagement journey: it runs
 * on the fresh appliance `evidence/run_evidence.sh` starts with
 * EVIDENCE_RECORD=1, and writes to DEMO_OUT. DEMO_PACE is how long each caption
 * stays, 1 for reading speed and 0 for none.
 */

import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './demo',
  workers: 1,
  retries: 0,
  timeout: 25 * 60 * 1000,
  expect: { timeout: 30 * 1000 },
  reporter: [['list']],
  outputDir: 'test-results-demo',
  use: {
    ...devices['Desktop Chrome'], baseURL: process.env.E2E_BASE_URL, screenshot: 'only-on-failure',
    // A control that is not there fails at once with its name, not at the test's own limit.
    actionTimeout: 30 * 1000, navigationTimeout: 60 * 1000,
  },
});
