/** Shown while /settings/audit's code is being fetched on navigation. */

import { LoadingState } from '@/components/ui';

export default function AuditLoading() {
  return <LoadingState label="Loading the audit trail…" />;
}
