/** Shown while /decisions/<id>'s code is being fetched on navigation. */

import { LoadingState } from '@/components/ui';

export default function DecisionLoading() {
  return <LoadingState label="Loading the decision…" />;
}
