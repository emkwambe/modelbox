/** The mapping list: a lapsed approval is a draft with its reason, and an exception is named as one. */

import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useAuthStore } from '@/store/authStore';
import type { MappingListItem } from '@/types/mapping';

import MappingsPage from './page';

const api = vi.hoisted(() => ({ listWorkspaceMappings: vi.fn() }));
vi.mock('@/lib/api', () => api);

function mapping(title: string, over: Partial<MappingListItem>): MappingListItem {
  return {
    document_id: title, workspace_id: 'w1', title, target_model_id: 'm1', source_model_id: 's1', version: 2,
    source_model_title: 'Shop', target_model_title: 'Warehouse', source_system: null, target_system: null,
    status: 'draft', created_by_email: 'author@example.com', created_at: '2026-12-20T10:00:00Z', ...over,
  };
}

beforeEach(() => {
  api.listWorkspaceMappings.mockReset();
  useAuthStore.setState({ token: 'a-token', email: 'dev@modelbox.ai', activeWorkspaceId: 'w1' });
});

const item = (title: string) => screen.getByRole('link', { name: title }).closest('li');

describe('the mapping list', () => {
  it('shows each mapping’s standing', async () => {
    const approval = { status: 'approved', approved_by_email: 'approver@example.com', approved_at: '2026-12-21T10:00:00Z' };
    api.listWorkspaceMappings.mockResolvedValue([
      mapping('Approved', approval),
      mapping('Excepted', { ...approval, single_operator_exception: true }),
      mapping('Lapsed', { approval_lapsed: ['source model schema changed'] }),
      mapping('New', {}),
    ]);
    render(<MappingsPage />);
    expect(await screen.findByRole('link', { name: 'Approved' })).toHaveAttribute('href', '/mappings/Approved');
    expect(item('Approved')).toHaveTextContent('approvedby approver@example.com on 21 December 2026');
    expect(item('Approved')).not.toHaveTextContent('not an independent sign-off');
    expect(item('Excepted')).toHaveTextContent('not an independent sign-off');
    expect(item('Lapsed')).toHaveTextContent('approval lapsedSince the approval: source model schema changed.');
    expect(item('New')).not.toHaveTextContent('approved');
    expect(item('New')).not.toHaveTextContent('lapsed');
    expect(item('New')).toHaveTextContent('From Shop to Warehouse · version 2');
  });

  it('does not show a list that could not be read as an empty one', async () => {
    api.listWorkspaceMappings.mockRejectedValue(new Error('down'));
    render(<MappingsPage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('down');
    expect(screen.queryByText('No mappings yet.')).toBeNull();
  });
});
