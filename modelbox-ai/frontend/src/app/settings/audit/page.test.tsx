/** The audit trail: the workspace's own events, page by page, and the whole of it as a file. */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useAuthStore } from '@/store/authStore';

import AuditPage from './page';

const api = vi.hoisted(() => ({ downloadAuditTrail: vi.fn(), listAuditEvents: vi.fn() }));
vi.mock('@/lib/api', () => api);

const event = (n: number, over = {}) => ({
  audit_id: `a${n}`, action: 'ARTIFACT_GENERATED', outcome: 'SUCCESS', scope: 'workspace', actor_email: 'm@example.com',
  resource_type: 'data_model', resource_id: 'm1', detail: { artifact: 'ddl', dialect: 'postgres', compared_with: null },
  occurred_at: '2026-12-28T14:03:00Z', ...over,
});

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  useAuthStore.setState({ token: 'a-token', email: 'dev@modelbox.ai', activeWorkspaceId: 'w1' });
});

describe('the audit trail', () => {
  it('says who did what, when and to what, and marks a refusal', async () => {
    api.listAuditEvents.mockResolvedValue({
      events: [event(1), event(2, { action: 'MEMBER_ROLE_CHANGED', outcome: 'DENIED', detail: null })], total: 2,
    });
    render(<AuditPage />);
    const [made, denied] = within(await screen.findByRole('list', { name: 'Audit events' })).getAllByRole('listitem');
    expect(made).toHaveTextContent('artifact generatedsuccess');
    expect(made).toHaveTextContent('m@example.com · 2026-12-28 14:03 UTC');
    expect(made).toHaveTextContent('data model m1: artifact ddl, dialect postgres');
    expect(made).not.toHaveTextContent('compared with');
    expect(denied).toHaveTextContent('member role changeddenied');
    expect(screen.getByRole('button', { name: 'Older' })).toBeDisabled();
  });

  it('goes to older events and back', async () => {
    api.listAuditEvents.mockResolvedValue({ events: Array.from({ length: 50 }, (_, i) => event(i)), total: 120 });
    render(<AuditPage />);
    expect(await screen.findByText('1 to 50 of 120')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Older' }));
    expect(await screen.findByText('51 to 100 of 120')).toBeInTheDocument();
    expect(api.listAuditEvents).toHaveBeenLastCalledWith('w1', 50, 50);
    fireEvent.click(screen.getByRole('button', { name: 'Newer' }));
    await waitFor(() => expect(api.listAuditEvents).toHaveBeenLastCalledWith('w1', 50, 0));
  });

  it('exports the trail, and says why an export was refused', async () => {
    api.listAuditEvents.mockResolvedValue({ events: [event(1)], total: 1 });
    api.downloadAuditTrail.mockResolvedValueOnce(undefined);
    render(<AuditPage />);
    fireEvent.click(await screen.findByRole('button', { name: /^Export the trail/ }));
    await waitFor(() => expect(api.downloadAuditTrail).toHaveBeenCalledWith('w1'));
    await waitFor(() => expect(api.listAuditEvents).toHaveBeenCalledTimes(2));
    api.downloadAuditTrail.mockRejectedValueOnce(
      Object.assign(new Error('x'), { response: { status: 503, data: { detail: 'the export could not be recorded' } } }));
    const again = await screen.findByRole('button', { name: /^Export the trail/ });
    await waitFor(() => expect(again).toBeEnabled());
    fireEvent.click(again);
    expect(await screen.findByRole('alert')).toHaveTextContent('the export could not be recorded');
  });

  it('gives the server’s refusal, and no control, to someone who may not read it', async () => {
    api.listAuditEvents.mockRejectedValue(Object.assign(new Error('x'), {
      response: { status: 403, data: { detail: 'Action requires minimum role of ADMIN.' } } }));
    render(<AuditPage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Action requires minimum role of ADMIN.');
    expect(within(screen.getByRole('main')).queryByRole('button')).toBeNull();
  });
});
