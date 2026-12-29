/** Shown while /mappings's code is being fetched on navigation. */

import { LoadingState } from '@/components/ui';

export default function MappingsLoading() {
  return <LoadingState label="Loading the mapping list…" />;
}
