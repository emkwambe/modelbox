/** Shown while /synthesize's code is being fetched on navigation. */

import { LoadingState } from '@/components/ui';

export default function SynthesizeLoading() {
  return <LoadingState label="Loading the page for drafting a model…" />;
}
