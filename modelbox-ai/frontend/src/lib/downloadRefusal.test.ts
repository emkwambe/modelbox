/**
 * A refused zip download shows the server's reason.
 *
 * The download asks for a Blob, so the refusal's JSON arrives as one too. The
 * second test is the control: a body that is not JSON leaves only the status.
 */
import { AxiosError, type AxiosAdapter } from 'axios';
import { afterEach, describe, expect, it } from 'vitest';

import { apiClient, downloadExportZip } from './api';
import { errMessage } from './errors';

const REASON = 'This export was not sent, because the appliance could not record it in the audit trail.';
const original = apiClient.defaults.adapter;

function refuseWith(body: string): void {
  const adapter: AxiosAdapter = (config) =>
    Promise.reject(
      new AxiosError('Request failed with status code 503', 'ERR_BAD_RESPONSE', config, null, {
        status: 503,
        statusText: 'Service Unavailable',
        headers: {},
        config,
        data: new Blob([body]),
      }),
    );
  apiClient.defaults.adapter = adapter;
}

async function shown(): Promise<string> {
  try {
    await downloadExportZip('m1', 'dbt', 'postgres');
  } catch (err) {
    return errMessage(err);
  }
  throw new Error('the download was not refused');
}

describe('a refused zip download', () => {
  afterEach(() => {
    apiClient.defaults.adapter = original;
  });

  it("shows the server's reason", async () => {
    refuseWith(JSON.stringify({ detail: REASON }));
    expect(await shown()).toBe(REASON);
  });

  it('shows the status when the body gives no reason', async () => {
    refuseWith('<html>Service Unavailable</html>');
    expect(await shown()).toBe('Request failed with status code 503');
  });
});
