/** Shown while /decisions's code is being fetched on navigation. */

import { LoadingState } from '@/components/ui';

export default function DecisionsLoading() {
  return <LoadingState label="Loading the decisions…" />;
}
