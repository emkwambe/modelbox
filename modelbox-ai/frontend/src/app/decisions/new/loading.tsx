/** Shown while /decisions/new's code is being fetched on navigation. */

import { LoadingState } from '@/components/ui';

export default function OpenDecisionLoading() {
  return <LoadingState label="Loading the form…" />;
}
