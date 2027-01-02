/**
 * The side navigation: every entry leads to a page there is, the workspace and
 * the role are given in full, and a workspace list that could not be read is
 * said to be unavailable, not shown as having none.
 */

import { existsSync } from 'node:fs';
import { join } from 'node:path';

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useAuthStore } from '@/store/authStore';

import SideNavigation, { NAVIGATION } from './SideNavigation';

const api = vi.hoisted(() => ({ getHealth: vi.fn(), listWorkspaces: vi.fn() }));
const at = vi.hoisted(() => ({ path: '/' }));
vi.mock('@/lib/api', () => api);
vi.mock('next/navigation', () => ({ usePathname: () => at.path }));
vi.mock('@/components/auth/AuthModal', () => ({ default: () => <div role="dialog" /> }));

const LONG = 'A Consultancy With A Long Name, Northern Region';
const WORKSPACES = [
  { workspace_id: 'w1', name: LONG, role: 'APPROVER' },
  { workspace_id: 'w2', name: 'Contoso', role: 'MEMBER' },
];

beforeEach(() => {
  at.path = '/';
  Object.values(api).forEach((fn) => fn.mockReset());
  api.getHealth.mockResolvedValue({ status: 'ok', version: '1.15.0' });
  api.listWorkspaces.mockResolvedValue(WORKSPACES);
  useAuthStore.setState({
    token: 'a-token', email: 'dev@modelbox.ai', workspaces: [], activeWorkspaceId: null, modalOpen: false,
  });
});

const workspace = () => screen.findByRole('group', { name: 'Active workspace' });

describe('the pages', () => {
  it('are grouped, and every link leads to a page there is', () => {
    render(<SideNavigation />);
    const nav = screen.getByRole('navigation', { name: 'Pages' });
    for (const [group, pages] of Object.entries(NAVIGATION)) {
      const links = within(within(nav).getByRole('group', { name: group })).getAllByRole('link');
      expect(links.map((a) => [a.textContent, a.getAttribute('href')])).toEqual(pages.map((p) => [...p]));
      for (const [, href] of pages) {
        expect(existsSync(join(__dirname, '../../app', href, 'page.tsx')), href).toBe(true);
      }
    }
    expect(Object.keys(NAVIGATION)).toEqual(['Work', 'Evidence', 'Admin', 'Learn', 'Docs']);
  });

  it('lead to the Trainer, from a group named Learn', () => {
    render(<SideNavigation />);
    const learn = within(screen.getByRole('navigation', { name: 'Pages' })).getByRole('group', { name: 'Learn' });
    expect(within(learn).getByRole('link', { name: 'Trainer' })).toHaveAttribute('href', '/trainer');
  });

  it.each([
    ['/', 'Overview'],
    ['/decisions/abc', 'Decisions'],
    ['/settings/audit', 'Audit'],
  ])('at %s marks %s as the current one, and no other', (path, name) => {
    at.path = path;
    render(<SideNavigation />);
    const current = screen.getAllByRole('link').filter((a) => a.getAttribute('aria-current') === 'page');
    expect(current.map((a) => a.textContent)).toEqual([name]);
  });

  it('open under a button on a phone, and close on the way to a page', () => {
    const { rerender } = render(<SideNavigation />);
    const menu = screen.getByRole('button', { name: 'Menu' });
    expect(menu).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(menu);
    expect(menu).toHaveAttribute('aria-expanded', 'true');
    at.path = '/models';
    rerender(<SideNavigation />);
    expect(menu).toHaveAttribute('aria-expanded', 'false');
  });
});

describe('who and where', () => {
  it('gives the version, the workspace in full, the role and the account', async () => {
    render(<SideNavigation />);
    expect(await screen.findByText('version 1.15.0')).toBeInTheDocument();
    expect(await workspace()).toHaveTextContent(`${LONG} APPROVER`);
    expect(screen.getByText('dev@modelbox.ai')).toBeInTheDocument();
  });

  it('switches workspace, and offers no switch when there is only one', async () => {
    const { unmount } = render(<SideNavigation />);
    fireEvent.change(await screen.findByRole('combobox', { name: 'Switch workspace' }), { target: { value: 'w2' } });
    expect(await workspace()).toHaveTextContent('Contoso MEMBER');
    unmount();
    api.listWorkspaces.mockResolvedValue(WORKSPACES.slice(0, 1));
    render(<SideNavigation />);
    await waitFor(() => expect(screen.queryByRole('combobox')).toBeNull());
    expect(await workspace()).toHaveTextContent(LONG);
  });

  it('says so when the workspaces cannot be read, and only then', async () => {
    const { unmount } = render(<SideNavigation />);
    await workspace();
    expect(screen.queryByText('Workspaces unavailable')).toBeNull();
    unmount();
    api.listWorkspaces.mockRejectedValue(new Error('Network Error'));
    render(<SideNavigation />);
    expect(await screen.findByText('Workspaces unavailable')).toHaveAttribute('title', 'Network Error');
  });

  it('signs out', async () => {
    render(<SideNavigation />);
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(useAuthStore.getState().token).toBeNull();
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument();
  });

  it('asks for no workspace when signed out, and opens the sign-in', () => {
    useAuthStore.setState({ token: null, email: null });
    render(<SideNavigation />);
    expect(api.listWorkspaces).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });
});
