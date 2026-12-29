'use client';

/** The error boundary for /settings/audit. Wording only; the behaviour is `RouteError`. */

import RouteError from '@/components/ui/RouteError';
import type { RouteErrorProps } from '@/components/ui/RouteError';

export default function AuditError(props: Omit<RouteErrorProps, 'surface'>) {
  return <RouteError {...props} surface="The audit trail" />;
}
