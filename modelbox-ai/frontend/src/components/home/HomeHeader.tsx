/**
 * The home page's header: the version that is running, every page in three
 * groups, and the workspace and role in full. The switcher in the corner cuts
 * a long name short; here it wraps.
 */

import Link from 'next/link';

import { color, space, type } from '@/styles/tokens';
import type { WorkspaceInfo } from '@/types/schema';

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
    ['Classification', '/settings/classification'],
    ['Connectors', '/settings/connectors'],
    ['API keys', '/settings/api-keys'],
  ],
} as const;

interface HomeHeaderProps {
  /** Null until it is known. */
  version: string | null;
  workspace: WorkspaceInfo | null;
}

export default function HomeHeader({ version, workspace }: HomeHeaderProps) {
  return (
    <header style={{ display: 'flex', flexDirection: 'column', gap: space.md }}>
      <div style={line}>
        <strong style={{ fontSize: type.h3.size }}>ModelBox AI</strong>
        {version && <span style={small}>version {version}</span>}
        <Link href="/docs" style={link}>
          Docs
        </Link>
        <Link href="/trainer" style={link}>
          Trainer
        </Link>
      </div>
      {workspace && (
        <p style={{ margin: 0 }}>
          Workspace: <strong>{workspace.name}</strong> · your role: <strong>{workspace.role}</strong>
        </p>
      )}
      <nav aria-label="Pages" style={groups}>
        {Object.entries(NAVIGATION).map(([group, pages]) => (
          <div key={group} role="group" aria-label={group} style={line}>
            <span aria-hidden="true" style={{ ...small, fontWeight: type.h3.weight, minWidth: 72 }}>
              {group}
            </span>
            {pages.map(([name, href]) => (
              <Link key={href} href={href} aria-current={href === '/' ? 'page' : undefined} style={link}>
                {name}
              </Link>
            ))}
          </div>
        ))}
      </nav>
    </header>
  );
}

const line: React.CSSProperties = {
  display: 'flex',
  flexWrap: 'wrap',
  alignItems: 'baseline',
  columnGap: space.lg,
  rowGap: space.xs,
};

const groups: React.CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: space.sm,
  padding: `${space.md}px 0`,
  borderTop: `1px solid ${color.neutral[200]}`,
  borderBottom: `1px solid ${color.neutral[200]}`,
};

const small: React.CSSProperties = { fontSize: type.uiSmall.size, color: color.neutral[600] };

const link: React.CSSProperties = { color: color.blue };
