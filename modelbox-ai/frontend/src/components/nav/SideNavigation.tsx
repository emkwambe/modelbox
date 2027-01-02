'use client';

/**
 * The side navigation, on every page: what is running, whose workspace this
 * is, every page in groups, and the way in and out.
 *
 * The workspace's name and the caller's role are written in full and wrap. The
 * list to switch from is offered only when there is another to switch to.
 *
 * On a phone it is a bar with a Menu button, and the rest opens below it.
 */

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';

import AuthModal from '@/components/auth/AuthModal';
import { Badge, Button } from '@/components/ui';
import { getHealth, listWorkspaces } from '@/lib/api';
import { errMessage } from '@/lib/errors';
import { ready, useLoaded } from '@/lib/useLoaded';
import { useAuthStatus, useAuthStore } from '@/store/authStore';

/** Every page a person can start from, by what they are there to do. */
export const NAVIGATION = {
  Work: [
    ['Overview', '/'],
    ['Models', '/models'],
    ['Import', '/import'],
    ['Decisions', '/decisions'],
    ['Mappings', '/mappings'],
    ['Drift', '/drift'],
    ['Canvas', '/canvas'],
  ],
  Evidence: [
    ['Egress ledger', '/settings/egress'],
    ['Audit', '/settings/audit'],
  ],
  Admin: [
    ['Members', '/settings/members'],
    ['Connectors', '/settings/connectors'],
    ['API keys', '/settings/api-keys'],
  ],
  Learn: [['Trainer', '/trainer']],
  Docs: [['Docs', '/docs']],
} as const;

/** A page's own records (`/decisions/…`) belong to its entry; the overview is only itself. */
const isCurrent = (href: string, path: string) => path === href || (href !== '/' && path.startsWith(`${href}/`));

export default function SideNavigation() {
  const path = usePathname() ?? '';
  const [open, setOpen] = useState(false);
  const modalOpen = useAuthStore((s) => s.modalOpen);
  const closeModal = useAuthStore((s) => s.closeModal);
  const [health] = useLoaded(getHealth);
  const version = ready(health)?.version;

  // Going to a page closes the menu that led there.
  useEffect(() => setOpen(false), [path]);

  return (
    <>
      <a href="#content" className="mb-skip">
        Skip to the page
      </a>
      <header className="mb-nav mb-page">
        <div className="mb-nav__bar">
          <span>
            <strong>ModelBox AI</strong> {version && <span className="mb-nav__small">version {version}</span>}
          </span>
          <span className="mb-nav__menu">
            <Button size="sm" aria-expanded={open} aria-controls="mb-nav-body" onClick={() => setOpen((v) => !v)}>
              Menu
            </Button>
          </span>
        </div>
        <div id="mb-nav-body" className="mb-nav__body" data-open={open}>
          <Account />
          <nav aria-label="Pages" className="mb-nav__groups">
            {Object.entries(NAVIGATION).map(([group, pages]) => (
              <div key={group} role="group" aria-label={group}>
                {/* A group of one page has no heading of its own. */}
                {pages.length > 1 && (
                  <span aria-hidden="true" className="mb-nav__heading">
                    {group}
                  </span>
                )}
                {pages.map(([name, href]) => (
                  <Link
                    key={href}
                    href={href}
                    aria-current={isCurrent(href, path) ? 'page' : undefined}
                    className="mb-nav__link"
                  >
                    {name}
                  </Link>
                ))}
              </div>
            ))}
          </nav>
        </div>
      </header>
      {modalOpen && <AuthModal onClose={closeModal} />}
    </>
  );
}

/** Whose workspace, in which role, signed in as whom. Nothing until the session is known. */
function Account() {
  const authStatus = useAuthStatus();
  const token = useAuthStore((s) => s.token);
  const email = useAuthStore((s) => s.email);
  const logout = useAuthStore((s) => s.logout);
  const openModal = useAuthStore((s) => s.openModal);
  const workspaces = useAuthStore((s) => s.workspaces);
  const activeWorkspaceId = useAuthStore((s) => s.activeWorkspaceId);
  const setWorkspaces = useAuthStore((s) => s.setWorkspaces);
  const setActiveWorkspace = useAuthStore((s) => s.setActiveWorkspace);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return undefined;
    let live = true;
    setFailed(null);
    listWorkspaces()
      .then((list) => {
        if (!live) return;
        setWorkspaces(list);
        const current = useAuthStore.getState().activeWorkspaceId;
        if (!list.some((w) => w.workspace_id === current) && list[0]) setActiveWorkspace(list[0].workspace_id);
      })
      // Said, because a list that could not be read otherwise looks like having none.
      .catch((e) => live && setFailed(errMessage(e, 'Workspaces could not be loaded.')));
    return () => {
      live = false;
    };
  }, [token, setWorkspaces, setActiveWorkspace]);

  if (authStatus === 'unknown') return null;
  if (!token) {
    return (
      <div>
        <Button size="sm" variant="primary" onClick={openModal}>
          Sign in
        </Button>
      </div>
    );
  }
  const active = workspaces.find((w) => w.workspace_id === activeWorkspaceId);
  return (
    <div className="mb-nav__account">
      {failed && (
        <Badge tone="breaking" title={failed}>
          Workspaces unavailable
        </Badge>
      )}
      {active && (
        <div role="group" aria-label="Active workspace">
          <strong>{active.name}</strong> <span className="mb-nav__small">{active.role}</span>
        </div>
      )}
      {workspaces.length > 1 && (
        <select
          aria-label="Switch workspace"
          className="mb-control"
          value={activeWorkspaceId ?? ''}
          onChange={(e) => setActiveWorkspace(e.target.value)}
        >
          {workspaces.map((w) => (
            <option key={w.workspace_id} value={w.workspace_id}>
              {w.name} · {w.role}
            </option>
          ))}
        </select>
      )}
      <span className="mb-nav__small">{email}</span>
      <div>
        <Button size="sm" onClick={logout}>
          Sign out
        </Button>
      </div>
    </div>
  );
}
