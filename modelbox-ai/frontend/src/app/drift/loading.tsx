/** Shown while /drift's code is being fetched on navigation. */

import { LoadingState } from '@/components/ui';

export default function DriftLoading() {
  return <LoadingState label="Loading the drift report…" />;
}
